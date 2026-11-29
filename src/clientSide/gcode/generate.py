"""Polylines → GRBL G-code.

The microplotter keeps Z fixed and dispenses with a piezo that is switched on
for every stroke and off for every travel move. Which GRBL output drives the
piezo is a machine detail, so the on/off commands live in :class:`PlotSettings`
(default: spindle enable, ``M3 S1000`` / ``M5``).

Pipeline: place the SVG on the bed (physical units or fit-to-bed) → split into
groups (layer / colour) → order paths to minimise travel → emit G-code.
"""

from __future__ import annotations

import dataclasses
import math
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from os import PathLike
from pathlib import Path

import numpy as np

from clientSide.gcode.svg import Point, Polyline, SvgDocument, group_key, load_svg

SCALE_MODES = ("physical", "fit")
ALIGN_MODES = ("page", "bbox")
GROUP_MODES = ("layer", "color", "none")

# Used only for the time estimate when travel moves are G0 rapids.
RAPID_ESTIMATE_MM_MIN = 1000.0


@dataclass
class PlotSettings:
    """Everything that controls an export. Lengths in mm, rates in mm/min."""

    # Motion
    feed_rate: float = 200.0
    travel_rate: float | None = None  # None → G0 rapids at the machine's $110/$111 max

    # Piezo (tool) control. GRBL M3/M5 = spindle enable pin, M8/M9 = coolant pin.
    tool_on: str = "M3 S1000"
    tool_off: str = "M5"
    tool_on_dwell: float = 0.0  # s to wait after switching on, before moving
    tool_off_dwell: float = 0.0  # s to wait after switching off, before travelling

    # Placement
    scale_mode: str = "physical"  # physical: honour SVG units; fit: fill the bed
    scale: float = 1.0  # extra multiplier, physical mode only
    align: str = "page"  # physical mode: page corner or design bbox goes to the offset
    bed_width: float = 100.0
    bed_height: float = 100.0
    margin: float = 0.0  # fit mode: keep this far from the bed edges
    offset_x: float = 0.0
    offset_y: float = 0.0
    flip_y: bool = True  # SVG Y points down, machine Y points up

    # Paths
    tolerance: float = 0.01  # max curve-flattening error on the bed
    group_by: str = "layer"
    include: list[str] = field(default_factory=list)  # empty → every group
    pause_between_groups: bool = True  # M0 between groups, resume with cycle start
    optimize: bool = True  # reorder/reverse paths to shorten travel
    join_tolerance: float = 0.005  # paths closer than this are drawn without lifting
    min_path_length: float = 0.0  # drop strokes shorter than this

    # Program
    decimals: int = 3
    home_first: bool = False  # emit $H at the start (needs homing switches, $22=1)
    return_to_origin: bool = True
    preamble: str = ""  # extra G-code lines after the standard header
    postamble: str = ""  # extra G-code lines before program end

    def validate(self) -> None:
        if self.scale_mode not in SCALE_MODES:
            raise ValueError(f"scale_mode must be one of {SCALE_MODES}")
        if self.align not in ALIGN_MODES:
            raise ValueError(f"align must be one of {ALIGN_MODES}")
        if self.group_by not in GROUP_MODES:
            raise ValueError(f"group_by must be one of {GROUP_MODES}")
        if self.feed_rate <= 0:
            raise ValueError("feed_rate must be positive")
        if self.travel_rate is not None and self.travel_rate <= 0:
            raise ValueError("travel_rate must be positive (or omitted for G0 rapids)")
        if self.scale <= 0:
            raise ValueError("scale must be positive")
        if self.bed_width <= 0 or self.bed_height <= 0:
            raise ValueError("bed size must be positive")
        if self.scale_mode == "fit" and 2 * self.margin >= min(self.bed_width, self.bed_height):
            raise ValueError("margin leaves no room on the bed")
        if self.tolerance <= 0:
            raise ValueError("tolerance must be positive")
        if not 0 <= self.decimals <= 6:
            raise ValueError("decimals must be between 0 and 6")
        if self.tool_on_dwell < 0 or self.tool_off_dwell < 0:
            raise ValueError("dwell times cannot be negative")
        if not self.tool_on.strip() or not self.tool_off.strip():
            raise ValueError("tool_on and tool_off commands are required")

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> PlotSettings:
        """Build from a dict (e.g. a TOML profile). Unknown keys are an error."""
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
        with open(path, "rb") as fh:
            return cls.from_dict(tomllib.load(fh))

    def replace(self, **changes) -> PlotSettings:
        return dataclasses.replace(self, **changes)


