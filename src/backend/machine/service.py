"""The machine connection shared by every client of the web application.

:class:`MachineService` owns one :class:`~backend.machine.base.Controller`
on a dedicated worker thread. Blocking operations (connecting, commands,
homing, jobs) are queued to that thread and run one at a time; real-time
operations (pause, resume, stop, jog cancel) run immediately on the calling
thread. While idle the worker polls the controller for status.

State is kept here rather than in the browser, so every open page shows the
same machine. Clients read it with :meth:`MachineService.snapshot` and fetch
new log entries with :meth:`MachineService.log_since`.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from backend.machine.base import Controller, JobCancelled, MachineError, MachineState, normalise_axes

log = logging.getLogger(__name__)

Listener = Callable[[str, Any], None]
POLL_INTERVAL = 0.25
LOG_LENGTH = 1000


class MachineService:
    """Runs a controller on a worker thread and records state and log messages."""

    def __init__(self) -> None:
        self._controller: Controller | None = None
        self._tasks: queue.Queue[Callable[[], None]] = queue.Queue()
        self._listeners: list[Listener] = []
        self._stop_job = threading.Event()
        self._log: deque[dict] = deque(maxlen=LOG_LENGTH)
        self._log_seq = 0
        self._log_lock = threading.Lock()
        self.busy = False
        self.job: dict | None = None
        self.state = MachineState()
        self.info = ""
        self.connection: dict = {}
        self._alive = True
        self._thread = threading.Thread(target=self._run, name="machine", daemon=True)
        self._thread.start()

    @property
    def connected(self) -> bool:
        """True while a controller is connected."""
        return self._controller is not None and self._controller.is_open

    @property
    def job_running(self) -> bool:
        """True while a job is being sent to the machine."""
        return bool(self.job and self.job["running"])

    def snapshot(self) -> dict:
        """Connection, machine state and job progress as plain data."""
        return {
            "connected": self.connected,
            "connection": self.connection,
            "info": self.info,
            "busy": self.busy,
            "status": self.state.to_dict(),
            "job": self.job,
        }

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Call ``listener(event, data)`` on every state change; returns an unsubscribe function.

        Events are ``status``, ``busy``, ``connection``, ``job`` and ``log``.
        Listeners run on the worker thread and must not block.
        """
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    def message(self, text: str, level: str = "info") -> None:
        """Add a log entry. Levels: ``info``, ``warn``, ``error``, ``command``, ``machine``."""
        with self._log_lock:
            self._log_seq += 1
            entry = {"id": self._log_seq, "t": time.time(), "level": level, "text": text}
            self._log.append(entry)
        self._emit("log", entry)

    def log_since(self, last_id: int) -> list[dict]:
        """Log entries newer than ``last_id`` (0 for everything kept)."""
        with self._log_lock:
            return [e for e in self._log if e["id"] > last_id]

    def connect(self, kind: str, **params: Any) -> None:
        """Connect to a board in the background; see :func:`make_controller` for parameters."""

        def task() -> None:
            """Close any existing connection, then connect."""
            self._disconnect()
            target = params.get("port") or params.get("host", "")
            self.message(f"Connecting to {kind} {target}…")
            controller = make_controller(kind, on_status=self._on_status,
                                         on_message=lambda m: self.message(m, "machine"), **params)
            self.info = controller.connect()
            self._controller = controller
            self.connection = {"kind": kind, **{k: v for k, v in params.items() if k != "password"}}
            self.message(f"Connected: {self.info}")
            self._emit("connection", True)

        self._submit(task)

    def disconnect(self) -> None:
        """Stop any job and close the connection."""
        if self.job_running:
            self._stop_job.set()
        self._submit(self._disconnect, blocking=False)

    def command(self, line: str) -> None:
        """Send one raw G-code line or ``$`` command and log the replies."""

        def task() -> None:
            """Send the line and log the replies."""
            self.message(f"> {line}", "command")
            for reply in self._require().command(line):
                self.message(reply, "machine")
            self.message(f"{line}: ok")

        self._submit(task)

    def action(self, name: str) -> None:
        """Run a named action from the user interface.

        Real-time: ``pause``, ``resume``, ``jog_cancel``, ``stop``, ``reset``.
        Queued: ``home``, ``unlock``, ``zero``, ``origin``.
        """
        realtime: dict[str, Callable[[Controller], None]] = {
            "pause": lambda c: c.pause(),
            "resume": lambda c: c.resume(),
            "jog_cancel": lambda c: c.jog_cancel(),
        }
        queued: dict[str, tuple[str, Callable[[Controller], None]]] = {
            "home": ("Homing", lambda c: c.home()),
            "unlock": ("Unlocking", lambda c: c.unlock()),
            "zero": ("Setting work zero", lambda c: c.set_zero()),
            "origin": ("Moving to work zero", lambda c: c.goto_zero()),
        }
        if name == "stop":
            self.stop()
        elif name == "reset":
            self.reset()
        elif name in realtime:
            self._realtime(realtime[name])
        elif name in queued:
            text, method = queued[name]
            self._submit(lambda: (self.message(text), method(self._require())))
        else:
            raise ValueError(f"unknown action {name!r}")

    def jog(self, dx: float, dy: float, dz: float, feed: float) -> None:
        """Move relative to the current position by (dx, dy, dz) mm at ``feed`` mm/min."""
        self._submit(lambda: self._require().jog(dx, dy, dz, feed))

    def move_to(self, x: float | None, y: float | None, z: float | None, feed: float) -> None:
        """Move to a work position; None leaves an axis unchanged."""
        target = " ".join(f"{a}{v:g}" for a, v in zip("XYZ", (x, y, z)) if v is not None)
        self._submit(lambda: (self.message(f"Moving to {target}"), self._require().move_to(x, y, z, feed)))

    def set_zero(self, axes: str) -> None:
        """Make the current position zero on ``axes`` (letters from XYZ)."""
        axes = normalise_axes(axes)
        self._submit(lambda: (self.message(f"Setting work zero on {axes}"), self._require().set_zero(axes)))

    def set_position(self, x: float | None = None, y: float | None = None, z: float | None = None) -> None:
        """Give the current position these work coordinates (``G10 L20 P1``); None leaves an axis unchanged."""
        target = " ".join(f"{a}{v:g}" for a, v in zip("XYZ", (x, y, z)) if v is not None)
        if not target:
            raise ValueError("give at least one of x, y, z")
        self._submit(lambda: (self.message(f"Setting the current position to {target}"),
                              self._require().set_position(x, y, z)))

    def stop(self) -> None:
        """Stop the running job (decelerate, then reset), or reset the board when no job runs."""
        if self.job_running:
            self._stop_job.set()
            self.message("Stopping job…", "warn")
        else:
            self.reset()

    def reset(self) -> None:
        """Stop all motion immediately and switch the dispenser off."""
        if self.job_running:
            self._stop_job.set()
        self._realtime(lambda c: c.emergency_stop())
        self.message("Soft reset", "warn")

    def run_job(self, lines: list[str], name: str) -> None:
        """Send a G-code program to the machine. Raises :class:`MachineError` if busy or not connected."""
        if self.busy or self.job_running:
            raise MachineError("machine is busy")
        self._require()

        def progress(done: int, total: int) -> None:
            """Record and report progress."""
            self.job.update(done=done, total=total)
            self._emit("job", self.job)

        def task() -> None:
            """Run the job and record how it ended."""
            self._stop_job.clear()
            self.job = {"name": name, "done": 0, "total": len(lines), "running": True, "result": None}
            self._emit("job", self.job)
            self.message(f"Job started: {name}, {len(lines)} lines")
            try:
                self._require().run_job(lines, progress=progress, stop=self._stop_job)
                self.job["result"] = "complete"
            except JobCancelled as exc:
                self.job["result"] = f"stopped ({exc})"
            except MachineError as exc:
                self.job["result"] = f"failed: {exc}"
            finally:
                self.job["running"] = False
                self.message(f"Job {self.job['result']}", "info" if self.job["result"] == "complete" else "warn")
                self._emit("job", self.job)

        self._submit(task)

    def shutdown(self) -> None:
        """Stop the job, disconnect and end the worker thread."""
        self._stop_job.set()
        self._submit(self._disconnect, blocking=False)
        self._alive = False
        self._thread.join(timeout=5)

    def _emit(self, event: str, data: Any) -> None:
        """Call every listener, logging (not raising) their errors."""
        for listener in list(self._listeners):
            try:
                listener(event, data)
            except Exception:
                log.exception("state listener failed")

    def _on_status(self, state: MachineState) -> None:
        """Controller status callback."""
        self.state = state
        self._emit("status", state)

    def _set_busy(self, busy: bool) -> None:
        """Record whether a blocking task is running."""
        self.busy = busy
        self._emit("busy", busy)

    def _require(self) -> Controller:
        """The connected controller; raises :class:`MachineError` when not connected."""
        if not self.connected:
            raise MachineError("not connected")
        return self._controller

    def _realtime(self, method: Callable[[Controller], None]) -> None:
        """Call a real-time controller method now, logging errors."""
        try:
            method(self._require())
        except MachineError as exc:
            self.message(str(exc), "error")

    def _submit(self, fn: Callable[[], None], *, blocking: bool = True) -> None:
        """Queue ``fn`` for the worker thread; ``blocking`` marks the machine busy meanwhile."""

        def task() -> None:
            """Run ``fn``, logging errors instead of raising them."""
            if blocking:
                self._set_busy(True)
            try:
                fn()
            except MachineError as exc:
                self.message(str(exc), "error")
            except Exception as exc:
                log.exception("machine task failed")
                self.message(f"Internal error: {exc}", "error")
            finally:
                if blocking:
                    self._set_busy(False)

        self._tasks.put(task)

    def _run(self) -> None:
        """Worker thread: run queued tasks and poll the controller while idle."""
        last_poll = 0.0
        while self._alive:
            try:
                self._tasks.get(timeout=POLL_INTERVAL)()
            except queue.Empty:
                pass
            now = time.monotonic()
            if self.connected and not self.busy and now - last_poll >= POLL_INTERVAL:
                last_poll = now
                try:
                    self._controller.poll()
                except MachineError as exc:
                    self.message(str(exc), "error")
                    self._disconnect()

    def _disconnect(self) -> None:
        """Close the controller connection and reset the state."""
        if self._controller is None:
            return
        try:
            self._controller.close()
        except Exception:
            log.exception("error while closing the connection")
        self._controller = None
        self.info = ""
        self._on_status(MachineState())
        self.message("Disconnected")
        self._emit("connection", False)


def make_controller(kind: str, **params: Any) -> Controller:
    """Create a controller.

    ``grbl``: ``port`` (serial device, or ``sim`` for the simulator) and ``baud``.
    ``duet``: ``host`` (IP address or name) and optional ``password``.
    Other keyword arguments are passed to the controller (``on_status``, ``on_message``).
    """
    if kind == "grbl":
        from backend.machine.grbl import GrblController

        return GrblController(params.pop("port"), int(params.pop("baud", 115200)), **params)
    if kind == "duet":
        from backend.machine.duet import DuetController

        return DuetController(params.pop("host"), params.pop("password", ""), **params)
    raise ValueError(f"unknown controller kind {kind!r} (expected grbl or duet)")
