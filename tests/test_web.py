import time
from pathlib import Path

import pytest

from clientSide.camera import Camera, CameraConfig, split_jpegs
from clientSide.machine import sim
from clientSide.web import create_app

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "calibration.svg"
PROFILES = ROOT / "profiles"
SQUARE = "G21 G90\nG0 X1 Y1\nM3 S1000\nG1 X9 Y1 F600\nG1 X9 Y9\nG1 X1 Y9\nG1 X1 Y1\nM5\nG0 X0 Y0\n"


def make_app(data_dir):
    return create_app(camera=Camera(CameraConfig(source="none")), data_dir=data_dir, profiles_dir=PROFILES, gpio=False)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(sim, "SPEEDUP", 200.0)
    app = make_app(tmp_path)
    yield app
    app.extensions["microplotter"]["service"].shutdown()


@pytest.fixture
def client(app):
    return app.test_client()


def wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def open_svg(client):
    return client.post("/api/design?name=calibration.svg", data=EXAMPLE.read_bytes())


def open_gcode(client, text=SQUARE, name="square.gcode"):
    return client.post(f"/api/design?name={name}", data=text.encode())


def connect_sim(app, client):
    assert client.post("/api/connect", json={"kind": "grbl", "port": "sim", "baud": 115200}).status_code == 200
    machine = app.extensions["microplotter"]["service"]
    assert wait_for(lambda: machine.connected)
    return machine


def test_page_renders_panels_and_editor(client):
    page = client.get("/").get_data(as_text=True)
    for marker in ('id="preview"', 'id="editor"', 'id="tab-piezo"', 'id="dro-z"', 'name="feed_rate"', "vendor/monaco/vs/loader.js"):
        assert marker in page
    assert client.get("/static/js/main.js").status_code == 200
    assert client.get("/static/vendor/monaco/vs/editor/editor.main.js").status_code == 200


def test_health(client):
    assert client.get("/api/health").get_json()["ok"] is True


def test_open_svg_generates_program(client):
    design = open_svg(client).get_json()
    assert design["source"] == "svg" and not design["edited"]
    assert design["program"]["paths"] and design["program"]["step_count"] > 0
    assert len(design["groups"]) >= 2 and design["colors"]
    text = client.get("/api/program").get_data(as_text=True)
    assert text.startswith("; microplotter G-code")

    changed = client.put("/api/settings", json={"feed_rate": 123}).get_json()
    assert "F123" in client.get("/api/program").get_data(as_text=True)
    assert changed["revision"] > design["revision"]


def test_open_gcode_and_edit(client):
    design = open_gcode(client).get_json()
    assert design["source"] == "gcode" and design["program"]["bounds"] == [1, 1, 9, 9]
    edited = client.put("/api/program", data=SQUARE.replace("X9 Y9", "X20 Y9")).get_json()
    assert edited["program"]["bounds"][2] == 20 and not edited["edited"]
    assert client.post("/api/program/regenerate").status_code == 409
    download = client.get("/api/program.gcode")
    assert "X20" in download.get_data(as_text=True) and "square.gcode" in download.headers["Content-Disposition"]


def test_editing_a_generated_program_and_regenerating(client):
    open_svg(client)
    text = client.get("/api/program").get_data(as_text=True)
    edited = client.put("/api/program", data=text + "G0 X50 Y50\n").get_json()
    assert edited["edited"] and edited["source"] == "svg"
    restored = client.post("/api/program/regenerate").get_json()
    assert not restored["edited"]
    assert client.get("/api/program").get_data(as_text=True) == text


def test_state_survives_restart(client, tmp_path):
    open_svg(client)
    client.put("/api/settings", json={"bed_width": 150})
    text = client.get("/api/program").get_data(as_text=True)
    client.put("/api/program", data=text + "; note\n")
    restarted = make_app(tmp_path)
    try:
        c2 = restarted.test_client()
        design = c2.get("/api/design").get_json()
        assert design["name"] == "calibration.svg" and design["edited"] and design["settings"]["bed_width"] == 150
        assert c2.get("/api/program").get_data(as_text=True).endswith("; note\n")
    finally:
        restarted.extensions["microplotter"]["service"].shutdown()


