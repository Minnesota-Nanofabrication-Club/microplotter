import time
from pathlib import Path

import pytest

from clientSide.camera import Camera, CameraConfig, split_jpegs
from clientSide.machine import sim
from clientSide.web import create_app

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "calibration.svg"
PROFILES = ROOT / "profiles"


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


def upload(client):
    return client.post("/api/design?name=calibration.svg", data=EXAMPLE.read_bytes())


def test_page_renders_every_settings_field(client):
    page = client.get("/").get_data(as_text=True)
    assert "Microplotter" in page and 'id="preview"' in page
    for name in ("feed_rate", "tool_on", "scale_mode", "bed_width", "flip_y", "group_by", "tolerance", "home_first"):
        assert f'name="{name}"' in page
    assert "bootstrap" in page
    assert client.get("/static/js/main.js").status_code == 200


def test_health(client):
    assert client.get("/api/health").get_json()["ok"] is True


def test_upload_change_settings_and_download(client, tmp_path):
    response = upload(client)
    assert response.status_code == 200, response.get_data(as_text=True)
    design = response.get_json()
    assert design["name"] == "calibration.svg" and design["job"]["toolpaths"]
    assert len(design["groups"]) >= 2

    response = client.put("/api/settings", json={"include": [design["groups"][0]], "feed_rate": 123})
    changed = response.get_json()
    assert response.status_code == 200
    assert changed["settings"]["feed_rate"] == 123 and changed["job"]["groups"] == [design["groups"][0]]
    assert changed["revision"] > design["revision"]

    gcode = client.get("/api/design.gcode")
    assert gcode.status_code == 200 and "F123" in gcode.get_data(as_text=True)
    assert "calibration.gcode" in gcode.headers["Content-Disposition"]


def test_settings_and_design_survive_restart(client, tmp_path):
    upload(client)
    client.put("/api/settings", json={"feed_rate": 321})
    restarted = make_app(tmp_path)
    try:
        design = restarted.test_client().get("/api/design").get_json()
        assert design["name"] == "calibration.svg" and design["settings"]["feed_rate"] == 321
    finally:
        restarted.extensions["microplotter"]["service"].shutdown()


def test_invalid_requests(client):
    assert client.post("/api/design?name=x.svg", data=b"<html/>").status_code == 400
    assert client.put("/api/settings", json={"feed_rate": -1}).status_code == 400
    assert client.put("/api/settings", json={"no_such_setting": 1}).status_code == 400
    assert client.post("/api/connect", json={"kind": "grbl"}).status_code == 400
    assert client.post("/api/connect", json={"kind": "marlin"}).status_code == 400
    assert client.post("/api/job").status_code == 409
    assert client.get("/api/camera/stream.mjpg").status_code == 404
    assert client.put("/api/camera", json={"source": "nonsense"}).status_code == 400


def test_profiles(client):
    assert "microplotter" in client.get("/api/profiles").get_json()
    assert client.post("/api/profiles/microplotter").status_code == 200
    assert client.post("/api/profiles/missing").status_code == 404


def test_simulated_machine_session(app, client):
    upload(client)
    machine = app.extensions["microplotter"]["service"]
    assert "sim" in [p["device"] for p in client.get("/api/ports").get_json()]

    assert client.post("/api/connect", json={"kind": "grbl", "port": "sim", "baud": 115200}).status_code == 200
    assert wait_for(lambda: machine.connected)
    assert client.post("/api/jog", json={"dx": 1, "dy": 1, "feed": 3000}).status_code == 200
    assert client.post("/api/action/zero").status_code == 200
    assert client.post("/api/command", json={"line": "$$"}).status_code == 200
    assert wait_for(lambda: not machine.busy)

    state = client.get("/api/state?log=0").get_json()
    assert state["machine"]["connected"] and any("Connected" in e["text"] for e in state["log"])
    newest = state["log"][-1]["id"]
    assert client.get(f"/api/state?log={newest}").get_json()["log"] == []

    assert client.post("/api/job").status_code == 200

    def finished():
        if machine.state.state == "hold":  # the calibration design pauses with M0 between layers
            client.post("/api/action/resume")
        return machine.job and machine.job["result"] == "complete"

    assert wait_for(finished, 20), machine.job
    assert client.post("/api/action/bogus").status_code == 409
    assert client.post("/api/disconnect").status_code == 200
    assert wait_for(lambda: not machine.connected)


def test_split_jpegs():
    first = b"\xff\xd8aaa\xff\xd9"
    second = b"\xff\xd8bbb\xff\xd9"
    buffer = bytearray(b"junk" + first + second + b"\xff\xd8partial")
    assert split_jpegs(buffer) == [first, second]
    assert buffer == bytearray(b"\xff\xd8partial")
