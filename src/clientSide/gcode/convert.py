"""SVG design to G-code, using vpype and vpype-gcode.

The conversion has four steps:

1. **Read** the SVG with vpype (svgelements underneath), which applies
   transforms and units and flattens curves to line segments. Paths are split
   into groups by Inkscape layer, by stroke colour, or not at all. vpype
   works in CSS pixels (96 per inch).
2. **Place** the design on the stage: the pixels are converted to millimetres
   (or, with ``svg_unit = "mm"``, one SVG unit is taken as one millimetre), the
   Y axis is flipped, and the design is either kept at its size and offset or
   scaled to fit the stage. The mapping is a single affine transform,
   :class:`Placement`, which the web interface also uses to draw the original
   SVG on the stage.
3. **Optimise** with vpype's ``linemerge``, ``linesort`` and ``filter``
   commands.
4. **Write** G-code with vpype-gcode's ``gwrite`` and a profile built from
   the settings for the chosen controller (:func:`gwrite_profile`): GRBL or
   Duet 3 (RepRapFirmware).

The written program is read back with :func:`clientSide.gcode.program.parse_program`
for the preview, the statistics and the job.
"""

from __future__ import annotations

import io
import math
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from os import PathLike
from pathlib import Path

import vpype as vp
import vpype_cli

from clientSide.gcode.program import Program, parse_program
from clientSide.gcode.settings import PlotSettings

PX_PER_MM = 96 / 25.4
READ_SEGMENT_MM = 0.05  # curves are read as segments at most this long, then simplified to the tolerance

# gwrite reads profiles from vpype's global configuration, so conversions run one at a time.
_GWRITE_LOCK = threading.Lock()

FLAVOR_COMMANDS = {
    "grbl": {"pause": "M0", "dwell": "G4 P{seconds:g}", "home": "$H", "name": "GRBL 1.1"},
    "duet": {"pause": "M226", "dwell": "G4 S{seconds:g}", "home": "G28", "name": "Duet 3 / RepRapFirmware"},
}


class ConversionError(ValueError):
    """The SVG could not be read or converted."""


@dataclass
class Placement:
    """Maps SVG coordinates in CSS pixels to stage millimetres.

    ``x_mm = a * x_px + e`` and ``y_mm = d * y_px + f``; ``d`` is negative when
    Y is flipped. ``page`` is the SVG page size in pixels, if it has one.
    ``bounds`` is the whole design's bounding box on the stage,
    (min_x, min_y, max_x, max_y) in mm, or None for an empty design; the web
    interface draws its resize handles on it.
    """

    a: float
    d: float
    e: float
    f: float
    page: tuple[float, float] | None
    bounds: tuple[float, float, float, float] | None = None

    def to_dict(self) -> dict:
        """JSON-ready data."""
        return {"a": self.a, "d": self.d, "e": self.e, "f": self.f, "page": self.page, "bounds": self.bounds}

    def with_bounds(self, px_bounds: tuple[float, float, float, float] | None) -> Placement:
        """This placement with ``bounds`` set from a bounding box in pixels."""
        if px_bounds is None:
            return self
        x0, y0, x1, y1 = px_bounds
        xs = sorted((self.a * x0 + self.e, self.a * x1 + self.e))
        ys = sorted((self.d * y0 + self.f, self.d * y1 + self.f))
        self.bounds = (float(xs[0]), float(ys[0]), float(xs[1]), float(ys[1]))
        return self


@dataclass
class Toolpath:
    """A drawn stroke in stage coordinates: its group, the group's SVG colour and the points."""

    group: str
    color: str
    points: list[tuple[float, float]]