@dataclass
class Toolpath:
    """A stroke in machine coordinates, in the order it will be plotted."""

    group: str
    color: str
    points: list[Point]


@dataclass
class PlotJob:
    gcode: list[str]
    toolpaths: list[Toolpath]
    groups: list[str]
    bounds: tuple[float, float, float, float] | None  # machine coords
    draw_length: float
    travel_length: float
    estimated_seconds: float
    warnings: list[str]

    def text(self) -> str:
        return "\n".join(self.gcode) + "\n"

    def write(self, path: str | PathLike[str]) -> None:
        Path(path).write_text(self.text(), encoding="ascii")

    def summary(self) -> str:
        if self.bounds is None:
            return "empty job (no paths)"
        x0, y0, x1, y1 = self.bounds
        mins, secs = divmod(round(self.estimated_seconds), 60)
        return (
            f"{len(self.toolpaths)} paths in {len(self.groups)} group(s); "
            f"X {x0:.3f}–{x1:.3f}, Y {y0:.3f}–{y1:.3f} mm; "
            f"draw {self.draw_length:.1f} mm, travel {self.travel_length:.1f} mm; "
            f"≈{mins}m{secs:02d}s"
        )


# ---------------------------------------------------------------- public API


def svg_to_gcode(path: str | PathLike[str], settings: PlotSettings | None = None) -> PlotJob:
    """Load an SVG file and build the G-code job for it."""
    settings = settings or PlotSettings()
    settings.validate()
    doc = load_svg(path, settings.tolerance)
    tolerance = flatten_tolerance(doc, settings)
    if tolerance < settings.tolerance:
        doc = load_svg(path, tolerance)
    return build_job(doc, settings, source=Path(path).name)


def flatten_tolerance(doc: SvgDocument, settings: PlotSettings) -> float:
    """Tolerance (document mm) to load the SVG with for ``settings``.

    The flattening tolerance applies in document mm; if the design gets
    enlarged on the bed, it must be flattened finer so the error on the bed
    stays within ``settings.tolerance``.
    """
    scale = _placement(doc, settings)[0]
    return settings.tolerance / scale if scale > 1.0001 else settings.tolerance


def build_job(doc: SvgDocument, settings: PlotSettings, source: str = "") -> PlotJob:
    settings.validate()
    warnings = list(doc.warnings)

    # Group (document order), then filter.
    groups: dict[str, list[Polyline]] = {}
    for pl in doc.polylines:
        groups.setdefault(group_key(pl, settings.group_by), []).append(pl)
    if settings.include:
        missing = [g for g in settings.include if g not in groups]
        if missing:
            warnings.append(f"requested group(s) not in the design: {', '.join(missing)}")
        groups = {k: v for k, v in groups.items() if k in settings.include}

    placed = PlacedDoc(doc, settings)
    toolpaths: list[Toolpath] = []
    for name, polylines in groups.items():
        paths = [placed.map(pl) for pl in polylines]
        if settings.min_path_length > 0:
            paths = [p for p in paths if _length(p) >= settings.min_path_length]
        start = toolpaths[-1].points[-1] if toolpaths else (0.0, 0.0)
        if settings.optimize:
            paths = order_paths(paths, start)
        color = _group_color(polylines)
        toolpaths += [Toolpath(name, color, p) for p in paths]

    if not toolpaths:
        warnings.append("nothing to plot: the design has no visible paths")
    bounds = _bounds(toolpaths)
    if bounds is not None:
        x0, y0, x1, y1 = bounds
        eps = 1e-6
        if x0 < -eps or y0 < -eps or x1 > settings.bed_width + eps or y1 > settings.bed_height + eps:
            warnings.append(
                f"design spans X {x0:.3f}–{x1:.3f}, Y {y0:.3f}–{y1:.3f} mm, outside the "
                f"{settings.bed_width:g}×{settings.bed_height:g} mm bed"
            )

    emitter = _Emitter(settings)
    gcode, draw_len, travel_len, seconds = emitter.emit(toolpaths, source, bounds, placed.scale)
    return PlotJob(
        gcode=gcode,
        toolpaths=toolpaths,
        groups=list(groups),
        bounds=bounds,
        draw_length=draw_len,
        travel_length=travel_len,
        estimated_seconds=seconds,
        warnings=warnings,
    )


