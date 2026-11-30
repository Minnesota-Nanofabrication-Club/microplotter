"""The Raspberry Pi Pico that drives the piezo amplifier board (Piezo Rev C).

The Pico runs the firmware in ``firmware/pico-piezo`` (see its README). It
sets the sine frequency (AD9833), the amplitude (MCP4921 DAC through an AD835
multiplier) and the amplifier enable, and reads a trigger input. It is
connected to the Raspberry Pi by USB and accepts one text command per line:

==================  ===========================================================
Command             Effect
==================  ===========================================================
``status``          Prints one JSON line with the requested and commanded state
``freq HZ``         Sine frequency, 10 kHz to 1 MHz
``amp PERCENT``     Amplitude, 0–100 % of the DAC range; 0 stops the output
``on`` / ``off``    Request output / stop it
``pulse MS``        Output for 1–60000 ms, timed from the amplifier enable
``mode MODE``       ``direct``, ``loopback`` or ``external`` (what switches the amplifier)
==================  ===========================================================

Accepted commands are answered ``OK <command>``; rejected ones
``ERROR <message>; output stopped``, and the firmware stops the output.

In ``external`` mode, ``on`` allows the trigger input to switch the
amplifier. During a job the GRBL board's dispenser output drives that input
(through a 5 V to 3.3 V level shifter), so the piezo switches in step with
motion; the commands here set the waveform and allow manual tests.

Port ``sim`` connects to :class:`SimulatedPiezo` instead of hardware.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

MIN_FREQUENCY = 10_000
MAX_FREQUENCY = 1_000_000
MAX_PULSE_MS = 60_000
MODES = ("direct", "loopback", "external")
STATUS_INTERVAL = 0.5


class PiezoError(RuntimeError):
    """The board did not answer, or rejected a command."""


class SimulatedPiezo:
    """A pretend Pico running the piezo firmware, with pyserial's ``write``/``readline`` interface.

    Follows the firmware's rules: ``on`` needs a non-zero amplitude, ``amp 0``
    and mode changes stop the output, and in loopback mode the trigger reads
    back high whenever output is requested.
    """

    def __init__(self, port: str = "sim", baudrate: int = 115200, timeout: float | None = 1.0, **_kw) -> None:
        self.mode = "loopback"
        self.requested = False
        self.frequency = 440_000.0
        self.amplitude = 0.0
        self.trigger_high = False
        self.pulse_ms: int | None = None
        self._replies: list[bytes] = [b"Rev C Pico H ready. Output OFF. Type help and press Enter.\r\n"]

    def write(self, data: bytes) -> int:
        """Execute each complete command line."""
        for line in data.decode().splitlines():
            if line.strip():
                self._replies.append((self._execute(line.strip()) + "\r\n").encode())
        return len(data)

    def readline(self) -> bytes:
        """The next output line, or ``b''`` if none is waiting."""
        return self._replies.pop(0) if self._replies else b""

    def reset_input_buffer(self) -> None:
        """Discard unread output."""
        self._replies.clear()

    def close(self) -> None:
        """Nothing to release."""

    def _enabled(self) -> bool:
        """Whether the amplifier would be enabled now."""
        if not self.requested:
            return False
        return self.mode != "external" or self.trigger_high

    def _stop(self) -> None:
        """Clear the run request, as the firmware does on off, errors and mode changes."""
        self.requested = False
        self.pulse_ms = None

    def _execute(self, line: str) -> str:
        """The firmware's command handling."""
        words = line.lower().split()
        name = words[0]
        try:
            if name == "status" and len(words) == 1:
                return json.dumps({
                    "mode": self.mode,
                    "requested_on": self.requested,
                    "enable_command_high": self._enabled(),
                    "trigger_input_high": self.trigger_high or (self.mode == "loopback" and self.requested),
                    "gp16_output_high": self.requested if self.mode == "loopback" else None,
                    "frequency_hz": self.frequency,
                    "dds_actual_hz": round(self.frequency * (1 << 28) / 25e6) * 25e6 / (1 << 28),
                    "amplitude_percent": self.amplitude,
                    "dac_target_code": round(self.amplitude * 4095 / 100),
                    "dac_applied_code": round(self.amplitude * 4095 / 100) if self._enabled() else 0,
                    "pulse_ms": self.pulse_ms,
                    "fault": None,
                })
            if name == "off" and len(words) == 1:
                self._stop()
            elif name in ("on", "pulse") and len(words) == (1 if name == "on" else 2):
                if self.amplitude == 0:
                    raise ValueError("set a nonzero amplitude first, for example: amp 5")
                if name == "pulse":
                    ms = int(words[1])
                    if not 1 <= ms <= MAX_PULSE_MS:
                        raise ValueError(f"pulse duration must be 1..{MAX_PULSE_MS} ms")
                    self.pulse_ms = ms
                self.requested = name == "on"
            elif name == "freq" and len(words) == 2:
                value = float(words[1])
                if not MIN_FREQUENCY <= value <= MAX_FREQUENCY:
                    raise ValueError(f"frequency must be between {MIN_FREQUENCY} and {MAX_FREQUENCY} Hz")
                self.frequency = value
            elif name == "amp" and len(words) == 2:
                value = float(words[1])
                if not 0 <= value <= 100:
                    raise ValueError("amplitude must be between 0 and 100 percent")
                self.amplitude = value
                if value == 0:
                    self._stop()
            elif name == "mode" and len(words) == 2:
                if words[1] not in MODES:
                    raise ValueError("mode must be loopback, direct, or external")
                self._stop()
                self.mode = words[1]
            else:
                raise ValueError("unknown command or wrong argument count; type help")
        except ValueError as exc:
            self._stop()
            return f"ERROR {exc}; output stopped"
        return f"OK {line}"


