"""Hardware abstraction: one :class:`Controller` interface, one class per board.

* :mod:`~clientSide.machine.grbl` — GRBL 1.1 over USB serial or the Pi UART
  (port ``sim`` = built-in simulator for laptop development)
* :mod:`~clientSide.machine.duet` — Duet 3 / RepRapFirmware over HTTP (untested)
* :mod:`~clientSide.machine.gpio` — optional Pi GPIO stop button and status LED
* :mod:`~clientSide.machine.service` — the worker thread the web server uses
"""

from clientSide.machine.base import Controller, JobCancelled, MachineError, MachineState
from clientSide.machine.service import MachineService, make_controller

__all__ = ["Controller", "JobCancelled", "MachineError", "MachineService", "MachineState", "make_controller"]