# --------------------------------------------------------------- placement


def _placement(doc: SvgDocument, s: PlotSettings) -> tuple[float, float, float]:
    """Return (scale, tx, ty) so that machine = (scale*x + tx, ±scale*y + ty)."""
    bounds = doc.bounds()

    if s.scale_mode == "fit":
        if bounds is None:
            return 1.0, s.offset_x, s.offset_y
        x0, y0, x1, y1 = bounds
        avail_w, avail_h = s.bed_width - 2 * s.margin, s.bed_height - 2 * s.margin
        w, h = x1 - x0, y1 - y0
        scale = min(avail_w / w if w > 0 else math.inf, avail_h / h if h > 0 else math.inf)
        if math.isinf(scale):  # a single point
            scale = 1.0
        left = s.margin + (avail_w - w * scale) / 2 + s.offset_x
        bottom = s.margin + (avail_h - h * scale) / 2 + s.offset_y
        ty = bottom + scale * y1 if s.flip_y else bottom - scale * y0
        return scale, left - scale * x0, ty

    scale = s.scale
    if s.align == "bbox" and bounds is not None:
        x0, y0, _, y1 = bounds
        ty = s.offset_y + scale * y1 if s.flip_y else s.offset_y - scale * y0
        return scale, s.offset_x - scale * x0, ty

    # Page alignment: the SVG page's bottom-left corner lands on the offset.
    page_h = doc.height_mm
    if page_h is None:
        page_h = bounds[3] if bounds else 0.0
    ty = s.offset_y + scale * page_h if s.flip_y else s.offset_y
    return scale, s.offset_x, ty


class PlacedDoc:
    def __init__(self, doc: SvgDocument, settings: PlotSettings) -> None:
        self.scale, self.tx, self.ty = _placement(doc, settings)
        self.sy = -self.scale if settings.flip_y else self.scale

    def map(self, pl: Polyline) -> list[Point]:
        return [(self.scale * x + self.tx, self.sy * y + self.ty) for x, y in pl.points]


def _group_color(polylines: list[Polyline]) -> str:
    """Most common colour in a group, for the preview."""
    counts: dict[str, int] = {}
    for pl in polylines:
        counts[pl.color] = counts.get(pl.color, 0) + 1
    return max(counts, key=counts.__getitem__)


# ------------------------------------------------------------- path order


def order_paths(paths: list[list[Point]], start: Point = (0.0, 0.0)) -> list[list[Point]]:
    """Greedy nearest-neighbour ordering to cut travel.

    Open paths may be drawn in either direction; closed loops are rotated to
    begin at the vertex nearest the pen.
    """
    if len(paths) < 2 and not any(_is_closed(p) for p in paths):
        return [list(p) for p in paths]

    starts = np.array([p[0] for p in paths], dtype=float)
    ends = np.array([p[-1] for p in paths], dtype=float)
    closed = np.array([_is_closed(p) for p in paths])
    remaining = np.ones(len(paths), dtype=bool)
    pos = np.array(start, dtype=float)
    out: list[list[Point]] = []

    for _ in range(len(paths)):
        d_start = np.hypot(*(starts - pos).T)
        d_end = np.where(closed, np.inf, np.hypot(*(ends - pos).T))
        d_start[~remaining] = np.inf
        d_end[~remaining] = np.inf
        i_s, i_e = int(np.argmin(d_start)), int(np.argmin(d_end))
        if d_end[i_e] < d_start[i_s]:
            i, path = i_e, list(reversed(paths[i_e]))
        else:
            i, path = i_s, list(paths[i_s])
            if closed[i]:
                path = _rotate_loop(path, (pos[0], pos[1]))
        remaining[i] = False
        out.append(path)
        pos = np.array(path[-1], dtype=float)
    return out


def _is_closed(path: list[Point]) -> bool:
    return len(path) > 2 and math.dist(path[0], path[-1]) < 1e-9


def _rotate_loop(path: list[Point], pos: Point) -> list[Point]:
    ring = path[:-1]  # drop the duplicated closing point
    pts = np.array(ring, dtype=float)
    k = int(np.argmin(np.hypot(pts[:, 0] - pos[0], pts[:, 1] - pos[1])))
    rotated = ring[k:] + ring[:k]
    return rotated + [rotated[0]]