class PiezoBoard:
    """A connection to the Pico. Methods raise :class:`PiezoError` on failure."""

    def __init__(self, port: str, *, serial_factory: Callable[..., object] | None = None, timeout: float = 2.0) -> None:
        self.port = port
        self.timeout = timeout
        if serial_factory is None and port == "sim":
            serial_factory = SimulatedPiezo
        self._factory = serial_factory
        self._serial = None
        self._lock = threading.Lock()
        self.version = ""

    @property
    def is_open(self) -> bool:
        """True while the serial port is open."""
        return self._serial is not None

    def open(self) -> str:
        """Open the port and check that the firmware answers ``status``; returns a description."""
        factory = self._factory
        if factory is None:
            import serial

            factory = serial.Serial
        try:
            self._serial = factory(self.port, 115200, timeout=0.2, write_timeout=1)
        except Exception as exc:
            raise PiezoError(f"cannot open {self.port}: {exc}") from exc
        time.sleep(0.05)
        self._serial.reset_input_buffer()
        try:
            self.status()
        except PiezoError as exc:
            self.close()
            raise PiezoError(f"no piezo firmware answering on {self.port}: {exc}") from exc
        self.version = "Piezo Rev C controller (Pico H)"
        return self.version

    def close(self) -> None:
        """Stop the output if possible and close the port."""
        if self._serial is None:
            return
        try:
            self.command("off")
        except PiezoError:
            pass
        try:
            self._serial.close()
        finally:
            self._serial = None

    def command(self, line: str) -> str:
        """Send one command and return its reply line (``OK …``, or the JSON of ``status``).

        ``ERROR`` replies raise :class:`PiezoError`; the firmware has then stopped the output.
        Other lines (the start-up banner, ``help`` text) are skipped.
        """
        if self._serial is None:
            raise PiezoError("piezo board not connected")
        line = line.strip()
        with self._lock:
            try:
                self._serial.write(line.encode("ascii") + b"\n")
                deadline = time.monotonic() + self.timeout
                while time.monotonic() < deadline:
                    reply = self._serial.readline().decode("ascii", "replace").strip()
                    if reply.startswith(("OK", "{")):
                        return reply
                    if reply.startswith("ERROR"):
                        raise PiezoError(reply.removeprefix("ERROR").strip())
            except PiezoError:
                raise
            except Exception as exc:
                raise PiezoError(f"connection to the piezo board lost: {exc}") from exc
        raise PiezoError(f"no reply to {line!r}")

    def status(self) -> dict:
        """The firmware's ``status`` fields (see ``firmware/pico-piezo/README.md``)."""
        reply = self.command("status")
        try:
            return json.loads(reply)
        except ValueError as exc:
            raise PiezoError(f"unexpected status reply: {reply[:80]}") from exc

    def on(self) -> None:
        """Request output (in external mode: allow the trigger to switch it)."""
        self.command("on")

    def off(self) -> None:
        """Stop the output."""
        self.command("off")

    def pulse(self, ms: int) -> None:
        """Request output for ``ms`` milliseconds."""
        self.command(f"pulse {int(ms)}")

    def set_frequency(self, hz: float) -> None:
        """Set the sine frequency in Hz."""
        self.command(f"freq {hz:g}")

    def set_amplitude(self, percent: float) -> None:
        """Set the amplitude in percent of the DAC range."""
        self.command(f"amp {percent:g}")

    def set_mode(self, mode: str) -> None:
        """Select ``direct``, ``loopback`` or ``external`` triggering; this stops the output."""
        self.command(f"mode {mode}")


