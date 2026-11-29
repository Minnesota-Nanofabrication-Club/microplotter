"""Layout of the Export tab: which :class:`~clientSide.gcode.PlotSettings` fields appear, and how.

The template ``_export_panel.html`` renders :data:`SECTIONS`; the page script
reads the same attributes from the rendered inputs, so limits, steps and units
are defined only here.
"""

from __future__ import annotations

from dataclasses import dataclass, field

PIEZO_PRESETS = {
    "Spindle enable (M3/M5)": ("M3 S1000", "M5"),
    "Flood coolant (M8/M9)": ("M8", "M9"),
    "Mist coolant (M7/M9)": ("M7", "M9"),
}


@dataclass(frozen=True)
class Field:
    """One form row.

    ``kind`` is ``number``, ``text``, ``select``, ``check``, ``groups`` (the
    layer/colour checklist), ``piezo`` (the output preset menu) or ``rapid``
    (the "Travel with G0 rapids" switch, which sets ``travel_rate`` to null).
    """

    name: str
    label: str
    kind: str
    tip: str
    min: float | None = None
    max: float | None = None
    step: float | None = None
    decimals: int = 0
    unit: str = ""
    options: tuple[tuple[str, str], ...] = field(default_factory=tuple)


SECTIONS: list[tuple[str, list[Field]]] = [
    ("Piezo", [
        Field("piezo_preset", "Output", "piezo", "Which CNC-shield output drives the piezo dispenser"),
        Field("tool_on", "On", "text", "G-code that starts dispensing"),
        Field("tool_off", "Off", "text", "G-code that stops dispensing"),
        Field("tool_on_dwell", "Dwell after on", "number",
              "Wait after switching on, so the droplet stream starts before moving", 0, 10, 0.05, 3, "s"),
        Field("tool_off_dwell", "Dwell after off", "number",
              "Wait after switching off, before travelling", 0, 10, 0.05, 3, "s"),
    ]),
    ("Motion", [
        Field("feed_rate", "Draw feed", "number", "Speed while dispensing", 1, 20000, 10, 1, "mm/min"),
        Field("rapid", "Travel with G0 rapids", "rapid",
              "Travel between paths at GRBL's maximum rate ($110/$111)"),
        Field("travel_rate", "Travel feed", "number",
              "Speed for travel moves when not using G0 rapids", 1, 20000, 50, 1, "mm/min"),
    ]),
    ("Placement", [
        Field("scale_mode", "Scaling", "select", "Plot at the SVG's real size, or scale it to fill the bed",
              options=(("physical", "Physical SVG size"), ("fit", "Fit to bed"))),
        Field("align", "Align", "select", "Place the SVG page corner, or the design's bounding box, at the offset",
              options=(("page", "Page corner"), ("bbox", "Design bounding box"))),
        Field("scale", "Scale", "number", "Size multiplier in physical mode (1 = true size)", 0.001, 1000, 0.1, 4),
        Field("margin", "Margin", "number", "Empty border kept around the design in fit mode", 0, 1000, 0.5, 3, "mm"),
        Field("bed_width", "Bed width", "number", "Usable travel in X", 1, 2000, 1, 2, "mm"),
        Field("bed_height", "Bed height", "number", "Usable travel in Y", 1, 2000, 1, 2, "mm"),
        Field("offset_x", "Offset X", "number", "Shift the design in X from the work origin", -2000, 2000, 0.5, 3, "mm"),
        Field("offset_y", "Offset Y", "number", "Shift the design in Y from the work origin", -2000, 2000, 0.5, 3, "mm"),
        Field("flip_y", "Flip Y (SVG down → machine up)", "check",
              "SVG's Y axis points down; flip it so the plot isn't mirrored"),
    ]),
    ("Paths", [
        Field("group_by", "Group by", "select", "Split the design into groups by SVG layer or stroke colour",
              options=(("layer", "Layer"), ("color", "Colour"), ("none", "Single group"))),
        Field("include", "Plot", "groups", "Untick groups to leave them out of the job"),
        Field("pause_between_groups", "Pause (M0) between groups", "check",
              "Stop with M0 after each group, e.g. to change ink; press Resume to continue"),
        Field("optimize", "Optimise path order", "check", "Reorder paths to reduce travel time"),
        Field("tolerance", "Curve tolerance", "number",
              "How closely curves are approximated by lines; smaller is smoother but longer", 0.0001, 1, 0.005, 4, "mm"),
        Field("home_first", "Home ($H) at start", "check", "Run the homing cycle before plotting"),
    ]),
]
