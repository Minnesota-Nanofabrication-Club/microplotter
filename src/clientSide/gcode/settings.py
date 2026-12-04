"""Settings that control converting an SVG design to G-code.

Lengths are in mm, rates in mm/min, times in seconds. Settings are stored as
JSON by the web service and as TOML in machine profiles (``profiles/``); the
keys are the field names of :class:`PlotSettings`.
"""

from __future__ import annotations

import dataclasses
import tomllib
from dataclasses import dataclass, field
from os import PathLike

FLAVORS = ("grbl", "duet")
SCALE_MODES = ("physical", "fit")
ALIGN_MODES = ("page", "bbox")
GROUP_MODES = ("layer", "color", "none")
SVG_UNITS = ("auto", "mm")


@dataclass
class PlotSettings:
    """Everything that controls a conversion.

    Machine
        ``flavor``: G-code dialect, ``grbl`` or ``duet`` (RepRapFirmware); they
        differ in the pause (``M0`` / ``M226``), dwell (``G4 P`` seconds / ``G4 S``
        seconds) and homing (``$H`` / ``G28``) commands.

    Motion
        ``feed_rate``: speed while dispensing. ``travel_rate``: speed of travel
        moves, or None for ``G0`` rapids at the machine's maximum rate.

    Piezo
        ``tool_on`` / ``tool_off``: G-code that switches the dispenser (``M3``/``M5``
        drive the spindle-enable output, ``M8``/``M9`` the coolant output).
        ``tool_on_dwell`` / ``tool_off_dwell``: pause after switching, before moving.

    Units and placement
        ``svg_unit``: ``auto`` reads lengths as the SVG declares them (a number
        without a unit is a CSS pixel, 1/96 inch); ``mm`` reads one SVG user unit as
        one millimetre, for drawings whose numbers are millimetres but carry no unit.
        ``scale_mode``: ``physical`` keeps the resulting size, ``fit`` scales the
        design to the stage minus ``margin``, keeping its proportions: it fills
        the width or the height, whichever is reached first, and is centred
        along the other; the offset is ignored.
        ``scale``: extra multiplier in physical mode. ``align``: in physical mode,
        whether the SVG ``page`` corner or the design's ``bbox`` corner is placed at
        (``offset_x``, ``offset_y``). ``bed_width`` / ``bed_height``: usable stage
        travel. ``flip_y``: mirror Y, because SVG's Y axis points down and the
        machine's points up.

    Paths
        ``tolerance``: maximum curve-flattening error on the stage. ``group_by``:
        ``layer``, ``color`` or ``none``. ``include``: groups to plot (empty means
        all). ``pause_between_groups``: pause between groups until resumed.
        ``optimize``: merge touching paths and reorder paths to shorten travel.
        ``join_tolerance``: path ends closer than this are merged when optimising.
        ``min_path_length``: drop shorter strokes.

    Program
        ``decimals``: digits after the point in coordinates. ``home_first``: home
        before plotting. ``return_to_origin``: travel to X0 Y0 at the end.
        ``preamble`` / ``postamble``: extra G-code lines after the header and
        before the program end.
    """

    flavor: str = "grbl"

    feed_rate: float = 200.0
    travel_rate: float | None = None

    tool_on: str = "M3 S1000"
    tool_off: str = "M5"
    tool_on_dwell: float = 0.0
    tool_off_dwell: float = 0.0

    svg_unit: str = "auto"
    scale_mode: str = "physical"
    scale: float = 1.0
    align: str = "page"
    bed_width: float = 100.0
    bed_height: float = 100.0
    margin: float = 0.0
    offset_x: float = 0.0
    offset_y: float = 0.0
    flip_y: bool = True

    tolerance: float = 0.01
    group_by: str = "layer"
    include: list[str] = field(default_factory=list)
    pause_between_groups: bool = True
    optimize: bool = True
    join_tolerance: float = 0.005
    min_path_length: float = 0.0

    decimals: int = 3
    home_first: bool = False
    return_to_origin: bool = True
    preamble: str = ""
    postamble: str = ""

    def validate(self) -> None:
        """Raise ``ValueError`` describing the first invalid setting."""
        choices = (("flavor", FLAVORS), ("scale_mode", SCALE_MODES), ("align", ALIGN_MODES),
                   ("group_by", GROUP_MODES), ("svg_unit", SVG_UNITS))
        for name, allowed in choices:
            if getattr(self, name) not in allowed:
                raise ValueError(f"{name} must be one of {', '.join(allowed)}")
        if self.feed_rate <= 0:
            raise ValueError("feed_rate must be positive")
        if self.travel_rate is not None and self.travel_rate <= 0:
            raise ValueError("travel_rate must be positive (or omitted for G0 rapids)")
        if self.scale <= 0:
            raise ValueError("scale must be positive")
        if self.bed_width <= 0 or self.bed_height <= 0:
            raise ValueError("stage size must be positive")
        if self.scale_mode == "fit" and 2 * self.margin >= min(self.bed_width, self.bed_height):
            raise ValueError("margin leaves no room on the stage")
        if self.tolerance <= 0:
            raise ValueError("tolerance must be positive")
        if not 0 <= self.decimals <= 6:
            raise ValueError("decimals must be between 0 and 6")
        if self.tool_on_dwell < 0 or self.tool_off_dwell < 0:
            raise ValueError("dwell times cannot be negative")
        if not self.tool_on.strip() or not self.tool_off.strip():
            raise ValueError("tool_on and tool_off commands are required")

    def to_dict(self) -> dict:
        """The settings as a plain dict (the format of profiles and the web API)."""
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> PlotSettings:
        """Build validated settings from a dict. Unknown keys are an error; dashes in keys are accepted."""
        known = {f.name for f in dataclasses.fields(cls)}
        clean = {k.replace("-", "_"): v for k, v in data.items()}
        unknown = sorted(set(clean) - known)
        if unknown:
            raise ValueError(f"unknown setting(s): {', '.join(unknown)}")
        settings = cls(**clean)
        settings.validate()
        return settings

    @classmethod
    def from_toml(cls, path: str | PathLike[str]) -> PlotSettings:
        """Load settings from a TOML profile such as ``profiles/microplotter.toml``."""
        with open(path, "rb") as fh:
            return cls.from_dict(tomllib.load(fh))

    def replace(self, **changes) -> PlotSettings:
        """A copy with some fields changed."""
        return dataclasses.replace(self, **changes)
