"""The microplotter's hardware backend: the GRBL motion board and the Pico piezo board.

Everything that talks to hardware lives in this package; the web interface
(:mod:`clientSide.web`) and scripts use it only through :class:`Hardware` and
the HTTP routes in :mod:`backend.api`.

* :mod:`backend.hardware` — :class:`Hardware`, one object owning the motion
  board, the piezo board and the alignment offset, with a coordinated stop
* :mod:`backend.alignment` — the start offset from an alignment marker to the
  work zero, stored on the Pi
* :mod:`backend.api` — the Flask blueprint serving ``/api/motion/*``,
  ``/api/piezo/*``, ``/api/alignment*`` and ``/api/stop``
* :mod:`backend.machine` — the :class:`~backend.machine.base.Controller`
  interface, the GRBL and Duet controllers, the GRBL serial protocol and a
  GRBL simulator, and the worker thread shared by all web clients
* :mod:`backend.piezo` — the Pico's serial protocol, a simulator and the
  shared piezo service

Quick use from Python, with the simulators::

    from backend import Hardware

    hw = Hardware()
    hw.motion.connect("grbl", port="sim")
    hw.piezo.connect("sim")
    hw.alignment.set(offset_x=2.0, offset_y=1.5)
    hw.zero_at_marker()       # the tip is on the marker: make marker + offset the work zero
"""

from backend.alignment import Alignment
from backend.hardware import Hardware

__all__ = ["Alignment", "Hardware"]