@dataclass
class Conversion:
    """The result of converting an SVG: the program, how it was placed, and what was found.

    ``groups`` lists every group of the design in document order; ``colors``
    maps groups to their SVG colours. ``program`` is the written G-code read
    back for the preview and statistics.
    """

    gcode: list[str]
    groups: list[str]
    colors: dict[str, str]
    warnings: list[str]
    placement: Placement
    program: Program = field(repr=False)

    def text(self) -> str:
        """The G-code as one string."""
        return "\n".join(self.gcode) + "\n"

    def write(self, path: str | PathLike[str]) -> None:
        """Write the G-code to a file."""
        Path(path).write_text(self.text(), encoding="ascii")

    def summary(self) -> str:
        """One line describing the program."""
        return self.program.summary()

    @property
    def toolpaths(self) -> list[Toolpath]:
        """The draw moves of the program, for previews."""
        return [Toolpath(p.group, self.colors.get(p.group, "#000000"), p.points)
                for p in self.program.paths if p.kind == "draw"]


def read_groups(svg: str, settings: PlotSettings, quantization_px: float) -> vp.Document:
    """Read an SVG into a vpype document with one layer per group, named by ``vp_name``.

    Raises :class:`ConversionError` for unreadable files.
    """
    try:
        if settings.group_by == "layer":
            document = vp.read_multilayer_svg(io.StringIO(svg), quantization=quantization_px)
            for layer_id, layer in document.layers.items():
                if not layer.property("vp_name"):
                    layer.set_property("vp_name", f"layer {layer_id}")
        elif settings.group_by == "color":
            document = vp.read_svg_by_attributes(io.StringIO(svg), ["stroke"], quantization=quantization_px)
            for layer in document.layers.values():
                color = layer.property("vp_color")
                layer.set_property("vp_name", str(color) if color else "no stroke")
        else:
            lines, width, height = vp.read_svg(io.StringIO(svg), quantization=quantization_px)
            document = vp.Document(page_size=(width, height))
            document.add(lines, 1)
            document.layers[1].set_property("vp_name", "all")
    except Exception as exc:
        raise ConversionError(f"cannot read the SVG: {exc}") from exc
    if settings.svg_unit == "mm":
        factor = PX_PER_MM / user_unit_px(svg)
        document.scale(factor, factor)
        if document.page_size:
            document.page_size = (document.page_size[0] * factor, document.page_size[1] * factor)
    return document


def user_unit_px(svg: str) -> float:
    """CSS pixels per SVG user unit, from the root element's width and viewBox (1 when either is missing)."""
    root = re.search(r"<svg\b[^>]*>", svg, re.IGNORECASE | re.DOTALL)
    if not root:
        return 1.0
    width = re.search(r'\swidth\s*=\s*["\']([^"\']+)["\']', root.group(0))
    view_box = re.search(r'\sviewBox\s*=\s*["\']([^"\']+)["\']', root.group(0))
    if not width or not view_box or width.group(1).strip().endswith("%"):
        return 1.0
    try:
        width_px = vp.convert_length(width.group(1).strip())
        box_width = float(re.split(r"[\s,]+", view_box.group(1).strip())[2])
    except (ValueError, IndexError):
        return 1.0
    return width_px / box_width if box_width > 0 else 1.0


def placement(document: vp.Document, settings: PlotSettings) -> Placement:
    """The transform from the document's pixels to stage millimetres for ``settings``, with the design's bounds."""
    return _placement(document, settings).with_bounds(document.bounds())


def _placement(document: vp.Document, settings: PlotSettings) -> Placement:
    """The transform from the document's pixels to stage millimetres for ``settings``."""
    bounds = document.bounds()
    page = document.page_size
    flip = -1.0 if settings.flip_y else 1.0
    if bounds is None:
        return Placement(1 / PX_PER_MM, flip / PX_PER_MM, settings.offset_x, settings.offset_y, page)
    x0, y0, x1, y1 = bounds

    if settings.scale_mode == "fit":
        # One scale for both axes (no distortion): the largest that fits both the width and the
        # height of the active area, so the limiting side touches the margins and the design is
        # centred along the other. The offset is ignored: fit always fills the stage.
        avail_w = settings.bed_width - 2 * settings.margin
        avail_h = settings.bed_height - 2 * settings.margin
        w, h = x1 - x0, y1 - y0
        scale = min(avail_w / w if w > 0 else math.inf, avail_h / h if h > 0 else math.inf)
        if math.isinf(scale):
            scale = 1 / PX_PER_MM
        left = settings.margin + (avail_w - w * scale) / 2
        bottom = settings.margin + (avail_h - h * scale) / 2
        f = bottom + scale * y1 if settings.flip_y else bottom - scale * y0
        return Placement(scale, flip * scale, left - scale * x0, f, page)

    scale = settings.scale / PX_PER_MM
    if settings.align == "bbox" or not page:
        f = settings.offset_y + scale * y1 if settings.flip_y else settings.offset_y - scale * y0
        return Placement(scale, flip * scale, settings.offset_x - scale * x0, f, page)
    f = settings.offset_y + scale * page[1] if settings.flip_y else settings.offset_y
    return Placement(scale, flip * scale, settings.offset_x, f, page)


