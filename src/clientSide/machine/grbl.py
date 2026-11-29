"""GRBL 1.1 backend: wraps :class:`clientSide.gcode.grbl.Grbl` (USB or GPIO UART).

The serial port can be the Arduino's USB port (``/dev/ttyUSB0``, ``/dev/ttyACM0``,
or the ``/dev/grbl`` symlink the Pi setup script's udev rule creates) or the
Pi's own UART on GPIO 14/15 (``/dev/serial0``). The UART is 3.3 V and an Uno is
5 V: put a level shifter (or at least a divider on the Uno's TX) in between.

Port ``sim`` connects to a built-in simulator instead of real hardware.
"""

from __future__ import annotations

import threading

from clientSide.gcode.grbl import Grbl, GrblError, GrblStatus, StreamCancelled
from clientSide.machine.base import Controller, JobCancelled, MachineError, MachineState

_STATE_MAP = {
    "Idle": "idle", "Run": "run", "Hold": "hold", "Jog": "jog", "Alarm": "alarm",
    "Door": "door", "Check": "check", "Home": "home", "Sleep": "sleep",
}


def normalise(st: GrblStatus) -> MachineState:
    return MachineState(
        state=_STATE_MAP.get(st.base_state, "unknown"),
        detail=st.state,
        wpos=st.wpos,
        mpos=st.mpos,
    )


class GrblController(Controller):
    kind = "grbl"

    def __init__(self, port: str, baudrate: int = 115200, *, serial_factory=None, **kw) -> None:
        super().__init__(**kw)
        if port == "sim" and serial_factory is None:
            from clientSide.machine.sim import SimulatedGrbl

            serial_factory = SimulatedGrbl
        self.port = port
        self._grbl = Grbl(
            port,
            baudrate,
            on_status=lambda st: self._emit_status(normalise(st)),
            on_message=self._emit_message,
            serial_factory=serial_factory,
        )

    # ------------------------------------------------------------ lifecycle
    def connect(self) -> str:
        try:
            self.info = self._grbl.open()
        except GrblError as exc:
            raise MachineError(str(exc)) from exc
        self.poll()
        return self.info

    def close(self) -> None:
        self._grbl.close()
        self._emit_status(MachineState())

    @property
    def is_open(self) -> bool:
        return self._grbl.is_open

    def poll(self) -> None:
        try:
            self._grbl.request_status()
            self._grbl.poll()
        except Exception as exc:  # cable pulled, port vanished
            raise MachineError(f"connection lost: {exc}") from exc

    # ------------------------------------------------------------- commands
    def command(self, line: str, timeout: float = 10.0) -> list[str]:
        if line.strip().upper() == "$H":
            timeout = max(timeout, 120.0)
        try:
            return self._grbl.command(line, timeout=timeout)
        except GrblError as exc:
            raise MachineError(str(exc)) from exc

    def home(self) -> None:
        self.command("$H", timeout=120.0)

    def unlock(self) -> None:
        self.command("$X")

    def jog(self, dx: float, dy: float, feed: float) -> None:
        self.command(f"$J=G91 G21 X{dx:.4f} Y{dy:.4f} F{feed:.0f}")

    def run_job(self, lines, *, progress=None, stop: threading.Event | None = None) -> None:
        try:
            self._grbl.stream(lines, progress=progress, stop=stop)
        except StreamCancelled as exc:
            raise JobCancelled(str(exc)) from exc
        except GrblError as exc:
            raise MachineError(str(exc)) from exc

    # ------------------------------------------------------------ real-time
    def _rt(self, fn) -> None:
        try:
            fn()
        except GrblError as exc:
            raise MachineError(str(exc)) from exc

    def pause(self) -> None:
        self._rt(self._grbl.feed_hold)

    def resume(self) -> None:
        self._rt(self._grbl.resume)

    def jog_cancel(self) -> None:
        self._rt(self._grbl.jog_cancel)

    def emergency_stop(self) -> None:
        # Soft reset: GRBL stops at once and switches spindle/coolant (piezo) off.
        # Position may be lost if it was moving fast; re-home or re-zero after.
        self._rt(self._grbl.soft_reset)
