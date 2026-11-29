"""Talking to GRBL 1.1 over USB serial.

Streaming uses GRBL's character-counting protocol: keep sending lines while
the bytes not yet acknowledged with ``ok`` fit in GRBL's 128-byte receive
buffer. That keeps the planner full, so strokes run smoothly instead of
stuttering between lines.

Real-time commands (``?`` ``!`` ``~`` and Ctrl-X) bypass the buffer and may be
sent from another thread while a stream is running; writes are serialised
by a lock. Reads only ever happen on the thread that calls :meth:`Grbl.stream`,
:meth:`Grbl.command` or :meth:`Grbl.poll`.
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass

RX_BUFFER_SIZE = 128  # serial receive buffer of GRBL on an ATmega328P (Uno)
LINE_LIMIT = 80  # GRBL's LINE_BUFFER_SIZE, including the newline

STATUS_QUERY = b"?"
FEED_HOLD = b"!"
CYCLE_START = b"~"
SOFT_RESET = b"\x18"
JOG_CANCEL = b"\x85"

ERRORS = {
    1: "G-code words consist of a letter and a value; letter not found",
    2: "numeric value format is not valid or missing an expected value",
    3: "'$' system command was not recognized or supported",
    4: "negative value received for an expected positive value",
    5: "homing cycle is not enabled via settings ($22)",
    6: "minimum step pulse time must be greater than 3 µs",
    7: "EEPROM read failed; settings restored to defaults",
    8: "'$' command cannot be used unless GRBL is IDLE",
    9: "G-code locked out during alarm or jog state (send $X to unlock)",
    10: "soft limits cannot be enabled without homing also enabled",
    11: "max characters per line exceeded",
    12: "'$' setting value exceeds the maximum step rate supported",
    13: "safety door detected as opened and door state initiated",
    14: "build info or startup line exceeded EEPROM line length limit",
    15: "jog target exceeds machine travel",
    16: "jog command with no '=' or contains prohibited G-code",
    17: "laser mode requires PWM output",
    20: "unsupported or invalid G-code command",
    21: "more than one G-code command from the same modal group",
    22: "feed rate has not yet been set or is undefined",
    23: "G-code command requires an integer value",
    24: "more than one G-code command that requires axis words",
    25: "repeated G-code word found in block",
    26: "no axis words found in a command that requires them",
    27: "line number value is invalid",
    28: "G-code command is missing a required value word",
    29: "G59.x work coordinate systems are not supported",
    30: "G53 only allowed with G0 and G1 motion modes",
    31: "axis words found in block when no command or current modal state uses them",
    32: "G2/G3 arcs require at least one in-plane axis word",
    33: "motion command target is invalid",
    34: "arc radius value is invalid",
    35: "G2/G3 arcs require at least one in-plane offset word",
    36: "unused value words found in block",
    37: "G43.1 offset not assigned to the configured tool length axis",
    38: "tool number greater than max supported value",
}

ALARMS = {
    1: "hard limit triggered; position likely lost, re-home",
    2: "soft limit: motion target exceeds machine travel",
    3: "reset while in motion; position may be lost, re-home",
    4: "probe fail: probe not in expected initial state",
    5: "probe fail: probe did not contact the workpiece",
    6: "homing fail: reset during active homing cycle",
    7: "homing fail: safety door opened during homing",
    8: "homing fail: could not clear limit switch when pulling off",
    9: "homing fail: could not find limit switch within search distance",
}


class GrblError(RuntimeError):
    """GRBL rejected a command, raised an alarm, or could not be reached."""


class StreamCancelled(GrblError):
    """The stream was stopped on request."""


def describe(response: str) -> str:
    """Human-readable text for an ``error:N`` or ``ALARM:N`` response."""
    m = re.fullmatch(r"(error|ALARM):(\d+)", response.strip())
    if not m:
        return response
    table = ERRORS if m.group(1) == "error" else ALARMS
    return f"{response} ({table.get(int(m.group(2)), 'unknown code')})"


def clean_line(line: str) -> str:
    """Strip comments and whitespace so each line costs as few buffer bytes as possible."""
    line = re.sub(r"\([^)]*\)", "", line.split(";", 1)[0])
    return "".join(line.split())


@dataclass
class GrblStatus:
    """One parsed status report.

    ``state`` is GRBL's state word, possibly with a sub-state (``Idle``, ``Run``,
    ``Hold:0``, ``Jog``, ``Alarm``, ``Door:0``, ``Check``, ``Home``, ``Sleep``).
    ``mpos`` and ``wpos`` are machine and work positions in mm when known.
    """

    state: str
    mpos: tuple[float, ...] | None
    wpos: tuple[float, ...] | None
    raw: str

    @property
    def base_state(self) -> str:
        """The state word without its sub-state (``Hold:0`` becomes ``Hold``)."""
        return self.state.split(":", 1)[0]


def parse_status(line: str, wco: tuple[float, ...] | None = None) -> tuple[GrblStatus, tuple[float, ...] | None]:
    """Parse ``<Idle|MPos:...|FS:...>``. Returns the status and the latest WCO.

    GRBL reports either MPos or WPos, and only sends the work coordinate
    offset (WCO) every so often, so the caller keeps the last WCO around.
    """
    fields = line.strip().strip("<>").split("|")
    values: dict[str, tuple[float, ...]] = {}
    for f in fields[1:]:
        key, _, val = f.partition(":")
        try:
            values[key] = tuple(float(v) for v in val.split(","))
        except ValueError:
            continue
    wco = values.get("WCO", wco)
    mpos, wpos = values.get("MPos"), values.get("WPos")
    if mpos is not None and wpos is None and wco is not None:
        wpos = tuple(m - o for m, o in zip(mpos, wco))
    elif wpos is not None and mpos is None and wco is not None:
        mpos = tuple(w + o for w, o in zip(wpos, wco))
    return GrblStatus(fields[0], mpos, wpos, line.strip()), wco


def list_ports() -> list[tuple[str, str]]:
    """[(device, description), ...] for the serial ports on this machine."""
    from serial.tools import list_ports as lp

    return sorted((p.device, p.description or "") for p in lp.comports())


class Grbl:
    """A connection to one GRBL controller."""

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        *,
        on_status: Callable[[GrblStatus], None] | None = None,
        on_message: Callable[[str], None] | None = None,
        serial_factory: Callable[..., object] | None = None,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.on_status = on_status
        self.on_message = on_message
        self._serial_factory = serial_factory
        self._ser = None
        self._lock = threading.Lock()
        self._wco: tuple[float, ...] | None = None
        self.status: GrblStatus | None = None
        self.version: str = ""


    @property
    def is_open(self) -> bool:
        """True while the serial port is open."""
        return self._ser is not None

    def open(self, wake_timeout: float = 4.0) -> str:
        """Open the port and wait for GRBL's banner. Returns the banner line."""
        factory = self._serial_factory
        if factory is None:
            import serial

            factory = serial.Serial
        try:
            self._ser = factory(self.port, self.baudrate, timeout=0.05, write_timeout=2)
        except Exception as exc:
            raise GrblError(f"cannot open {self.port}: {exc}") from exc

        # Opening the port resets an Uno, which prints its banner ~1-2 s later.
        # Boards that do not auto-reset get a soft reset instead.
        banner = self._wait_banner(wake_timeout)
        if banner is None:
            self.realtime(SOFT_RESET)
            banner = self._wait_banner(wake_timeout)
        if banner is None:
            self.close()
            raise GrblError(f"no GRBL banner from {self.port} (wrong port or baud rate?)")
        self.version = banner
        return banner

    def close(self) -> None:
        """Close the serial port."""
        if self._ser is not None:
            try:
                self._ser.close()
            finally:
                self._ser = None

    def __enter__(self) -> Grbl:
        """Open the connection if needed; the ``with`` block closes it."""
        if not self.is_open:
            self.open()
        return self

    def __exit__(self, *exc) -> None:
        """Close the connection."""
        self.close()

    def _wait_banner(self, timeout: float) -> str | None:
        """Read until GRBL's start-up banner arrives; return it, or None after ``timeout`` seconds."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self._readline()
            if line and line.startswith("Grbl"):
                time.sleep(0.05)
                self._ser.reset_input_buffer()  # drop the [MSG:...] chatter after the banner
                return line
        return None

    def _write(self, data: bytes) -> None:
        """Write bytes to the port; serialised so real-time commands can come from other threads."""
        if self._ser is None:
            raise GrblError("not connected")
        with self._lock:
            self._ser.write(data)

    def realtime(self, command: bytes) -> None:
        """Send a real-time command; safe to call from any thread."""
        self._write(command)

    def feed_hold(self) -> None:
        """Decelerate to a stop and hold (``!``)."""
        self.realtime(FEED_HOLD)

    def resume(self) -> None:
        """Cycle start: resumes after a feed hold or an M0 pause."""
        self.realtime(CYCLE_START)

    def soft_reset(self) -> None:
        """Reset GRBL (Ctrl-X): stops motion at once and switches spindle and coolant outputs off."""
        self.realtime(SOFT_RESET)

    def jog_cancel(self) -> None:
        """Decelerate and discard any queued ``$J`` jog moves."""
        self.realtime(JOG_CANCEL)

    def request_status(self) -> None:
        """Ask for a status report (``?``); it is parsed by the next read."""
        self.realtime(STATUS_QUERY)

    def _readline(self) -> str | None:
        """Read one line; status reports are consumed here and return None."""
        if self._ser is None:
            raise GrblError("not connected")
        raw = self._ser.readline()
        if not raw:
            return None
        line = raw.decode("ascii", errors="replace").strip()
        if not line:
            return None
        if line.startswith("<"):
            self.status, self._wco = parse_status(line, self._wco)
            if self.on_status:
                self.on_status(self.status)
            return None
        if line != "ok" and self.on_message:
            self.on_message(describe(line))
        return line

    def poll(self) -> list[str]:
        """Read whatever GRBL has sent (non-status lines are returned)."""
        lines = []
        while self._ser is not None and getattr(self._ser, "in_waiting", 0):
            line = self._readline()
            if line:
                lines.append(line)
        return lines

    def command(self, line: str, timeout: float = 10.0) -> list[str]:
        """Send one line and wait for its ``ok``. Returns lines received before it.

        Use for ``$`` commands, jogs and single G-code lines while no stream is
        running. ``$H`` can take a while, so give it a longer timeout.
        """
        cleaned = clean_line(line)
        if not cleaned:
            return []
        if len(cleaned) >= LINE_LIMIT:
            raise GrblError(f"line longer than {LINE_LIMIT - 1} characters: {cleaned}")
        self._write(cleaned.encode("ascii") + b"\n")
        received: list[str] = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            resp = self._readline()
            if resp is None:
                continue
            if resp == "ok":
                return received
            if resp.startswith(("error:", "ALARM:")):
                raise GrblError(f"{cleaned}: {describe(resp)}")
            received.append(resp)
        raise GrblError(f"timed out waiting for 'ok' after {cleaned}")

    def wait_idle(self, stop: threading.Event | None = None, timeout: float | None = None,
                  interval: float = 0.2) -> None:
        """Block until GRBL reports Idle (motion finished)."""
        deadline = None if timeout is None else time.monotonic() + timeout
        last_query = 0.0
        fresh = False
        while True:
            if stop is not None and stop.is_set():
                self.stop_motion()
                raise StreamCancelled("stopped")
            now = time.monotonic()
            if deadline is not None and now > deadline:
                raise GrblError("timed out waiting for the machine to become idle")
            if now - last_query >= interval:
                self.request_status()
                last_query = now
            before = self.status
            line = self._readline()
            if line and line.startswith("ALARM:"):
                raise GrblError(describe(line))
            if self.status is not before:
                fresh = True
            if fresh and self.status is not None and self.status.base_state == "Idle":
                return

    def stop_motion(self) -> None:
        """Stop as safely as GRBL allows and switch the piezo off.

        Feed hold decelerates without losing steps; a soft reset once the
        machine has stopped then clears the buffers and turns off spindle and
        coolant outputs while keeping the position.
        """
        try:
            self.feed_hold()
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                self.request_status()
                self._readline()
                st = self.status.state if self.status else ""
                if st in ("Hold:0", "Idle", "Alarm") or st.startswith("Door"):
                    break
            self.soft_reset()
            self._wait_banner(3.0)
        except GrblError:
            pass

    def stream(
        self,
        lines: Iterable[str],
        *,
        progress: Callable[[int, int], None] | None = None,
        stop: threading.Event | None = None,
        status_interval: float = 0.25,
    ) -> None:
        """Stream a G-code program and wait for the machine to finish.

        ``progress(done, total)`` is called as GRBL acknowledges lines. Setting
        ``stop`` halts the machine and raises :class:`StreamCancelled`. An
        ``error:`` or ``ALARM:`` response halts the machine and raises
        :class:`GrblError` naming the offending line.
        """
        program = [c for c in (clean_line(ln) for ln in lines) if c]
        for c in program:
            if len(c) >= LINE_LIMIT:
                raise GrblError(f"line longer than {LINE_LIMIT - 1} characters: {c}")
        total = len(program)
        in_flight: deque[int] = deque()  # byte counts of unacknowledged lines
        buffered = 0
        sent = acked = 0
        last_query = 0.0
        if progress:
            progress(0, total)

        while acked < total:
            if stop is not None and stop.is_set():
                self.stop_motion()
                raise StreamCancelled(f"stopped after {acked} of {total} lines")

            while sent < total and buffered + len(program[sent]) + 1 <= RX_BUFFER_SIZE:
                data = program[sent].encode("ascii") + b"\n"
                self._write(data)
                in_flight.append(len(data))
                buffered += len(data)
                sent += 1

            now = time.monotonic()
            if now - last_query >= status_interval:
                self.request_status()
                last_query = now

            resp = self._readline()
            if resp is None:
                continue
            if resp == "ok" or resp.startswith("error:"):
                if not in_flight:
                    continue  # stray ok from before the stream started
                buffered -= in_flight.popleft()
                if resp.startswith("error:"):
                    self.stop_motion()
                    raise GrblError(f"line {acked + 1} '{program[acked]}' rejected: {describe(resp)}")
                acked += 1
                if progress:
                    progress(acked, total)
            elif resp.startswith("ALARM:"):
                raise GrblError(f"alarm during line {acked + 1}: {describe(resp)}")

        self.wait_idle(stop)
