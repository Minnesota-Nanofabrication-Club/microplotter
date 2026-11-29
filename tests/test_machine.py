import threading
import time

import pytest

from clientSide.machine import MachineError, MachineService, make_controller
from clientSide.machine.duet import rrf_program
from clientSide.machine.grbl import GrblController
from clientSide.machine import sim


@pytest.fixture(autouse=True)
def fast_sim(monkeypatch):
    monkeypatch.setattr(sim, "SPEEDUP", 200.0)


def connected_sim(**kw) -> GrblController:
    ctl = GrblController("sim", **kw)
    ctl.connect()
    return ctl


def wait_for(pred, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_sim_connects_and_reports_idle():
    ctl = connected_sim()
    assert "Grbl 1.1" in ctl.info
    assert ctl.state.state == "idle" and ctl.state.wpos == (0, 0, 0)


def test_sim_jog_zero_and_goto():
    ctl = connected_sim()
    ctl.jog(5, -2, 0, 1000)
    assert wait_for(lambda: (ctl.poll(), ctl.state.state == "idle" and ctl.state.wpos[:2] == (5, -2))[1])
    ctl.set_zero()
    ctl.poll()
    assert wait_for(lambda: (ctl.poll(), ctl.state.wpos[:2] == (0, 0))[1])
    assert ctl.state.mpos[:2] == (5, -2)
    ctl.command("G90 G0 X1 Y1")
    assert wait_for(lambda: (ctl.poll(), ctl.state.wpos[:2] == (1, 1))[1])


def test_sim_runs_a_job_with_progress():
    ctl = connected_sim()
    seen = []
    lines = ["G21", "G90", "M3 S1000"] + [f"G1 X{i} Y{i} F3000" for i in range(1, 30)] + ["M5"]
    ctl.run_job(lines, progress=lambda d, t: seen.append((d, t)))
    assert seen[-1] == (len(lines), len(lines))
    ctl.poll()
    assert ctl.state.wpos[:2] == (29, 29)


def test_sim_alarm_after_reset_in_motion():
    ctl = connected_sim()
    ctl.command("G1 X50 Y0 F10")  # long, slow move
    ctl.emergency_stop()
    with pytest.raises(MachineError, match="error:9"):
        for _ in range(20):
            ctl.poll()
            ctl.command("G0 X0")
    ctl.unlock()
    ctl.command("G0 X0")


def test_service_connect_command_and_job():
    svc = MachineService()
    events = []
    svc.subscribe(lambda ev, data: events.append((ev, data)))
    try:
        svc.connect("grbl", port="sim", baud=115200)
        assert wait_for(lambda: svc.connected)
        svc.jog(1, 2, 0, 2000)
        assert wait_for(lambda: svc.state.wpos is not None and svc.state.wpos[:2] == (1, 2))
        svc.run_job(["G21", "G1 X3 Y3 F3000", "G1 X4 Y3"], "t")
        assert wait_for(lambda: svc.job and svc.job["result"] == "complete")
        kinds = {e for e, _ in events}
        assert {"connection", "status", "log", "busy", "job"} <= kinds
        with pytest.raises(ValueError):
            svc.action("explode")
    finally:
        svc.shutdown()


def test_service_stop_cancels_job():
    svc = MachineService()
    try:
        svc.connect("grbl", port="sim", baud=115200)
        assert wait_for(lambda: svc.connected)
        sim.SPEEDUP = 1.0
        svc.run_job(["G1 X80 Y0 F60"] * 1 + ["G1 X0 Y0"], "slow")
        assert wait_for(lambda: svc.job and svc.job["running"])
        time.sleep(0.3)
        svc.stop()
        assert wait_for(lambda: svc.job["result"] and "stopped" in svc.job["result"], 8)
    finally:
        svc.shutdown()


def test_service_requires_connection():
    svc = MachineService()
    try:
        with pytest.raises(MachineError):
            svc.run_job(["G0 X0"], "x")
    finally:
        svc.shutdown()


def test_make_controller_rejects_unknown_kind():
    with pytest.raises(ValueError):
        make_controller("marlin")


def test_rrf_program_rewrites_m0_only():
    out = rrf_program(["G21", "M0 ; next layer", "  m0", "M03 S1000", "M5", "G1 X1 ; M0 in comment"])
    assert out.splitlines() == ["G21", "M226 ; next layer", "  M226", "M03 S1000", "M5", "G1 X1 ; M0 in comment"]


def test_sim_feed_hold_and_resume():
    ctl = connected_sim()
    sim.SPEEDUP = 1.0
    ctl.command("G1 X10 F600")  # 1 s
    time.sleep(0.2)
    ctl.pause()
    ctl.poll()
    assert wait_for(lambda: (ctl.poll(), ctl.state.state == "hold")[1])
    x = ctl.state.wpos[0]
    time.sleep(0.3)
    ctl.poll()
    assert ctl.state.wpos[0] == pytest.approx(x)
    ctl.resume()
    assert wait_for(lambda: (ctl.poll(), ctl.state.state == "idle")[1], 3)
    assert ctl.state.wpos[0] == 10


def test_sim_z_jog_move_to_and_axis_zero():
    ctl = connected_sim()
    ctl.jog(0, 0, -2, 1000)
    assert wait_for(lambda: (ctl.poll(), ctl.state.wpos == (0, 0, -2))[1])
    ctl.move_to(3, None, 1, 2000)
    assert wait_for(lambda: (ctl.poll(), ctl.state.wpos == (3, 0, 1))[1])
    ctl.set_zero("z")
    assert wait_for(lambda: (ctl.poll(), ctl.state.wpos == (3, 0, 0))[1])
    with pytest.raises(ValueError):
        ctl.set_zero("q")