def gwrite_profile(settings: PlotSettings, header: str) -> dict:
    """A vpype-gcode ``gwrite`` profile that writes the program for ``settings.flavor``.

    Coordinates are already in millimetres when ``gwrite`` runs, so the profile's
    unit is ``px`` (no scaling). Text supplied by the user is passed through
    document properties rather than the templates, so braces in it are safe.
    """
    commands = FLAVOR_COMMANDS[settings.flavor]
    number = f".{settings.decimals}f"
    on = settings.tool_on.strip() + "\n"
    if settings.tool_on_dwell:
        on += commands["dwell"].format(seconds=settings.tool_on_dwell) + "\n"
    off = settings.tool_off.strip() + "\n"
    if settings.tool_off_dwell:
        off += commands["dwell"].format(seconds=settings.tool_off_dwell) + "\n"
    travel = "G0" if settings.travel_rate is None else "G1"
    travel_feed = "" if settings.travel_rate is None else f" F{settings.travel_rate:g}"

    end = ""
    if settings.return_to_origin:
        end += f"{travel} X0 Y0{travel_feed}\n"
    end += "".join(f"{line.strip()}\n" for line in settings.postamble.splitlines() if line.strip())
    end += "M2 ; program end\n"
    pause = ""
    if settings.pause_between_groups:
        pause = f"; pause: get ready for the next group, then resume\n{commands['pause']}\n"

    return {
        "document_start": "{mp_header}",
        "layer_start": "; group: {vp_name}\n",
        "layer_join": "{mp_pause}",
        "segment_first": f"{travel} X{{x:{number}}} Y{{y:{number}}}{travel_feed}\n{{mp_on}}G1 F{settings.feed_rate:g}\n",
        "segment": f"G1 X{{x:{number}}} Y{{y:{number}}}\n",
        "line_end": "{mp_off}",
        "document_end": "{mp_end}",
        "unit": "px",
        "default_values": {"mp_header": header, "mp_pause": pause, "mp_on": on, "mp_off": off, "mp_end": end},
    }


