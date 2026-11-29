"""Controller interface shared by every motion board.

The web UI and job logic only talk to :class:`Controller`, never to GRBL
strings or Duet JSON, so swapping the Arduino/GRBL board for a Duet 3 means
writing one new subclass rather than touching the UI.

Threading contract (the same for every backend):

* ``connect``, ``close``, ``poll``, ``command``, ``jog``, ``home``, ``unlock``,
  ``set_zero``, ``goto_zero`` and ``run_job`` are called from ONE worker thread
  (see :class:`clientSide.machine.service.MachineService`).
* ``pause``, ``resume``, ``jog_cancel`` and ``emergency_stop`` are "real-time"
  and may be called from any thread, including while ``run_job`` is blocking.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field

# Normalised machine states. Backends map their own vocabulary onto these.
STATES = ("disconnected", "idle", "run", "hold", "jog", "home", "alarm", "door", "check", "sleep", "unknown")


class MachineError(RuntimeError):
    """The board rejected a command, raised an alarm, or could not be reached."""


class JobCancelled(MachineError):
    """A running job was stopped on request."""


@dataclass
class MachineState:
    state: str = "disconnected"  # one of STATES
    detail: str = ""  # the board's own wording, e.g. "Hold:0" or "processing"
    wpos: tuple[float, ...] | None = None  # work coordinates, mm
    mpos: tuple[float, ...] | None = None  # machine coordinates, mm
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "state": self.state,
            "detail": self.detail,
            "wpos": list(self.wpos) if self.wpos else None,
            "mpos": list(self.mpos) if self.mpos else None,
            **({"extra": self.extra} if self.extra else {}),
        }


StatusCallback = Callable[[MachineState], None]
MessageCallback = Callable[[str], None]
ProgressCallback = Callable[[int, int], None]


class Controller(ABC):
    """One connection to one motion controller."""

    kind: str = "abstract"

    def __init__(
        self,
        *,
        on_status: StatusCallback | None = None,
        on_message: MessageCallback | None = None,
    ) -> None:
        self.on_status = on_status
        self.on_message = on_message
        self.state = MachineState()
        self.info = ""  # banner / firmware description once connected

    # -- helpers for subclasses
    def _emit_status(self, state: MachineState) -> None:
        self.state = state
        if self.on_status:
            self.on_status(state)

    def _emit_message(self, text: str) -> None:
        if self.on_message:
            self.on_message(text)

    # ------------------------------------------------------------ lifecycle
    @abstractmethod
    def connect(self) -> str:
        """Open the connection; returns a one-line description of the board."""

    @abstractmethod
    def close(self) -> None: ...

    @property
    @abstractmethod
    def is_open(self) -> bool: ...

    @abstractmethod
    def poll(self) -> None:
        """Refresh ``state`` while idle (called a few times a second)."""

    # ------------------------------------------------------------- commands
    @abstractmethod
    def command(self, line: str, timeout: float = 10.0) -> list[str]:
        """Send one raw line and wait for it to be accepted; returns any replies."""

    @abstractmethod
    def home(self) -> None: ...

    @abstractmethod
    def unlock(self) -> None:
        """Clear an alarm/fault without homing."""

    def set_zero(self) -> None:
        """Make the current position work X0 Y0 (G10 L20 works on GRBL and RRF)."""
        self.command("G10 L20 P1 X0 Y0")

    def goto_zero(self) -> None:
        self.command("G90 G0 X0 Y0")

    @abstractmethod
    def jog(self, dx: float, dy: float, feed: float) -> None:
        """Relative move by (dx, dy) mm at ``feed`` mm/min; cancellable."""

    @abstractmethod
    def run_job(
        self,
        lines: list[str],
        *,
        progress: ProgressCallback | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        """Run a G-code program to completion. Raises JobCancelled / MachineError."""

    # ------------------------------------------------------------ real-time
    @abstractmethod
    def pause(self) -> None: ...

    @abstractmethod
    def resume(self) -> None:
        """Continue after a pause or an M0/M226 stop between groups."""

    @abstractmethod
    def jog_cancel(self) -> None: ...

    @abstractmethod
    def emergency_stop(self) -> None:
        """Stop all motion immediately and switch the piezo off."""