def test_invalid_requests(client):
    assert client.post("/api/design?name=x.svg", data=b"<html/>").status_code == 400
    assert client.put("/api/settings", json={"feed_rate": -1}).status_code == 400
    assert client.put("/api/settings", json={"no_such_setting": 1}).status_code == 400
    assert client.post("/api/connect", json={"kind": "grbl"}).status_code == 400
    assert client.post("/api/connect", json={"kind": "marlin"}).status_code == 400
    assert client.post("/api/job").status_code == 409
    assert client.post("/api/move", json={}).status_code == 400
    assert client.post("/api/move", json={"x": "far"}).status_code == 400
    assert client.post("/api/jog", json={"dx": 1, "feed": 0}).status_code == 400
    assert client.post("/api/zero", json={"axes": "q"}).status_code == 409
    assert client.get("/api/camera/stream.mjpg").status_code == 404
    assert client.put("/api/camera", json={"source": "nonsense"}).status_code == 400
    assert client.post("/api/piezo/on").status_code == 409


def test_profiles(client):
    assert "microplotter" in client.get("/api/profiles").get_json()
    assert client.post("/api/profiles/microplotter").status_code == 200
    assert client.post("/api/profiles/missing").status_code == 404


def test_xyz_motion(app, client):
    machine = connect_sim(app, client)

    def at(x, y, z):
        return lambda: machine.state.wpos == (x, y, z)

    assert client.post("/api/jog", json={"dx": 1, "dz": -0.5, "feed": 3000}).status_code == 200
    assert wait_for(at(1, 0, -0.5))
    assert client.post("/api/move", json={"x": 4, "y": 2, "feed": 3000}).status_code == 200
    assert wait_for(at(4, 2, -0.5))
    assert client.post("/api/zero", json={"axes": "xyz"}).status_code == 200
    assert wait_for(at(0, 0, 0))


def test_run_gcode_job_on_simulator(app, client):
    open_gcode(client)
    machine = connect_sim(app, client)
    state = client.get("/api/state?log=0").get_json()
    assert state["machine"]["connected"] and any("Connected" in e["text"] for e in state["log"])
    assert client.get(f"/api/state?log={state['log'][-1]['id']}").get_json()["log"] == []

    assert client.post("/api/job").status_code == 200
    assert wait_for(lambda: machine.job and machine.job["result"] == "complete", 20), machine.job
    assert machine.job["total"] == 9
    assert client.post("/api/disconnect").status_code == 200
    assert wait_for(lambda: not machine.connected)


def test_run_generated_job_with_pauses(app, client):
    open_svg(client)
    machine = connect_sim(app, client)
    assert client.post("/api/job").status_code == 200

    def finished():
        if machine.state.state == "hold":  # the calibration design pauses with M0 between layers
            client.post("/api/action/resume")
        return machine.job and machine.job["result"] == "complete"

    assert wait_for(finished, 20), machine.job


def test_piezo_board(client):
    assert client.post("/api/piezo/connect", json={"port": "sim"}).get_json()["connected"]
    state = client.put("/api/piezo", json={"frequency": 250000, "amplitude": 40, "trigger": True}).get_json()
    assert state["frequency"] == 250000 and state["amplitude"] == 40 and state["trigger"]
    assert client.post("/api/piezo/on").status_code == 200
    assert client.get("/api/piezo").get_json()["on"]
    assert client.post("/api/piezo/pulse", json={"ms": 20}).status_code == 200
    assert client.post("/api/piezo/pulse", json={"ms": 0}).status_code == 409
    assert client.put("/api/piezo", json={"frequency": 99e6}).status_code == 409
    assert client.post("/api/piezo/command", json={"line": "PING"}).get_json()["reply"].startswith("OK")
    assert client.post("/api/piezo/off").status_code == 200
    assert client.post("/api/piezo/disconnect").status_code == 200
    assert not client.get("/api/piezo").get_json()["connected"]


def test_split_jpegs():
    first = b"\xff\xd8aaa\xff\xd9"
    second = b"\xff\xd8bbb\xff\xd9"
    buffer = bytearray(b"junk" + first + second + b"\xff\xd8partial")
    assert split_jpegs(buffer) == [first, second]
    assert buffer == bytearray(b"\xff\xd8partial")