def convert_svg(svg: str, settings: PlotSettings, name: str = "") -> Conversion:
    """Convert SVG text to a G-code program. Raises ``ValueError`` for invalid settings or files."""
    settings.validate()
    # Read once to find the scale, then again so curve segments are at most READ_SEGMENT_MM on the stage.
    # The quantization is in the reader's unit: CSS pixels, before the svg_unit = "mm" scaling.
    unit_scale = PX_PER_MM / user_unit_px(svg) if settings.svg_unit == "mm" else 1.0
    document = read_groups(svg, settings, READ_SEGMENT_MM * PX_PER_MM)
    place = placement(document, settings)
    stage_mm_per_read_px = place.a * unit_scale
    if abs(stage_mm_per_read_px * PX_PER_MM - 1) > 1e-4:
        document = read_groups(svg, settings, READ_SEGMENT_MM / stage_mm_per_read_px)
        place = placement(document, settings)

    groups = [str(layer.property("vp_name")) for layer in document.layers.values()]
    colors = {}
    for layer in document.layers.values():
        color = layer.property("vp_color")
        colors[str(layer.property("vp_name"))] = str(color) if color else "#000000"
    warnings = _svg_warnings(svg)
    if settings.include:
        missing = [g for g in settings.include if g not in groups]
        if missing:
            warnings.append(f"requested group(s) not in the design: {', '.join(missing)}")
        for layer_id, layer in list(document.layers.items()):
            if str(layer.property("vp_name")) not in settings.include:
                document.pop(layer_id)

    document.scale(place.a, place.d)
    document.translate(place.e, place.f)
    operations = [f"linesimplify --tolerance {settings.tolerance}"]
    if settings.optimize:
        operations += [f"linemerge --tolerance {settings.join_tolerance}", "linesort"]
    if settings.min_path_length > 0:
        operations.append(f"filter --min-length {settings.min_path_length}")

    header = _header(settings, name, place)
    text = _write(document, settings, header, operations) if not document.is_empty() else header + "M2\n"
    program = parse_program(text)
    if program.bounds is None:
        warnings.append("nothing to plot: the design has no visible paths")
    else:
        x0, y0, x1, y1 = program.bounds
        eps = 1e-6
        if x0 < -eps or y0 < -eps or x1 > settings.bed_width + eps or y1 > settings.bed_height + eps:
            warnings.append(f"design spans X {x0:.3f}–{x1:.3f}, Y {y0:.3f}–{y1:.3f} mm, outside the "
                            f"{settings.bed_width:g} × {settings.bed_height:g} mm stage")
    return Conversion(text.splitlines(), groups, colors, warnings, place, program)


def convert_file(path: str | PathLike[str], settings: PlotSettings) -> Conversion:
    """Convert an SVG file."""
    return convert_svg(Path(path).read_text(encoding="utf-8"), settings, Path(path).name)


def _write(document: vp.Document, settings: PlotSettings, header: str, operations: list[str]) -> str:
    """Run the optimisation commands and ``gwrite`` on a placed document; returns the G-code."""
    profile_name = f"microplotter-{uuid.uuid4().hex[:8]}"
    profiles = vp.config_manager.config.setdefault("gwrite", {})
    with _GWRITE_LOCK, tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "program.gcode"
        profiles[profile_name] = gwrite_profile(settings, header)
        try:
            pipeline = " ".join(operations + [f"gwrite --profile {profile_name} '{output}'"])
            vpype_cli.execute(pipeline, document=document)
        except Exception as exc:
            raise ConversionError(f"G-code writer failed: {exc}") from exc
        finally:
            profiles.pop(profile_name, None)
        return output.read_text()


def _header(settings: PlotSettings, name: str, place: Placement) -> str:
    """Comment lines and set-up commands at the start of the program."""
    commands = FLAVOR_COMMANDS[settings.flavor]
    lines = [f"; microplotter G-code for {commands['name']}"]
    if name:
        lines.append(f"; source: {name.replace(chr(10), ' ')}")
    lines += [
        f"; generated: {datetime.now().isoformat(timespec='seconds')}",
        f"; placement: {settings.scale_mode}, {abs(place.a) * PX_PER_MM:.6g} mm per SVG mm, "
        f"stage {settings.bed_width:g}x{settings.bed_height:g} mm",
        f"; piezo: on '{settings.tool_on}', off '{settings.tool_off}'",
        "G21 ; millimetres",
        "G90 ; absolute coordinates",
        "G17",
        "G94",
        settings.tool_off.strip(),
    ]
    if settings.home_first:
        lines.append(commands["home"])
    lines += [line.strip() for line in settings.preamble.splitlines() if line.strip()]
    return "\n".join(lines) + "\n"


def _svg_warnings(svg: str) -> list[str]:
    """Warnings about SVG content that is not converted."""
    warnings = []
    lowered = svg.lower()
    if "<text" in lowered:
        warnings.append("text elements are ignored; convert text to paths first (Inkscape: Path › Object to Path)")
    if "<image" in lowered:
        warnings.append("embedded raster images are ignored")
    return warnings
