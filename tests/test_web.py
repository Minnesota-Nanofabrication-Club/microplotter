import time
from pathlib import Path

import pytest

from clientSide.camera import Camera, CameraConfig, split_jpegs
from backend.machine import sim
from clientSide.web import create_app

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "calibration.svg"
PROFILES = ROOT / "profiles"
SQUARE = "G21 G90\nG0 X1 Y1\nM3 S1000\nG1 X9 Y1 F600\nG1 X9 Y9\nG1 X1 Y9\nG1 X1 Y1\nM5\nG0 X0 Y0\n"


def make_app(data_dir):
    return create_app(camera=Camera(CameraConfig(source="none")), data_dir=data_dir, profiles_dir=PROFILES,
                      files_root=data_dir / "home", gpio=False)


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
    for marker in ('id="preview"', 'id="svg-preview"', 'id="editor"', 'id="tab-piezo"', 'id="tab-files"', 'id="dro-z"',
                   'name="feed_rate"', 'name="flavor"', "vendor/monaco/vs/loader.js"):
        assert marker in page
    assert client.get("/static/js/main.js").status_code == 200
    assert client.get("/static/vendor/monaco/vs/editor/editor.main.js").status_code == 200


def test_health(client):
    assert client.get("/api/health").get_json()["ok"] is True


def test_open_svg_converts_and_follows_settings(client):
    design = open_svg(client).get_json()
    assert design["source"] == "svg" and not design["edited"] and not design["stale"]
    assert design["program"]["paths"] and design["program"]["step_count"] > 0
    assert design["svg"]["groups"] == ["outline", "cross"] and design["svg"]["placement"]["page"]
    text = client.get("/api/program").get_data(as_text=True)
    assert text.startswith("; microplotter G-code")
    preview_svg = client.get("/api/svg").get_data(as_text=True)
    assert 'width="75.5906px"' in preview_svg

    changed = client.put("/api/settings", json={"feed_rate": 123}).get_json()
    assert "F123" in client.get("/api/program").get_data(as_text=True)
    assert changed["revision"] > design["revision"]
    duet = client.put("/api/settings", json={"flavor": "duet"}).get_json()
    assert duet["settings"]["flavor"] == "duet" and "Duet" in client.get("/api/program").get_data(as_text=True)


def test_open_gcode_and_edit(client):
    design = open_gcode(client).get_json()
    assert design["source"] == "gcode" and design["program"]["bounds"] == [1, 1, 9, 9]
    edited = client.put("/api/program", data=SQUARE.replace("X9 Y9", "X20 Y9")).get_json()
    assert edited["program"]["bounds"][2] == 20 and not edited["edited"]
    assert client.post("/api/convert").status_code == 409
    download = client.get("/api/program.gcode")
    assert "X20" in download.get_data(as_text=True) and "square.gcode" in download.headers["Content-Disposition"]


def test_edits_are_kept_until_converted_again(client):
    open_svg(client)
    text = client.get("/api/program").get_data(as_text=True)
    edited = client.put("/api/program", data=text + "G0 X50 Y50\n").get_json()
    assert edited["edited"] and edited["source"] == "svg"
    stale = client.put("/api/settings", json={"feed_rate": 150}).get_json()
    assert stale["stale"] and client.get("/api/program").get_data(as_text=True).endswith("G0 X50 Y50\n")
    restored = client.post("/api/convert").get_json()
    assert not restored["edited"] and not restored["stale"]
    assert "F150" in client.get("/api/program").get_data(as_text=True)


def test_svg_and_gcode_are_independent(client):
    open_gcode(client)
    design = client.post("/api/design?name=calibration.svg&kind=svg", data=EXAMPLE.read_bytes()).get_json()
    assert design["source"] == "gcode" and design["stale"] and design["svg"]["name"] == "calibration.svg"
    assert design["program"]["bounds"] == [1, 1, 9, 9]
    converted = client.post("/api/convert").get_json()
    assert converted["source"] == "svg" and converted["name"] == "calibration.gcode"
    assert "<svg" in client.get("/api/design.svg").get_data(as_text=True)


def test_pen_plotter_gcode_is_drawn(client):
    pen = "G21\nG0 Z5\nG0 X10 Y10\nG1 Z0 F300\nG1 X40 Y10 F1000\nG1 X40 Y40\nG0 Z5\n"
    design = open_gcode(client, pen, "pen.nc").get_json()
    assert [p["kind"] for p in design["program"]["paths"]] == ["travel", "draw", "travel"]


