"""GRBL 1.1 controller, using :class:`backend.machine.grbl_protocol.Grbl` for the serial protocol.

The port is the Arduino's USB serial device (``/dev/ttyUSB0``, ``/dev/ttyACM0``,
or ``/dev/grbl`` from the udev rule in ``deploy/``) or the Raspberry Pi's UART
on GPIO 14/15 (``/dev/serial0``). The UART uses 3.3 V logic and an Arduino Uno
5 V, so the Uno's TX line needs a level shifter.

The port name ``sim`` connects to :class:`backend.machine.sim.SimulatedGrbl`.
"""

from __future__ import annotations

import threading

from backend.machine.grbl_protocol import Grbl, GrblError, GrblStatus, StreamCancelled
from backend.machine.base import Controller, JobCancelled, MachineError, MachineState

_STATE_MAP = {
    "Idle": "idle", "Run": "run", "Hold": "hold", "Jog": "jog", "Alarm": "alarm",
    "Door": "door", "Check": "check", "Home": "home", "Sleep": "sleep",
}


def normalise(st: GrblStatus) -> MachineState:
    """Convert a GRBL status report to a :class:`MachineState`."""
    return MachineState(
        state=_STATE_MAP.get(st.base_state, "unknown"),
        detail=st.state,
        wpos=st.wpos,
        mpos=st.mpos,
    )


class GrblController(Controller):
    """A GRBL board on a serial port; ``serial_factory`` replaces pyserial in tests."""

    kind = "grbl"

    def __init__(self, port: str, baudrate: int = 115200, *, serial_factory=None, **kw) -> None:
        super().__init__(**kw)
        if port == "sim" and serial_factory is None:
            from backend.machine.sim import SimulatedGrbl

            serial_factory = SimulatedGrbl
        self.port = port
        self._grbl = Grbl(
            port,
            baudrate,
            on_status=lambda st: self._emit_status(normalise(st)),
            on_message=self._emit_message,
            serial_factory=serial_factory,
        )

    def connect(self) -> str:
        """Open the port and wait for GRBL's banner, which is returned."""
        try:
            self.info = self._grbl.open()
        except GrblError as exc:
            raise MachineError(str(exc)) from exc
        self.poll()
        return self.info

    def close(self) -> None:
        """Close the port."""
        self._grbl.close()
        self._emit_status(MachineState())

    @property
    def is_open(self) -> bool:
        """True while the port is open."""
        return self._grbl.is_open

    def poll(self) -> None:
        """Request and read a status report."""
        try:
            self._grbl.request_status()
            self._grbl.poll()
        except Exception as exc:  # e.g. the USB cable was unplugged
            raise MachineError(f"connection lost: {exc}") from exc

    def command(self, line: str, timeout: float = 10.0) -> list[str]:
        """Send one line and wait for ``ok``; ``$H`` gets at least two minutes."""
        if line.strip().upper() == "$H":
            timeout = max(timeout, 120.0)
        try:
            return self._grbl.command(line, timeout=timeout)
        except GrblError as exc:
            raise MachineError(str(exc)) from exc

    def home(self) -> None:
        """Run the homing cycle (``$H``)."""
        self.command("$H", timeout=120.0)

    def unlock(self) -> None:
        """Clear an alarm lock without homing (``$X``)."""
        self.command("$X")

    def jog(self, dx: float, dy: float, dz: float, feed: float) -> None:
        """Relative jog with ``$J=``; cancel it with :meth:`jog_cancel`."""
        words = " ".join(f"{axis}{value:.4f}" for axis, value in zip("XYZ", (dx, dy, dz)) if value)
        if words:
            self.command(f"$J=G91 G21 {words} F{feed:.0f}")

    def move_to(self, x: float | None, y: float | None, z: float | None, feed: float) -> None:
        """Absolute move as a jog (``$J=G90``), so soft limits apply and it can be cancelled."""
        words = " ".join(f"{axis}{value:.4f}" for axis, value in zip("XYZ", (x, y, z)) if value is not None)
        if words:
            self.command(f"$J=G90 G21 {words} F{feed:.0f}")

    def run_job(self, lines, *, progress=None, stop: threading.Event | None = None) -> None:
        """Stream the program with character counting and wait until the machine is idle."""
        try:
            self._grbl.stream(lines, progress=progress, stop=stop)
        except StreamCancelled as exc:
            raise JobCancelled(str(exc)) from exc
        except GrblError as exc:
            raise MachineError(str(exc)) from exc

    def _rt(self, fn) -> None:
        """Call a real-time method of the GRBL connection, converting its errors."""
        try:
            fn()
        except GrblError as exc:
            raise MachineError(str(exc)) from exc

    def pause(self) -> None:
        """Feed hold (``!``)."""
        self._rt(self._grbl.feed_hold)

    def resume(self) -> None:
        """Cycle start (``~``); also continues after ``M0``."""
        self._rt(self._grbl.resume)

    def jog_cancel(self) -> None:
        """Jog cancel (``0x85``)."""
        self._rt(self._grbl.jog_cancel)

    def emergency_stop(self) -> None:
        # A soft reset during fast motion can lose steps; home or set zero again afterwards.
        """Soft reset (Ctrl-X): motion stops at once and the spindle and coolant outputs switch off."""
        self._rt(self._grbl.soft_reset)
