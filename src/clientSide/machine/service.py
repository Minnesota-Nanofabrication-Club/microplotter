"""Owns the controller on one worker thread and broadcasts what happens.

Every browser tab talks to the same machine, so state lives here (server
side), not in the page. Blocking work (connect, commands, homing, jobs) is
queued onto the worker thread; real-time actions (pause, resume, stop, jog
cancel) run immediately on the caller's thread.

Listeners receive ``(event, data)`` tuples from the worker thread; the web
server forwards them to WebSocket clients.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from clientSide.machine.base import Controller, JobCancelled, MachineError, MachineState

log = logging.getLogger(__name__)

Listener = Callable[[str, Any], None]
POLL_INTERVAL = 0.25
LOG_LINES = 300


class MachineService:
    def __init__(self) -> None:
        self._controller: Controller | None = None
        self._tasks: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._listeners: list[Listener] = []
        self._stop_job = threading.Event()
        self.busy = False  # a blocking command or job is running
        self.job: dict | None = None  # {"name", "done", "total", "running"}
        self.state = MachineState()
        self.info = ""
        self.connection: dict = {}
        self.log: deque[dict] = deque(maxlen=LOG_LINES)
        self._thread = threading.Thread(target=self._run, name="machine", daemon=True)
        self._alive = True
        self._thread.start()

    # ------------------------------------------------------------ events
    def subscribe(self, fn: Listener) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def _emit(self, event: str, data: Any = None) -> None:
        for fn in list(self._listeners):
            try:
                fn(event, data)
            except Exception:  # a dead listener must not kill the machine thread
                log.exception("listener failed")

    def message(self, text: str, level: str = "info") -> None:
        entry = {"t": time.time(), "level": level, "text": text}
        self.log.append(entry)
        self._emit("log", entry)

    def _on_status(self, st: MachineState) -> None:
        self.state = st
        self._emit("status", st.to_dict())

    def snapshot(self) -> dict:
        return {
            "connected": self.connected,
            "connection": self.connection,
            "info": self.info,
            "busy": self.busy,
            "status": self.state.to_dict(),
            "job": self.job,
            "log": list(self.log)[-100:],
        }

    @property
    def connected(self) -> bool:
        return self._controller is not None and self._controller.is_open

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._emit("busy", busy)

    # ------------------------------------------------------------ worker
    def _run(self) -> None:
        last_poll = 0.0
        while self._alive:
            try:
                task = self._tasks.get(timeout=POLL_INTERVAL)
            except queue.Empty:
                task = None
            if task is not None:
                task()
            now = time.monotonic()
            if self.connected and not self.busy and now - last_poll >= POLL_INTERVAL:
                last_poll = now
                try:
                    self._controller.poll()
                except MachineError as exc:
                    self.message(str(exc), "error")
                    self._disconnect()

    def _submit(self, fn: Callable[[], None], *, blocking: bool = True) -> None:
        def task() -> None:
            if blocking:
                self._set_busy(True)
            try:
                fn()
            except MachineError as exc:
                self.message(str(exc), "error")
            except Exception as exc:  # keep the worker alive whatever happens
                log.exception("machine task failed")
                self.message(f"internal error: {exc}", "error")
            finally:
                if blocking:
                    self._set_busy(False)

        self._tasks.put(task)

    def _require(self) -> Controller:
        if not self.connected:
            raise MachineError("not connected")
        return self._controller

    # -------------------------------------------------------- connection
    def connect(self, kind: str, **params: Any) -> None:
        def do() -> None:
            self._disconnect()
            ctl = make_controller(kind, on_status=self._on_status,
                                  on_message=lambda m: self.message(m, "machine"), **params)
            self.message(f"connecting to {kind} {params.get('port') or params.get('host', '')}…")
            self.info = ctl.connect()
            self._controller = ctl
            self.connection = {"kind": kind, **{k: v for k, v in params.items() if k != "password"}}
            self.message(f"connected: {self.info}")
            self._emit("connection", {"connected": True, "info": self.info, "connection": self.connection})

        self._submit(do)

    def disconnect(self) -> None:
        if self.job and self.job.get("running"):
            self._stop_job.set()
        self._submit(self._disconnect, blocking=False)

    def _disconnect(self) -> None:
        if self._controller is not None:
            try:
                self._controller.close()
            except Exception:
                pass
            self._controller = None
            self.info = ""
            self._on_status(MachineState())
            self.message("disconnected")
            self._emit("connection", {"connected": False, "info": "", "connection": self.connection})

    # ---------------------------------------------------------- commands
    def command(self, line: str) -> None:
        def do() -> None:
            self.message(f"> {line}", "command")
            for reply in self._require().command(line):
                self.message(reply, "machine")
            self.message(f"{line}: ok")

        self._submit(do)

    def action(self, name: str) -> None:
        """Named machine actions used by the UI buttons."""
        realtime = {
            "pause": lambda c: c.pause(),
            "resume": lambda c: c.resume(),
            "jog_cancel": lambda c: c.jog_cancel(),
        }
        queued = {
            "home": lambda c: c.home(),
            "unlock": lambda c: c.unlock(),
            "zero": lambda c: c.set_zero(),
            "origin": lambda c: c.goto_zero(),
        }
        if name == "stop":
            self.stop()
        elif name in realtime:
            try:
                realtime[name](self._require())
            except MachineError as exc:
                self.message(str(exc), "error")
        elif name in queued:
            self._submit(lambda: (self.message(name), queued[name](self._require())))
        else:
            raise ValueError(f"unknown action {name!r}")

    def jog(self, dx: float, dy: float, feed: float) -> None:
        self._submit(lambda: self._require().jog(dx, dy, feed))

    def stop(self) -> None:
        """Stop a running job (decelerate, then reset), or reset when idle. Piezo off."""
        if self.job and self.job.get("running"):
            self._stop_job.set()  # the job loop does a controlled stop
            self.message("stopping job…", "warn")
            return
        try:
            self._require().emergency_stop()
            self.message("stopped (soft reset)", "warn")
        except MachineError as exc:
            self.message(str(exc), "error")

    def hardware_stop(self) -> None:
        """Physical stop button: stop the job AND reset at once."""
        self._stop_job.set()
        if self._controller is not None:
            try:
                self._controller.emergency_stop()
            except MachineError:
                pass
        self.message("STOP button pressed", "warn")

    # --------------------------------------------------------------- jobs
    def run_job(self, lines: list[str], name: str) -> None:
        if self.busy or (self.job and self.job.get("running")):
            raise MachineError("machine is busy")
        self._require()

        def progress(done: int, total: int) -> None:
            self.job.update(done=done, total=total)
            self._emit("progress", {"done": done, "total": total})

        def do() -> None:
            self._stop_job.clear()
            self.job = {"name": name, "done": 0, "total": len(lines), "running": True, "result": None}
            self._emit("job", self.job)
            self.message(f"job started: {name} ({len(lines)} lines)")
            try:
                self._require().run_job(lines, progress=progress, stop=self._stop_job)
            except JobCancelled as exc:
                self.job["result"] = f"stopped ({exc})"
            except MachineError as exc:
                self.job["result"] = f"failed: {exc}"
            else:
                self.job["result"] = "complete"
            finally:
                self.job["running"] = False
                level = "info" if self.job["result"] == "complete" else "warn"
                self.message(f"job {self.job['result']}", level)
                self._emit("job", self.job)

        self._submit(do)

    def shutdown(self) -> None:
        self._stop_job.set()
        self._submit(self._disconnect, blocking=False)
        self._alive = False
        self._thread.join(timeout=5)


def make_controller(kind: str, **params: Any) -> Controller:
    if kind == "grbl":
        from clientSide.machine.grbl import GrblController

        return GrblController(params.pop("port"), int(params.pop("baud", 115200)), **params)
    if kind == "duet":
        from clientSide.machine.duet import DuetController

        return DuetController(params.pop("host"), params.pop("password", ""), **params)
    raise ValueError(f"unknown controller kind {kind!r} (grbl or duet)")
