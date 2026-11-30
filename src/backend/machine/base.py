"""Controller interface shared by every motion board.

The web application and the job logic use only :class:`Controller`, never
GRBL status strings or Duet JSON, so supporting another board means writing one
subclass.

Threading rules, the same for every subclass:

* ``connect``, ``close``, ``poll``, ``command``, ``jog``, ``home``, ``unlock``,
  ``set_zero``, ``goto_zero`` and ``run_job`` are called from a single worker
  thread (see :class:`backend.machine.service.MachineService`).
* ``pause``, ``resume``, ``jog_cancel`` and ``emergency_stop`` are real-time
  operations and may be called from any thread, including while ``run_job``
  is running.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field

# Machine states shared by all controllers; each controller maps its board's states onto these.
STATES = ("disconnected", "idle", "run", "hold", "jog", "home", "alarm", "door", "check", "sleep", "unknown")


def normalise_axes(axes: str) -> str:
    """Upper-case axis letters in X, Y, Z order. Raises ``ValueError`` for other letters or none."""
    letters = set(axes.upper())
    if not letters or not letters <= set("XYZ"):
        raise ValueError(f"axes must be letters from XYZ, not {axes!r}")
    return "".join(axis for axis in "XYZ" if axis in letters)


class MachineError(RuntimeError):
    """The board rejected a command, raised an alarm, or could not be reached."""


class JobCancelled(MachineError):
    """A running job was stopped on request."""


@dataclass
class MachineState:
    """A status report in board-independent form.

    ``state`` is one of :data:`STATES`; ``detail`` is the board's own wording
    (``Hold:0``, ``processing``). ``wpos`` and ``mpos`` are the work and machine
    positions in mm when known. ``extra`` holds board-specific values, such as a
    Duet message box text.
    """

    state: str = "disconnected"
    detail: str = ""
    wpos: tuple[float, ...] | None = None
    mpos: tuple[float, ...] | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """The state as JSON-ready data."""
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
    """One connection to one motion controller.

    ``on_status`` is called with every new :class:`MachineState` and
    ``on_message`` with every message from the board. ``info`` describes the
    board once connected.
    """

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
        self.info = ""

    def _emit_status(self, state: MachineState) -> None:
        """Record a new state and report it to ``on_status``."""
        self.state = state
        if self.on_status:
            self.on_status(state)

    def _emit_message(self, text: str) -> None:
        """Report a message from the board to ``on_message``."""
        if self.on_message:
            self.on_message(text)

    @abstractmethod
    def connect(self) -> str:
        """Open the connection; returns a one-line description of the board."""

    @abstractmethod
    def close(self) -> None:
        """Close the connection."""

    @property
    @abstractmethod
    def is_open(self) -> bool:
        """True while connected."""

    @abstractmethod
    def poll(self) -> None:
        """Refresh ``state`` while idle (called a few times a second)."""

    @abstractmethod
    def command(self, line: str, timeout: float = 10.0) -> list[str]:
        """Send one raw line and wait for it to be accepted; returns any replies."""

    @abstractmethod
    def home(self) -> None:
        """Run the homing cycle."""

    @abstractmethod
    def unlock(self) -> None:
        """Clear an alarm or fault without homing."""

    def set_zero(self, axes: str = "XY") -> None:
        """Make the current position zero of the work coordinates on ``axes`` (any of X, Y, Z).

        Uses ``G10 L20 P1``, which GRBL and RepRapFirmware both understand.
        """
        words = " ".join(f"{axis}0" for axis in normalise_axes(axes))
        self.command(f"G10 L20 P1 {words}")

    def set_position(self, x: float | None = None, y: float | None = None, z: float | None = None) -> None:
        """Give the current position these work coordinates; None leaves an axis' offset unchanged.

        ``set_position(0, 0)`` is the same as ``set_zero("XY")``. Used to set the
        work zero from an alignment marker (see :mod:`backend.alignment`).
        """
        words = " ".join(f"{axis}{value:.4f}" for axis, value in zip("XYZ", (x, y, z)) if value is not None)
        if not words:
            raise ValueError("give at least one of x, y, z")
        self.command(f"G10 L20 P1 {words}")

    def goto_zero(self) -> None:
        """Move to work X0 Y0."""
        self.command("G90 G0 X0 Y0")

    @abstractmethod
    def jog(self, dx: float, dy: float, dz: float, feed: float) -> None:
        """Relative move by (dx, dy, dz) mm at ``feed`` mm/min; cancellable with :meth:`jog_cancel`."""

    @abstractmethod
    def move_to(self, x: float | None, y: float | None, z: float | None, feed: float) -> None:
        """Move to a position in work coordinates at ``feed`` mm/min; None leaves an axis where it is."""

    @abstractmethod
    def run_job(
        self,
        lines: list[str],
        *,
        progress: ProgressCallback | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        """Run a G-code program to completion.

        ``progress(done, total)`` reports acknowledged lines. Setting ``stop`` stops
        the machine and raises :class:`JobCancelled`; board errors raise
        :class:`MachineError`.
        """

    @abstractmethod
    def pause(self) -> None:
        """Decelerate and hold the current job or move."""

    @abstractmethod
    def resume(self) -> None:
        """Continue after a pause or an M0/M226 stop between groups."""

    @abstractmethod
    def jog_cancel(self) -> None:
        """Stop a jog that is still moving."""

    @abstractmethod
    def emergency_stop(self) -> None:
        """Stop all motion immediately and switch the piezo off."""
