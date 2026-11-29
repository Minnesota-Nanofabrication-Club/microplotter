"""The Raspberry Pi Pico that drives the piezo amplifier board (Piezo Rev C).

The Pico sets the drive waveform and switches the amplifier: an AD9833 sine
generator (25 MHz clock) sets the frequency, an MCP4921 DAC sets the amplitude
through an AD835 multiplier, and an enable line switches the THS3491
amplifier, which is off by default. A trigger input lets an external 3.3 V
signal switch the output.

The Pico is connected to the Raspberry Pi by USB and speaks a line protocol
over its USB serial port (firmware: ``firmware/pico-piezo/main.py``). Every
command is one line; every reply is one line starting with ``OK`` or ``ERR``.

==================  =======================================================
Command             Effect
==================  =======================================================
``PING``            ``OK microplotter-piezo <version>``
``STATUS``          ``OK on=0 freq=<Hz> amp=<%> trigger=0``
``ON`` / ``OFF``    Switch the amplifier output
``PULSE <ms>``      Output on for ``ms`` milliseconds, then off
``FREQ <Hz>``       Sine frequency, 1 Hz to 12.5 MHz
``AMP <percent>``   Amplitude, 0 to 100 % of the DAC range
``TRIGGER 1|0``     Let the trigger input switch the output (1) or not (0)
==================  =======================================================

During a job the output must switch in step with motion, which the host
cannot guarantee over USB. The GRBL board's dispenser output (``M8``/``M9`` on
the coolant pin, or ``M3``/``M5``) is therefore wired to the trigger input
through a 5 V to 3.3 V level shifter, and ``TRIGGER 1`` is set; the commands
here set the waveform and allow manual tests.

Port ``sim`` connects to :class:`SimulatedPiezo` instead of hardware.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

MAX_FREQUENCY = 12_500_000
MAX_PULSE_MS = 10_000


class PiezoError(RuntimeError):
    """The board did not answer, or answered with ``ERR``."""


class SimulatedPiezo:
    """A pretend Pico running the piezo firmware, with pyserial's ``write``/``readline`` interface."""

    def __init__(self, port: str = "sim", baudrate: int = 115200, timeout: float | None = 1.0, **_kw) -> None:
        self.on = False
        self.frequency = 100_000.0
        self.amplitude = 0.0
        self.trigger = False
        self._replies: list[bytes] = []

    def write(self, data: bytes) -> int:
        """Execute each complete command line."""
        for line in data.decode().splitlines():
            if line.strip():
                self._replies.append((self._execute(line.strip()) + "\r\n").encode())
        return len(data)

    def readline(self) -> bytes:
        """The next reply, or ``b''`` if none is waiting."""
        return self._replies.pop(0) if self._replies else b""

    def reset_input_buffer(self) -> None:
        """Discard unread replies."""
        self._replies.clear()

    def close(self) -> None:
        """Nothing to release."""

    def _execute(self, line: str) -> str:
        """The firmware's command handling."""
        name, _, argument = line.upper().partition(" ")
        try:
            if name == "PING":
                return "OK microplotter-piezo 1 (simulator)"
            if name == "STATUS":
                return f"OK on={int(self.on)} freq={self.frequency:g} amp={self.amplitude:g} trigger={int(self.trigger)}"
            if name in ("ON", "OFF"):
                self.on = name == "ON"
                return "OK"
            if name == "PULSE":
                if not 0 < float(argument) <= MAX_PULSE_MS:
                    return "ERR pulse length out of range"
                return "OK"
            if name == "FREQ":
                value = float(argument)
                if not 1 <= value <= MAX_FREQUENCY:
                    return "ERR frequency out of range"
                self.frequency = value
                return "OK"
            if name == "AMP":
                value = float(argument)
                if not 0 <= value <= 100:
                    return "ERR amplitude out of range"
                self.amplitude = value
                return "OK"
            if name == "TRIGGER":
                self.trigger = argument.strip() == "1"
                return "OK"
        except ValueError:
            return "ERR bad number"
        return f"ERR unknown command {name}"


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
        """Open the port and check that the piezo firmware answers; returns its identification."""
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
            self.version = self.command("PING").removeprefix("OK").strip()
        except PiezoError:
            self.close()
            raise
        return self.version

    def close(self) -> None:
        """Switch the output off if possible and close the port."""
        if self._serial is None:
            return
        try:
            self.command("OFF")
        except PiezoError:
            pass
        try:
            self._serial.close()
        finally:
            self._serial = None

    def command(self, line: str) -> str:
        """Send one command line and return its ``OK`` reply; ``ERR`` replies raise :class:`PiezoError`."""
        if self._serial is None:
            raise PiezoError("piezo board not connected")
        with self._lock:
            try:
                self._serial.write(line.strip().encode("ascii") + b"\n")
                deadline = time.monotonic() + self.timeout
                while time.monotonic() < deadline:
                    reply = self._serial.readline().decode("ascii", "replace").strip()
                    if reply.startswith("OK"):
                        return reply
                    if reply.startswith("ERR"):
                        raise PiezoError(f"{line.strip()}: {reply[3:].strip()}")
            except PiezoError:
                raise
            except Exception as exc:
                raise PiezoError(f"connection to the piezo board lost: {exc}") from exc
        raise PiezoError(f"no reply to {line.strip()!r}")

    def on(self) -> None:
        """Switch the output on."""
        self.command("ON")

    def off(self) -> None:
        """Switch the output off."""
        self.command("OFF")

    def pulse(self, ms: float) -> None:
        """Switch the output on for ``ms`` milliseconds."""
        self.command(f"PULSE {ms:g}")

    def set_frequency(self, hz: float) -> None:
        """Set the sine frequency in Hz."""
        self.command(f"FREQ {hz:g}")

    def set_amplitude(self, percent: float) -> None:
        """Set the amplitude in percent of the full range."""
        self.command(f"AMP {percent:g}")

    def set_trigger(self, enabled: bool) -> None:
        """Let the trigger input (wired to the GRBL board) switch the output."""
        self.command(f"TRIGGER {int(enabled)}")

    def status(self) -> dict:
        """The board's state: ``on``, ``freq``, ``amp`` and ``trigger``."""
        reply = self.command("STATUS").removeprefix("OK").split()
        values = dict(item.split("=", 1) for item in reply if "=" in item)
        return {
            "on": values.get("on") == "1",
            "frequency": float(values.get("freq", 0)),
            "amplitude": float(values.get("amp", 0)),
            "trigger": values.get("trigger") == "1",
        }