def _length(path: list[Point]) -> float:
    return sum(math.dist(a, b) for a, b in zip(path, path[1:]))


def _bounds(toolpaths: list[Toolpath]) -> tuple[float, float, float, float] | None:
    xs = [x for tp in toolpaths for x, _ in tp.points]
    ys = [y for tp in toolpaths for _, y in tp.points]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


# ---------------------------------------------------------------- emission


class _Emitter:
    def __init__(self, settings: PlotSettings) -> None:
        self.s = settings
        self.lines: list[str] = []
        self.pos: Point = (0.0, 0.0)
        self.tool_on = False
        self.feed: float | None = None  # last F word emitted
        self.draw_len = 0.0
        self.travel_len = 0.0
        self.seconds = 0.0

    def num(self, v: float) -> str:
        text = f"{v:.{self.s.decimals}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return "0" if text in ("-0", "") else text

    def xy(self, p: Point) -> str:
        return f"X{self.num(p[0])} Y{self.num(p[1])}"

    def emit(
        self, toolpaths: list[Toolpath], source: str, bounds, scale: float
    ) -> tuple[list[str], float, float, float]:
        s = self.s
        L = self.lines
        L.append("; microplotter G-code for GRBL")
        if source:
            L.append(f"; source: {source}")
        L.append(f"; generated: {datetime.now().isoformat(timespec='seconds')}")
        L.append(f"; placement: {s.scale_mode}, scale {scale:.6g}, bed {s.bed_width:g}x{s.bed_height:g} mm")
        if bounds is not None:
            L.append(f"; bounds: X{self.num(bounds[0])}..{self.num(bounds[2])} Y{self.num(bounds[1])}..{self.num(bounds[3])}")
        L.append(f"; piezo: on '{s.tool_on}', off '{s.tool_off}'")
        L += ["G21 ; millimetres", "G90 ; absolute coordinates", "G17", "G94", s.tool_off]
        if s.home_first:
            L.append("$H")
        L += _user_lines(s.preamble)

        group: str | None = None
        for tp in toolpaths:
            if tp.group != group:
                if group is not None:
                    self.switch_off()
                    if s.pause_between_groups:
                        L.append(f"; pause: get ready for '{tp.group}', then press resume (cycle start)")
                        L.append("M0")
                group = tp.group
                L.append(f"; group: {group}")
            self.stroke(tp.points)

        self.switch_off()
        if s.return_to_origin and self.pos != (0.0, 0.0):
            self.travel((0.0, 0.0))
        L += _user_lines(s.postamble)
        L.append("M2 ; program end")
        return L, self.draw_len, self.travel_len, self.seconds

    def stroke(self, points: list[Point]) -> None:
        s = self.s
        joined = self.tool_on and math.dist(self.pos, points[0]) <= s.join_tolerance
        if not joined:
            self.switch_off()
            self.travel(points[0])
            self.lines.append(s.tool_on)
            self.tool_on = True
            self.dwell(s.tool_on_dwell)
        for p in points[1:]:
            seg = math.dist(self.pos, p)
            if seg < 1e-9:
                continue
            f = ""
            if self.feed != s.feed_rate:
                f = f" F{self.num(s.feed_rate)}"
                self.feed = s.feed_rate
            self.lines.append(f"G1 {self.xy(p)}{f}")
            self.draw_len += seg
            self.seconds += seg / s.feed_rate * 60
            self.pos = p

    def travel(self, p: Point) -> None:
        dist = math.dist(self.pos, p)
        if dist < 1e-9:
            return
        rate = self.s.travel_rate
        if rate is None:
            self.lines.append(f"G0 {self.xy(p)}")
            self.seconds += dist / RAPID_ESTIMATE_MM_MIN * 60
        else:
            self.lines.append(f"G1 {self.xy(p)} F{self.num(rate)}")
            self.feed = rate
            self.seconds += dist / rate * 60
        self.travel_len += dist
        self.pos = p

    def switch_off(self) -> None:
        if self.tool_on:
            self.lines.append(self.s.tool_off)
            self.tool_on = False
            self.dwell(self.s.tool_off_dwell)

    def dwell(self, seconds: float) -> None:
        if seconds > 0:
            self.lines.append(f"G4 P{self.num(seconds)}")
            self.seconds += seconds


def _user_lines(block: str) -> list[str]:
    return [ln.strip() for ln in block.splitlines() if ln.strip()]
