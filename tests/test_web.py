import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clientSide.camera import CameraConfig, Camera, split_jpegs
from clientSide.machine import sim
from clientSide.web.server import create_app

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "calibration.svg"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(sim, "SPEEDUP", 200.0)
    app = create_app(camera=Camera(CameraConfig(source="none")), data_dir=tmp_path, gpio=False)
    with TestClient(app) as c:
        yield c


def wait_for(pred, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_index_and_health(client):
    assert "Microplotter" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/api/health").json()["ok"] is True


def test_upload_design_settings_and_gcode(client, tmp_path):
    r = client.post("/api/design?name=calibration.svg", content=EXAMPLE.read_bytes())
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["name"] == "calibration.svg" and d["job"]["paths"] > 0 and d["job"]["toolpaths"]
    assert len(d["groups"]) >= 2

    # Plot only the first group.
    r = client.put("/api/settings", json={"include": [d["groups"][0]], "feed_rate": 123})
    assert r.status_code == 200, r.text
    d2 = r.json()
    assert d2["settings"]["feed_rate"] == 123 and d2["job"]["plotted_groups"] == [d["groups"][0]]

    g = client.get("/api/job.gcode")
    assert g.status_code == 200 and "F123" in g.text and "attachment" in g.headers["content-disposition"]

    # Settings and design survive a restart.
    app2 = create_app(camera=Camera(CameraConfig(source="none")), data_dir=tmp_path, gpio=False)
    with TestClient(app2) as c2:
        d3 = c2.get("/api/job").json()
        assert d3["name"] == "calibration.svg" and d3["settings"]["feed_rate"] == 123


def test_bad_inputs_are_400(client):
    assert client.post("/api/design?name=x.svg", content=b"<html/>").status_code == 400
    assert client.put("/api/settings", json={"feed_rate": -1}).status_code == 400
    assert client.put("/api/settings", json={"nonsense": 1}).status_code == 400
    assert client.post("/api/connect", json={"kind": "grbl"}).status_code == 400
    assert client.post("/api/job/run").status_code == 409
    assert client.get("/camera/stream.mjpg").status_code == 404


def test_profiles(client):
    names = client.get("/api/profiles").json()
    assert "microplotter" in names
    assert client.post("/api/profiles/microplotter").status_code == 200
    assert client.post("/api/profiles/nope").status_code == 404


def test_websocket_and_simulated_job(client):
    client.post("/api/design?name=calibration.svg", content=EXAMPLE.read_bytes())
    ports = [p["device"] for p in client.get("/api/ports").json()]
    assert "sim" in ports
    with client.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot" and first["data"]["machine"]["connected"] is False
        assert client.post("/api/connect", json={"kind": "grbl", "port": "sim", "baud": 115200}).status_code == 200
        seen = set()
        while "connection" not in seen:
            seen.add(ws.receive_json()["type"])
    svc = client.app.state.service
    assert wait_for(lambda: svc.connected)
    assert client.post("/api/jog", json={"dx": 1, "dy": 1, "feed": 3000}).status_code == 200
    assert client.post("/api/action/zero").status_code == 200
    assert client.post("/api/command", json={"line": "$$"}).status_code == 200
    assert wait_for(lambda: not svc.busy)
    assert client.post("/api/job/run").status_code == 200

    def finished():  # press Resume at each M0 pause between layers
        if svc.state.state == "hold":
            client.post("/api/action/resume")
        return svc.job and svc.job["result"] == "complete"

    assert wait_for(finished, 20), svc.job
    assert client.post("/api/action/bogus").status_code == 409
    assert client.post("/api/disconnect").status_code == 200
    assert wait_for(lambda: not svc.connected)


def test_split_jpegs():
    a = b"\xff\xd8" + b"aaa" + b"\xff\xd9"
    b = b"\xff\xd8" + b"bbb" + b"\xff\xd9"
    buf = bytearray(b"junk" + a + b + b"\xff\xd8partial")
    assert split_jpegs(buf) == [a, b]
    assert buf == bytearray(b"\xff\xd8partial")