def test_files_library(client, tmp_path):
    assert client.get("/api/users").get_json() == []
    assert client.post("/api/users", json={"name": "../evil"}).status_code == 409
    assert client.post("/api/users", json={"name": "alice"}).get_json()["users"] == ["alice"]
    (tmp_path / "home" / "microplotter").mkdir()
    assert client.post("/api/users", json={"name": "microplotter"}).status_code == 409
    assert client.get("/api/users").get_json() == ["alice"]

    assert client.put("/api/files/alice/square.gcode", data=SQUARE.encode()).status_code == 200
    assert client.put("/api/files/alice/square.gcode", data=b"x").status_code == 409
    assert client.put("/api/files/alice/square.gcode?overwrite=1", data=SQUARE.encode()).status_code == 200
    assert client.put("/api/files/alice/..%2Fescape.gcode", data=b"x").status_code in (404, 409)
    files = client.get("/api/files/alice").get_json()
    assert [(f["name"], f["kind"]) for f in files] == [("square.gcode", "gcode")]
    assert client.get("/api/files/alice/square.gcode").get_data(as_text=True) == SQUARE

    design = client.post("/api/files/alice/square.gcode/open").get_json()
    assert design["name"] == "square.gcode" and design["program"]["bounds"] == [1, 1, 9, 9]
    open_svg(client)
    assert client.post("/api/files/alice/save", json={"what": "svg", "name": "design.svg"}).status_code == 200
    assert client.post("/api/files/alice/save", json={"what": "program", "name": "design.gcode"}).status_code == 200
    assert {f["name"] for f in client.get("/api/files/alice").get_json()} == {"design.gcode", "design.svg", "square.gcode"}
    assert client.delete("/api/files/alice/square.gcode").status_code == 200
    assert client.get("/api/files/bob").status_code == 409


def test_state_survives_restart(client, tmp_path):
    open_svg(client)
    client.put("/api/settings", json={"bed_width": 150})
    text = client.get("/api/program").get_data(as_text=True)
    client.put("/api/program", data=text + "; note\n")
    restarted = make_app(tmp_path)
    try:
        c2 = restarted.test_client()
        design = c2.get("/api/design").get_json()
        assert design["name"] == "calibration.gcode" and design["edited"] and design["settings"]["bed_width"] == 150
        assert design["svg"]["name"] == "calibration.svg"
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
    state = client.post("/api/piezo/connect", json={"port": "sim"}).get_json()
    assert state["connected"] and state["mode"] == "loopback" and not state["on"]
    assert client.post("/api/piezo/on").status_code == 409  # amplitude is still 0
    state = client.put("/api/piezo", json={"frequency": 250000, "amplitude": 5, "mode": "direct"}).get_json()
    assert state["frequency"] == 250000 and state["amplitude"] == 5 and state["mode"] == "direct"
    assert client.post("/api/piezo/on").status_code == 200
    assert client.get("/api/piezo").get_json()["on"]
    external = client.put("/api/piezo", json={"mode": "external"}).get_json()
    assert not external["on"] and not external["requested"]  # changing the mode stops the output
    client.post("/api/piezo/on")
    waiting = client.get("/api/piezo").get_json()
    assert waiting["requested"] and not waiting["on"]  # waiting for the trigger
    assert client.post("/api/piezo/pulse", json={"ms": 20}).status_code == 200
    assert client.post("/api/piezo/pulse", json={"ms": 0.5}).status_code == 409
    assert client.put("/api/piezo", json={"frequency": 5e6}).status_code == 409
    assert client.put("/api/piezo", json={"mode": "sideways"}).status_code == 409
    assert client.post("/api/piezo/command", json={"line": "status"}).get_json()["reply"].startswith("{")
    assert client.post("/api/piezo/off").status_code == 200
    assert client.post("/api/piezo/disconnect").status_code == 200
    assert not client.get("/api/piezo").get_json()["connected"]


def test_split_jpegs():
    first = b"\xff\xd8aaa\xff\xd9"
    second = b"\xff\xd8bbb\xff\xd9"
    buffer = bytearray(b"junk" + first + second + b"\xff\xd8partial")
    assert split_jpegs(buffer) == [first, second]
    assert buffer == bytearray(b"\xff\xd8partial")


def test_motion_routes_are_namespaced(app, client):
    assert any(p["device"] == "sim" for p in client.get("/api/motion/ports").get_json())
    assert client.post("/api/motion/connect", json={"kind": "grbl", "port": "sim"}).status_code == 200
    machine = app.extensions["hardware"].motion
    assert wait_for(lambda: machine.connected)
    assert client.get("/api/motion").get_json()["connected"]
    assert client.post("/api/motion/jog", json={"dx": 2, "feed": 3000}).status_code == 200
    assert wait_for(lambda: machine.state.wpos == (2, 0, 0))
    assert client.post("/api/motion/position", json={"x": 5, "y": -1}).status_code == 200
    assert wait_for(lambda: machine.state.wpos == (5, -1, 0))
    assert client.post("/api/motion/fly").status_code == 404
    hardware = client.get("/api/hardware").get_json()
    assert set(hardware) == {"motion", "piezo", "alignment"}


