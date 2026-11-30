"""A simulated GRBL board for development and tests.

:class:`SimulatedGrbl` implements the part of the pyserial interface that
:class:`backend.machine.grbl_protocol.Grbl` uses (``write``, ``readline``,
``in_waiting``, ``reset_input_buffer``, ``close``). It answers with a banner,
``ok`` for every line, and status reports, and supports feed hold, resume, soft
reset, ``$J`` jogs, ``G0``/``G1`` moves in absolute or relative mode, ``G10 L20``
work zero, ``M0`` pauses and ``$H``. Moves take as long as their feed rate
implies, divided by :data:`SPEEDUP`, so the head moves visibly in the preview.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections import deque

BANNER = b"Grbl 1.1h ['$' for help] (simulator)\r\n"
SPEEDUP = 4.0
_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")


class SimulatedGrbl:
    """A pretend GRBL 1.1 board. The constructor accepts pyserial's arguments and ignores the port."""

    def __init__(self, port: str = "sim", baudrate: int = 115200, timeout: float | None = 0.05,
                 write_timeout: float | None = None) -> None:
        self.timeout = timeout or 0.05
        self._out: deque[bytes] = deque([BANNER])
        self._cv = threading.Condition()
        self._pending = bytearray()
        self.pos = [0.0, 0.0, 0.0]
        self.wco = [0.0, 0.0, 0.0]
        self.state = "Idle"
        self.relative = False
        self.feed = 500.0
        self.tool_on = False
        self._moves: deque[tuple[list[float], float, str]] = deque()
        self._move_from: list[float] | None = None
        self._move_t0 = 0.0
        self._held_at = 0.0
        self.closed = False

    def write(self, data: bytes) -> int:
        """Receive bytes: real-time characters act at once, complete lines are executed."""
        with self._cv:
            for b in data:
                ch = bytes([b])
                if ch == b"?":
                    self._report()
                elif ch == b"!":
                    if self.state in ("Run", "Jog"):
                        self.state = "Hold:0"
                        self._held_at = time.monotonic()
                elif ch == b"~":
                    if self.state.startswith("Hold"):
                        self._move_t0 += time.monotonic() - self._held_at
                        self.state = "Run" if self._moves else "Idle"
                elif ch == b"\x18":
                    self._reset()
                elif ch == b"\x85":
                    self._jog_cancel()
                elif ch in (b"\r",):
                    continue
                elif ch == b"\n":
                    line = self._pending.decode("ascii", "replace").strip()
                    self._pending.clear()
                    if line:
                        self._handle(line)
                else:
                    self._pending += ch
            self._cv.notify_all()
        return len(data)

    def readline(self) -> bytes:
        """Return the next output line, or ``b''`` after the read timeout."""
        deadline = time.monotonic() + self.timeout
        with self._cv:
            while True:
                self._advance()
                if self._out:
                    return self._out.popleft()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return b""
                self._cv.wait(min(remaining, 0.02))

    @property
    def in_waiting(self) -> int:
        """Number of output bytes ready to read."""
        with self._cv:
            self._advance()
            return sum(len(x) for x in self._out)

    def reset_input_buffer(self) -> None:
        """Discard pending output."""
        with self._cv:
            self._out.clear()

    def close(self) -> None:
        """Mark the port closed."""
        self.closed = True

    def _send(self, text: str) -> None:
        """Queue an output line."""
        self._out.append(text.encode() + b"\r\n")

    def _report(self) -> None:
        """Queue a status report with the current position."""
        self._advance()
        p = self._current()
        mpos = ",".join(f"{v:.3f}" for v in p)
        wco = ",".join(f"{v:.3f}" for v in self.wco)
        self._send(f"<{self.state}|MPos:{mpos}|FS:{self.feed:.0f},0|WCO:{wco}>")

    def _reset(self) -> None:
        """Soft reset: drop queued moves; resetting during motion raises ALARM:3, as on real hardware."""
        self.pos = self._current()
        was_moving = self.state in ("Run", "Jog") or self.state.startswith("Hold")
        self._moves.clear()
        self._move_from = None
        self.tool_on = False
        self.state = "Alarm" if was_moving and not self.state.startswith("Hold") else "Idle"
        self._out.append(BANNER)
        if self.state == "Alarm":
            self._send("ALARM:3")

    def _jog_cancel(self) -> None:
        """Stop a jog where it is."""
        if self.state == "Jog":
            self.pos = self._current()
            self._moves.clear()
            self._move_from = None
            self.state = "Idle"

    def _handle(self, line: str) -> None:
        """Execute one received line and acknowledge it."""
        line = line.upper()
        if self.state == "Alarm" and line not in ("$X", "$H") and not line.startswith("$$"):
            self._send("error:9")
            return
        if line == "$X":
            self.state = "Idle"
            self._send("[MSG:Caution: Unlocked]")
        elif line == "$H":
            self.pos = [0.0, 0.0, 0.0]
            self._moves.clear()
            self.state = "Idle"
        elif line == "$$":
            for k, v in (("$22", "1"), ("$110", "1000"), ("$111", "1000"), ("$130", "100"), ("$131", "100")):
                self._send(f"{k}={v}")
        elif line.startswith("$J="):
            self._queue_move(line[3:], jog=True)
        elif line.startswith("$"):
            pass
        else:
            words = dict(_WORD.findall(line))
            g = [float(x) for x in re.findall(r"G(\d+\.?\d*)", line)]
            if 91 in g:
                self.relative = True
            if 90 in g:
                self.relative = False
            if 10 in g and words.get("L") == "20":
                cur = self._target_end()
                for i, ax in enumerate("XYZ"):
                    if ax in words:
                        self.wco[i] = cur[i] - float(words[ax])
            elif "M" in words and words["M"] in ("3", "4", "7", "8"):
                self.tool_on = True
            elif "M" in words and words["M"] in ("5", "9"):
                self.tool_on = False
            elif "M" in words and words["M"] == "0":
                self._moves.append((self._target_end(), 0.0, "Hold:0"))
            elif any(ax in words for ax in "XYZ"):
                self._queue_move(line, jog=False)
        self._send("ok")

    def _target_end(self) -> list[float]:
        """Machine position after all queued moves."""
        return list(self._moves[-1][0]) if self._moves else self._current()

    def _queue_move(self, text: str, *, jog: bool) -> None:
        """Queue a G0/G1 or jog move from its G-code words."""
        words = dict(_WORD.findall(text))
        rel = jog and "G91" in text or (not jog and self.relative)
        if "F" in words:
            self.feed = float(words["F"])
        rapid = not jog and re.search(r"G0(?!\d)", text)
        start = self._target_end()
        target = list(start)
        for i, ax in enumerate("XYZ"):
            if ax in words:
                v = float(words[ax])
                target[i] = start[i] + v if rel else v + self.wco[i]
        feed = 1000.0 if rapid else self.feed
        self._moves.append((target, feed, "Jog" if jog else "Run"))
        if self.state == "Idle":
            self.state = self._moves[0][2]

    def _current(self) -> list[float]:
        """Machine position now, interpolated along the move in progress."""
        if not self._moves or self._move_from is None:
            return list(self.pos)
        target, feed, _ = self._moves[0]
        dist = math.dist(self._move_from, target)
        now = self._held_at if self.state.startswith("Hold") else time.monotonic()
        t = (now - self._move_t0) * SPEEDUP
        dur = 60.0 * dist / feed if feed > 0 else 0.0
        f = 1.0 if dur <= 0 else t / dur
        if f >= 1.0:
            return list(target)
        return [a + (b - a) * f for a, b in zip(self._move_from, target)]

    def _advance(self) -> None:
        """Complete the moves whose time has elapsed and enter M0 pauses."""
        if self.state.startswith("Hold") or self.state == "Alarm":
            return
        while self._moves:
            target, feed, kind = self._moves[0]
            if kind == "Hold:0":
                self._moves.popleft()
                self.state = "Hold:0"
                self._held_at = time.monotonic()
                return
            if self._move_from is None:
                self._move_from = list(self.pos)
                self._move_t0 = time.monotonic()
                self.state = kind
            if self._current() == target:
                self.pos = list(target)
                self._moves.popleft()
                self._move_from = None
                continue
            return
        if self.state in ("Run", "Jog"):
            self.state = "Idle"