class PiezoService:
    """The piezo board shared by every web client. ``log_message(text, level)`` receives log entries."""

    def __init__(self, log_message: Callable[[str, str], None] | None = None) -> None:
        self._board: PiezoBoard | None = None
        self._log = log_message or (lambda text, level: log.info(text))
        self.state: dict = {}
        self._read_at = 0.0

    @property
    def connected(self) -> bool:
        """True while a board is connected."""
        return self._board is not None and self._board.is_open

    def snapshot(self) -> dict:
        """Connection and board state for the web interface.

        ``on`` is whether the amplifier is enabled now; ``requested`` whether
        output was requested (in external mode it then waits for the trigger).
        """
        if not self.connected:
            return {"connected": False, "port": None, "version": ""}
        if time.monotonic() - self._read_at > STATUS_INTERVAL:
            try:
                self.refresh()
            except PiezoError as exc:
                self._log(f"Piezo board stopped answering: {exc}", "error")
                self._board = None
                self.state = {}
                return {"connected": False, "port": None, "version": ""}
        s = self.state
        return {
            "connected": True,
            "port": self._board.port,
            "version": self._board.version,
            "mode": s.get("mode"),
            "on": bool(s.get("enable_command_high")),
            "requested": bool(s.get("requested_on")),
            "trigger_high": bool(s.get("trigger_input_high")),
            "frequency": s.get("frequency_hz"),
            "amplitude": s.get("amplitude_percent"),
            "pulse_ms": s.get("pulse_ms"),
            "fault": s.get("fault"),
        }

    def connect(self, port: str) -> None:
        """Connect to the Pico on ``port`` (``sim`` for the simulator)."""
        self.disconnect()
        board = PiezoBoard(port)
        version = board.open()
        self._board = board
        self._log(f"Piezo board connected: {version} on {port}", "info")
        self.refresh()

    def disconnect(self) -> None:
        """Stop the output and close the connection."""
        if self._board is not None:
            self._board.close()
            self._board = None
            self.state = {}
            self._log("Piezo board disconnected", "info")

    def refresh(self) -> dict:
        """Read the board's state."""
        self.state = self._require().status()
        self._read_at = time.monotonic()
        return self.state

    def on(self) -> None:
        """Request output."""
        self._run(lambda board: board.on(), "Piezo on")

    def off(self) -> None:
        """Stop the output."""
        self._run(lambda board: board.off(), "Piezo off")

    def pulse(self, ms: float) -> None:
        """Request output for ``ms`` milliseconds (whole milliseconds, 1 to 60000)."""
        if not 1 <= ms <= MAX_PULSE_MS or ms != int(ms):
            raise PiezoError(f"pulse length must be a whole number of ms from 1 to {MAX_PULSE_MS}")
        self._run(lambda board: board.pulse(int(ms)), f"Piezo pulse {int(ms)} ms")

    def configure(self, frequency: float | None = None, amplitude: float | None = None,
                  mode: str | None = None) -> None:
        """Set any of frequency (Hz), amplitude (%) and trigger mode."""
        if mode is not None and mode not in MODES:
            raise PiezoError(f"mode must be one of {', '.join(MODES)}")

        def apply(board: PiezoBoard) -> None:
            """Send the mode first (it stops the output), then frequency and amplitude."""
            if mode is not None:
                board.set_mode(mode)
            if frequency is not None:
                board.set_frequency(frequency)
            if amplitude is not None:
                board.set_amplitude(amplitude)

        self._run(apply, None)
        s = self.state
        self._log(f"Piezo set: {s.get('frequency_hz'):g} Hz, {s.get('amplitude_percent'):g} %, mode {s.get('mode')}", "info")

    def command(self, line: str) -> str:
        """Send a raw command line and return the reply."""
        board = self._require()
        try:
            reply = board.command(line)
        finally:
            self.refresh()
        self._log(f"piezo> {line}: {reply}", "machine")
        return reply

    def _run(self, action: Callable[[PiezoBoard], None], message: str | None) -> None:
        """Run an action on the board, refresh the state, and log ``message`` if it succeeded."""
        board = self._require()
        try:
            action(board)
        finally:
            self.refresh()
        if message:
            self._log(message, "info")

    def _require(self) -> PiezoBoard:
        """The connected board; raises :class:`PiezoError` when not connected."""
        if not self.connected:
            raise PiezoError("piezo board not connected")
        return self._board
