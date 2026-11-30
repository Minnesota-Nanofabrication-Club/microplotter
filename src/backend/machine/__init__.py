"""Hardware abstraction: one :class:`Controller` interface, one class per board.

* :mod:`~backend.machine.grbl` — GRBL 1.1 over USB serial or the Pi UART
  (port ``sim`` = built-in simulator for laptop development)
* :mod:`~backend.machine.duet` — Duet 3 / RepRapFirmware over HTTP (untested)
* :mod:`~backend.machine.gpio` — optional Pi GPIO stop button and status LED
* :mod:`~backend.machine.service` — the worker thread the web server uses
"""

from backend.machine.base import Controller, JobCancelled, MachineError, MachineState
from backend.machine.service import MachineService, make_controller

__all__ = ["Controller", "JobCancelled", "MachineError", "MachineService", "MachineState", "make_controller"]