def test_alignment_sets_zero_from_marker(app, client, tmp_path):
    assert client.get("/api/alignment").get_json() == {"offset_x": 0, "offset_y": 0, "marker": [0, 0]}
    assert client.put("/api/alignment", json={"offset_x": "far"}).status_code == 400
    assert client.put("/api/alignment", json={"offset_x": 5000}).status_code == 400
    alignment = client.put("/api/alignment", json={"offset_x": 2.5, "offset_y": -1}).get_json()
    assert alignment == {"offset_x": 2.5, "offset_y": -1, "marker": [-2.5, 1]}
    assert client.get("/api/state").get_json()["alignment"]["offset_x"] == 2.5
    assert client.post("/api/alignment/zero").status_code == 409  # not connected

    machine = connect_sim(app, client)
    client.post("/api/motion/move", json={"x": 7, "y": 4, "feed": 3000})  # the tip is on the marker
    assert wait_for(lambda: machine.state.wpos == (7, 4, 0))
    assert client.post("/api/alignment/zero").get_json() == {"x": -2.5, "y": 1}
    assert wait_for(lambda: machine.state.wpos == (-2.5, 1, 0))  # work zero = marker + offset
    client.post("/api/motion/origin")
    assert wait_for(lambda: machine.state.mpos == (9.5, 3, 0))
    assert client.post("/api/alignment/goto", json={"feed": 3000}).get_json() == {"x": -2.5, "y": 1}
    assert wait_for(lambda: machine.state.mpos == (7, 4, 0))

    restarted = make_app(tmp_path)  # the offset is stored on the Pi
    try:
        assert restarted.test_client().get("/api/alignment").get_json()["offset_x"] == 2.5
    finally:
        restarted.extensions["hardware"].motion.shutdown()


def test_stop_switches_the_piezo_off(app, client):
    client.post("/api/piezo/connect", json={"port": "sim"})
    client.put("/api/piezo", json={"amplitude": 5, "mode": "direct"})
    client.post("/api/piezo/on")
    assert client.get("/api/piezo").get_json()["on"]
    assert client.post("/api/stop").status_code == 200  # works with the motion board disconnected
    assert not client.get("/api/piezo").get_json()["on"]
    client.post("/api/piezo/on")
    assert client.post("/api/stop", json={"immediate": True}).status_code == 200
    assert not client.get("/api/piezo").get_json()["requested"]


def test_project_folders(client):
    client.post("/api/users", json={"name": "alice"})
    assert client.post("/api/files/alice/folders", json={"path": "wafer 12"}).status_code == 200
    assert client.post("/api/files/alice/folders", json={"path": "../out"}).status_code == 409
    assert client.post("/api/files/alice/folders", json={"path": ""}).status_code == 409
    assert client.put("/api/files/alice/wafer 12/run1.gcode", data=SQUARE.encode()).status_code == 200
    assert client.put("/api/files/alice/wafer 12/run1.gcode", data=b"x").status_code == 409
    assert client.put("/api/files/alice/other/deep/a.svg", data=EXAMPLE.read_bytes()).status_code == 200

    top = client.get("/api/files/alice").get_json()
    assert [(e["name"], e["kind"]) for e in top] == [("other", "folder"), ("wafer 12", "folder")]
    inside = client.get("/api/files/alice?folder=wafer 12").get_json()
    assert [(e["path"], e["kind"]) for e in inside] == [("wafer 12/run1.gcode", "gcode")]
    assert client.get("/api/files/alice?folder=nope").status_code == 409
    assert client.get("/api/files/alice?folder=../..").status_code == 409

    design = client.post("/api/files/alice/wafer 12/run1.gcode/open").get_json()
    assert design["name"] == "run1.gcode"
    assert client.get("/api/files/alice/wafer 12/run1.gcode").get_data(as_text=True) == SQUARE
    assert client.post("/api/files/alice/save", json={"name": "copy.gcode", "folder": "wafer 12"}).status_code == 200
    assert {e["name"] for e in client.get("/api/files/alice?folder=wafer 12").get_json()} == {"run1.gcode", "copy.gcode"}

    assert client.delete("/api/files/alice/wafer 12").status_code == 409  # not empty
    client.delete("/api/files/alice/wafer 12/run1.gcode")
    client.delete("/api/files/alice/wafer 12/copy.gcode")
    assert client.delete("/api/files/alice/wafer 12").status_code == 200
    assert [e["name"] for e in client.get("/api/files/alice").get_json()] == ["other"]


def test_placement_bounds_and_resize(client):
    design = open_svg(client).get_json()
    x0, y0, x1, y1 = design["svg"]["placement"]["bounds"]
    assert (round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)) == (2, 2, 18, 18)
    # What the resize handles send: double the size, bottom-left corner at (10, 5).
    scale = abs(design["svg"]["placement"]["a"]) * 2 * 96 / 25.4
    moved = client.put("/api/settings", json={"scale_mode": "physical", "align": "bbox", "scale": scale,
                                              "offset_x": 10, "offset_y": 5}).get_json()
    assert [round(v, 3) for v in moved["svg"]["placement"]["bounds"]] == [10, 5, 42, 37]
    assert [round(v, 3) for v in moved["program"]["bounds"]] == [10, 5, 42, 37]


def test_example_svgs_convert(client):
    for example in ("calibration.svg", "test-pattern.svg"):
        design = client.post(f"/api/design?name={example}", data=(ROOT / "examples" / example).read_bytes()).get_json()
        assert design["program"]["step_count"] > 0 and not design["svg"]["warnings"], example
