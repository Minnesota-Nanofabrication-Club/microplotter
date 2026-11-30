"""Alignment: where a job starts relative to an alignment marker on the substrate.

The researcher jogs the piezo tip onto an alignment marker (using the camera),
then sets the work zero from it. The *start offset* says where the design's
origin (X0 Y0 of the program) lies relative to the marker::

    work zero = marker position + start offset

so with the tip on the marker the current position becomes
``(-offset_x, -offset_y)`` in work coordinates (``G10 L20 P1 X-ox Y-oy``), and
the program's X0 Y0 lands ``offset`` millimetres away from the marker. An
offset of (0, 0) makes the marker itself the work zero.

The offset is stored in ``alignment.json`` in the data directory, so it is
shared by every browser and survives restarts.
"""

from __future__ import annotations

import json
import math
import threading
from pathlib import Path

FILE_NAME = "alignment.json"
MAX_OFFSET_MM = 1000.0


class Alignment:
    """The start offset (mm) from the alignment marker to the work zero."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.path = data_dir / FILE_NAME if data_dir else None
        self.offset_x = 0.0
        self.offset_y = 0.0
        self._lock = threading.Lock()
        self._load()

    @property
    def offset(self) -> tuple[float, float]:
        """(offset_x, offset_y) in mm."""
        return self.offset_x, self.offset_y

    @property
    def marker(self) -> tuple[float, float]:
        """The marker's position in work coordinates once the zero was set from it: ``-offset``."""
        return -self.offset_x + 0.0, -self.offset_y + 0.0

    def set(self, offset_x: float | None = None, offset_y: float | None = None) -> None:
        """Change the offset; None keeps an axis. Raises ``ValueError`` for values that are not finite or too large."""
        values = {}
        for name, value in (("offset_x", offset_x), ("offset_y", offset_y)):
            if value is None:
                continue
            value = float(value)
            if not math.isfinite(value) or abs(value) > MAX_OFFSET_MM:
                raise ValueError(f"{name} must be a number between -{MAX_OFFSET_MM:g} and {MAX_OFFSET_MM:g} mm")
            values[name] = value
        with self._lock:
            for name, value in values.items():
                setattr(self, name, value)
            self._save()

    def zero_position(self) -> dict[str, float]:
        """The work position to assign to the tip while it is on the marker: ``{"x": -ox, "y": -oy}``."""
        x, y = self.marker
        return {"x": x, "y": y}

    def to_dict(self) -> dict:
        """JSON-ready data: the offset and the marker's position in work coordinates."""
        return {"offset_x": self.offset_x, "offset_y": self.offset_y, "marker": list(self.marker)}

    def _load(self) -> None:
        """Read the stored offset; a missing or damaged file leaves (0, 0)."""
        if not self.path:
            return
        try:
            data = json.loads(self.path.read_text())
            self.offset_x = float(data.get("offset_x", 0.0))
            self.offset_y = float(data.get("offset_y", 0.0))
        except (OSError, ValueError, TypeError, AttributeError):
            self.offset_x = self.offset_y = 0.0

    def _save(self) -> None:
        """Write the offset. Must be called with the lock held."""
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".part")
        temporary.write_text(json.dumps({"offset_x": self.offset_x, "offset_y": self.offset_y}, indent=2))
        temporary.replace(self.path)
