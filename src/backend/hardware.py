"""One object for all of the microplotter's hardware.

:class:`Hardware` owns the motion board (:class:`~backend.machine.MachineService`,
GRBL now, Duet 3 later), the piezo board (:class:`~backend.piezo.PiezoService`)
and the alignment offset (:class:`~backend.alignment.Alignment`). The web
routes in :mod:`backend.api` call only this class, so a script, a test or a
future user interface gets the same behaviour as the browser.

Operations that involve both boards live here rather than in either service:

* :meth:`Hardware.stop` and :meth:`Hardware.emergency_stop` stop motion
  **and** switch the piezo off, whatever
  mode the Pico is in (GRBL dropping its dispenser output only stops
  the piezo in ``external`` mode).
* :meth:`Hardware.zero_at_marker` and :meth:`Hardware.goto_marker` set and
  check the work zero from an alignment marker.
"""

from __future__ import annotations

import logging
from pathlib import Path

from backend.alignment import Alignment
from backend.machine import MachineError, MachineService
from backend.machine.grbl_protocol import list_ports
from backend.piezo import PiezoError, PiezoService

log = logging.getLogger(__name__)

PORT_ALIASES = (("/dev/piezo", "Piezo board (Pico)"), ("/dev/grbl", "GRBL board"))

#: Errors raised by hardware operations (:class:`MachineError` or :class:`PiezoError`);
#: the web API answers them with HTTP 409.
#:
#: :meta hide-value:
HardwareError = (MachineError, PiezoError)


class Hardware:
    """The motion board, the piezo board and the alignment offset, shared by every client."""

    def __init__(
        self,
        motion: MachineService | None = None,
        piezo: PiezoService | None = None,
        alignment: Alignment | None = None,
        data_dir: Path | None = None,
    ) -> None:
        self.motion = motion or MachineService()
        self.piezo = piezo or PiezoService(self.motion.message)
        self.alignment = alignment or Alignment(data_dir)

    def snapshot(self) -> dict:
        """Both boards' state and the alignment, as plain data."""
        return {"motion": self.motion.snapshot(), "piezo": self.piezo.snapshot(), "alignment": self.alignment.to_dict()}

    @staticmethod
    def ports() -> list[dict]:
        """Serial ports, with the Pi's udev aliases first and the simulator last."""
        found = [{"device": device, "description": description} for device, description in list_ports()]
        for alias, description in PORT_ALIASES:
            if Path(alias).exists():
                found.insert(0, {"device": alias, "description": description})
        found.append({"device": "sim", "description": "Simulator"})
        return found

    def stop(self) -> None:
        """Stop everything: stop the job (decelerating) or reset the motion board, and switch the piezo off.

        Each board is stopped even if the other one fails or is not connected.
        """
        if self.motion.connected:
            self.motion.stop()
        self._piezo_off()

    def emergency_stop(self) -> None:
        """Soft-reset the motion board at once (no deceleration) and switch the piezo off; for the GPIO stop button."""
        if self.motion.connected:
            self.motion.reset()
        self._piezo_off()

    def _require_motion(self) -> None:
        """Raise :class:`MachineError` unless the motion board is connected and not running a job."""
        if not self.motion.connected:
            raise MachineError("connect to the machine first")
        if self.motion.job_running:
            raise MachineError("a job is running")

    def _piezo_off(self) -> None:
        """Switch the piezo output off if the board is connected, logging failures."""
        if self.piezo.connected:
            try:
                self.piezo.off()
            except PiezoError as exc:
                self.motion.message(f"Could not switch the piezo off: {exc}", "error")

    def zero_at_marker(self) -> dict:
        """The tip is on the alignment marker: make marker + start offset the XY work zero.

        Returns the work position given to the current position.
        """
        self._require_motion()
        position = self.alignment.zero_position()
        ox, oy = self.alignment.offset
        self.motion.message(f"Alignment: tip on the marker, work zero = marker + ({ox:g}, {oy:g}) mm")
        self.motion.set_position(**position)
        return position

    def goto_marker(self, feed: float) -> dict:
        """Move the tip back to the alignment marker (``-offset`` in work coordinates) to check the zero."""
        self._require_motion()
        x, y = self.alignment.marker
        self.motion.move_to(x, y, None, feed)
        return {"x": x, "y": y}

    def run_job(self, lines: list[str], name: str) -> None:
        """Send a program to the motion board."""
        self.motion.run_job(lines, name)

    def shutdown(self) -> None:
        """Switch the piezo off, then stop and disconnect both boards."""
        try:
            self.piezo.disconnect()
        except PiezoError:
            log.exception("error while disconnecting the piezo board")
        self.motion.shutdown()
