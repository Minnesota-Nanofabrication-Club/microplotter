"""Duet 3 controller (RepRapFirmware 3, standalone mode, HTTP over Ethernet).

Written from the RepRapFirmware HTTP API documentation and not yet tested on
a board.

This class hides the differences from GRBL:

* Commands and status use HTTP requests (``rr_gcode``, ``rr_reply``,
  ``rr_model``) instead of a serial line.
* A job is uploaded as a file and started with ``M32`` instead of streamed.
* Status comes from the JSON object model.
* ``M0`` stops a job on RepRapFirmware, so pauses between groups are rewritten
  to ``M226`` on upload.

Homing (``G28``) runs the board's ``homeall.g``, and ``M3``/``M5`` drive the
piezo output only when CNC mode (``M453``) is set in ``config.g``.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from clientSide.machine.base import Controller, JobCancelled, MachineError, MachineState

JOB_PATH = "0:/gcodes/microplotter.gcode"

_STATE_MAP = {
    "idle": "idle", "busy": "run", "processing": "run", "simulating": "run",
    "paused": "hold", "pausing": "hold", "resuming": "run", "cancelling": "run",
    "halted": "alarm", "off": "alarm", "changingTool": "run", "starting": "unknown",
    "updating": "unknown",
}


def rrf_program(lines: list[str]) -> str:
    """The program as uploaded to the Duet, with ``M0`` pauses replaced by ``M226``."""
    return "\n".join(_M0.sub(r"\1M226", line) for line in lines) + "\n"


_M0 = re.compile(r"^(\s*)M0+(?![\d.])", re.IGNORECASE)


class DuetController(Controller):
    """A Duet board at ``host`` (address or name), with its optional password."""

    kind = "duet"

    def __init__(self, host: str, password: str = "", *, timeout: float = 5.0, **kw) -> None:
        super().__init__(**kw)
        self.base = host if host.startswith("http") else f"http://{host}"
        self.password = password
        self.timeout = timeout
        self._session: str | None = None
        self._open = False
        self._lock = threading.Lock()

    def _request(self, path: str, params: dict | None = None, body: bytes | None = None) -> bytes:
        """Send an ``rr_*`` request and return the response body."""
        url = f"{self.base}/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET")
        if self._session:
            req.add_header("X-Session-Key", self._session)
        if body is not None:
            req.add_header("Content-Type", "application/octet-stream")
        try:
            with self._lock, urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise MachineError(f"Duet at {self.base}: {exc}") from exc

    def _json(self, path: str, params: dict | None = None, body: bytes | None = None) -> dict:
        """Send an ``rr_*`` request and decode the JSON response."""
        raw = self._request(path, params, body)
        try:
            return json.loads(raw or b"{}")
        except json.JSONDecodeError as exc:
            raise MachineError(f"bad reply from Duet: {raw[:80]!r}") from exc

    def _model(self, key: str) -> object:
        """Read one key of the object model, e.g. ``state`` or ``move.axes``."""
        return self._json("rr_model", {"key": key, "flags": "d99fn"}).get("result")

    def connect(self) -> str:
        """Log in and read the board name and firmware version."""
        reply = self._json("rr_connect", {"password": self.password, "time": time.strftime("%Y-%m-%dT%H:%M:%S")})
        err = reply.get("err", 0)
        if err == 1:
            raise MachineError("Duet rejected the password")
        if err:
            raise MachineError(f"Duet refused the connection (err {err})")
        self._session = str(reply["sessionKey"]) if "sessionKey" in reply else None
        self._open = True
        board = self._model("boards") or [{}]
        b = board[0] if isinstance(board, list) and board else {}
        self.info = f"{b.get('name', 'Duet')} RRF {b.get('firmwareVersion', '?')} at {self.base}"
        self.poll()
        return self.info

    def close(self) -> None:
        """Log out."""
        if self._open:
            try:
                self._request("rr_disconnect")
            except MachineError:
                pass
        self._open = False
        self._session = None
        self._emit_status(MachineState())

    @property
    def is_open(self) -> bool:
        """True after a successful :meth:`connect`."""
        return self._open

    def poll(self) -> None:
        """Read the machine state and the axis positions."""
        status = self._model("state") or {}
        axes = self._model("move.axes") or []
        user = tuple(float(a.get("userPosition", 0.0)) for a in axes)
        machine = tuple(float(a.get("machinePosition", 0.0)) for a in axes)
        raw = status.get("status", "unknown")
        st = MachineState(state=_STATE_MAP.get(raw, "unknown"), detail=raw, wpos=user or None, mpos=machine or None)
        box = status.get("messageBox")
        if box:
            st.extra["message"] = box.get("message", "")
        self._emit_status(st)

    def command(self, line: str, timeout: float = 10.0) -> list[str]:
        """Send G-code, collect the replies, and wait until the machine is idle again."""
        self._json("rr_gcode", {"gcode": line})
        deadline = time.monotonic() + timeout
        replies: list[str] = []
        while time.monotonic() < deadline:
            text = self._request("rr_reply").decode("utf-8", "replace").strip()
            if text:
                replies.append(text)
                if text.lower().startswith("error"):
                    raise MachineError(f"{line}: {text}")
            self.poll()
            if self.state.state in ("idle", "alarm", "hold"):
                break
            time.sleep(0.1)
        for r in replies:
            self._emit_message(r)
        return replies

    def home(self) -> None:
        """Home all axes (``G28``)."""
        self.command("G28", timeout=120.0)

    def unlock(self) -> None:
        """Reset the board after an emergency stop or fault (``M999``); the board restarts."""
        self.command("M999")

    def jog(self, dx: float, dy: float, dz: float, feed: float) -> None:
        """Relative move (``G91``/``G1``/``G90``)."""
        words = " ".join(f"{axis}{value:.4f}" for axis, value in zip("XYZ", (dx, dy, dz)) if value)
        if words:
            self.command(f"G91\nG1 {words} F{feed:.0f}\nG90")

    def move_to(self, x: float | None, y: float | None, z: float | None, feed: float) -> None:
        """Absolute move (``G90``/``G1``)."""
        words = " ".join(f"{axis}{value:.4f}" for axis, value in zip("XYZ", (x, y, z)) if value is not None)
        if words:
            self.command(f"G90\nG1 {words} F{feed:.0f}")

    def run_job(self, lines, *, progress=None, stop: threading.Event | None = None) -> None:
        """Upload the program, start it with ``M32``, and follow its progress until it finishes."""
        total = len(lines)
        body = rrf_program(lines).encode("ascii", "replace")
        reply = self._json("rr_upload", {"name": JOB_PATH, "time": time.strftime("%Y-%m-%dT%H:%M:%S")}, body)
        if reply.get("err", 0):
            raise MachineError("upload to the Duet failed")
        self._json("rr_gcode", {"gcode": f'M32 "{JOB_PATH}"'})
        if progress:
            progress(0, total)
        started = False
        while True:
            if stop is not None and stop.is_set():
                self._json("rr_gcode", {"gcode": "M25"})
                time.sleep(0.5)
                self._json("rr_gcode", {"gcode": "M0"})  # cancels the paused job
                raise JobCancelled("stopped")
            self.poll()
            st = self.state.state
            if st in ("run", "hold"):
                started = True
            job = self._model("job") or {}
            size = (job.get("file") or {}).get("size") or 0
            pos = job.get("filePosition") or 0
            if progress and size:
                progress(min(total, round(total * pos / size)), total)
            if st == "alarm":
                raise MachineError(f"Duet halted: {self.state.extra.get('message', self.state.detail)}")
            if started and st == "idle":
                break
            time.sleep(0.25)
        if progress:
            progress(total, total)

    def pause(self) -> None:
        """Pause the job (``M25``)."""
        self._json("rr_gcode", {"gcode": "M25"})

    def resume(self) -> None:
        """Resume the job (``M24``); also continues after ``M226``."""
        self._json("rr_gcode", {"gcode": "M24"})

    def jog_cancel(self) -> None:
        """Quick stop: abandon queued moves (``M410``)."""
        self._json("rr_gcode", {"gcode": "M410"})

    def emergency_stop(self) -> None:
        """Emergency stop (``M112``); :meth:`unlock` is needed afterwards."""
        self._json("rr_gcode", {"gcode": "M112"})