class PiezoService:
    """The piezo board shared by every web client. ``log_message(text, level)`` receives log entries."""

    def __init__(self, log_message: Callable[[str, str], None] | None = None) -> None:
        self._board: PiezoBoard | None = None
        self._log = log_message or (lambda text, level: log.info(text))
        self.state: dict = {}

    @property
    def connected(self) -> bool:
        """True while a board is connected."""
        return self._board is not None and self._board.is_open

    def snapshot(self) -> dict:
        """Connection and board state as plain data."""
        return {
            "connected": self.connected,
            "port": self._board.port if self._board else None,
            "version": self._board.version if self._board else "",
            **self.state,
        }

    def connect(self, port: str) -> None:
        """Connect to the Pico on ``port`` (``sim`` for the simulator)."""
        self.disconnect()
        board = PiezoBoard(port)
        version = board.open()
        self._board = board
        self._log(f"Piezo board connected: {version}", "info")
        self.refresh()

    def disconnect(self) -> None:
        """Switch the output off and close the connection."""
        if self._board is not None:
            self._board.close()
            self._board = None
            self.state = {}
            self._log("Piezo board disconnected", "info")

    def refresh(self) -> dict:
        """Read the board's state."""
        self.state = self._require().status()
        return self.state

    def on(self) -> None:
        """Switch the output on."""
        self._require().on()
        self._log("Piezo on", "info")
        self.refresh()

    def off(self) -> None:
        """Switch the output off."""
        self._require().off()
        self._log("Piezo off", "info")
        self.refresh()

    def pulse(self, ms: float) -> None:
        """Pulse the output for ``ms`` milliseconds."""
        if not 0 < ms <= MAX_PULSE_MS:
            raise PiezoError(f"pulse length must be between 0 and {MAX_PULSE_MS} ms")
        self._require().pulse(ms)
        self._log(f"Piezo pulse {ms:g} ms", "info")

    def configure(self, frequency: float | None = None, amplitude: float | None = None,
                  trigger: bool | None = None) -> None:
        """Set any of frequency (Hz), amplitude (%) and trigger mode."""
        board = self._require()
        if frequency is not None:
            board.set_frequency(frequency)
        if amplitude is not None:
            board.set_amplitude(amplitude)
        if trigger is not None:
            board.set_trigger(trigger)
        state = self.refresh()
        self._log(f"Piezo set: {state['frequency']:g} Hz, {state['amplitude']:g} %, "
                  f"trigger {'on' if state['trigger'] else 'off'}", "info")

    def command(self, line: str) -> str:
        """Send a raw command line and return the reply."""
        reply = self._require().command(line)
        self._log(f"piezo> {line}: {reply}", "machine")
        return reply

    def _require(self) -> PiezoBoard:
        """The connected board; raises :class:`PiezoError` when not connected."""
        if not self.connected:
            raise PiezoError("piezo board not connected")
        return self._board
