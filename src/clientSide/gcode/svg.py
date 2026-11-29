"""SVG → polylines in millimetres.

Parses the subset of SVG a plotter cares about: geometry elements, nested
transforms, viewBox/physical units, ``<use>`` references and Inkscape layers.
Every shape is flattened to polylines in document millimetres, still in SVG
orientation (origin top-left, Y pointing down). Placement on the machine bed
happens later, in :mod:`clientSide.gcode.generate`.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path

SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
XLINK_NS = "http://www.w3.org/1999/xlink"

# CSS absolute units → millimetres. A unitless SVG length is a CSS px (1/96 in).
MM_PER_UNIT = {
    "": 25.4 / 96,
    "px": 25.4 / 96,
    "mm": 1.0,
    "cm": 10.0,
    "q": 0.25,
    "in": 25.4,
    "pt": 25.4 / 72,
    "pc": 25.4 / 6,
}

Point = tuple[float, float]
Matrix = tuple[float, float, float, float, float, float]  # SVG a b c d e f
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_NUM_RE = re.compile(_NUM)
_LENGTH_RE = re.compile(rf"^\s*({_NUM})\s*([a-zA-Z%]*)\s*$")
_TRANSFORM_RE = re.compile(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)")

# Containers whose content is never rendered directly.
_SKIP_TAGS = {
    "defs", "clipPath", "mask", "marker", "pattern", "symbol", "metadata",
    "title", "desc", "style", "script", "linearGradient", "radialGradient", "filter",
}
_GROUP_TAGS = {"g", "a", "switch", "svg"}
_SHAPE_TAGS = {"path", "line", "polyline", "polygon", "rect", "circle", "ellipse"}
_TEXT_TAGS = {"text", "flowRoot"}

_NAMED_COLORS = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "lime": "#00ff00",
    "green": "#008000", "blue": "#0000ff", "yellow": "#ffff00", "cyan": "#00ffff",
    "aqua": "#00ffff", "magenta": "#ff00ff", "fuchsia": "#ff00ff", "gray": "#808080",
    "grey": "#808080", "silver": "#c0c0c0", "maroon": "#800000", "olive": "#808000",
    "navy": "#000080", "purple": "#800080", "teal": "#008080", "orange": "#ffa500",
}


class SvgError(ValueError):
    """The file is not an SVG this module can read."""


@dataclass
class Polyline:
    """One continuous stroke in document millimetres (SVG orientation)."""

    points: list[Point]
    closed: bool
    layer: str
    color: str

    def length(self) -> float:
        """Length of the stroke in millimetres."""
        return sum(math.dist(a, b) for a, b in zip(self.points, self.points[1:]))


@dataclass
class SvgDocument:
    """A parsed SVG: its strokes, its page size in millimetres (None when not given in absolute units), and warnings about content that was skipped."""

    polylines: list[Polyline]
    width_mm: float | None
    height_mm: float | None
    warnings: list[str] = field(default_factory=list)

    def bounds(self) -> tuple[float, float, float, float] | None:
        """(min_x, min_y, max_x, max_y) of all geometry, or None if empty."""
        xs = [x for p in self.polylines for x, _ in p.points]
        ys = [y for p in self.polylines for _, y in p.points]
        if not xs:
            return None
        return min(xs), min(ys), max(xs), max(ys)

    def group_keys(self, by: str) -> list[str]:
        """Distinct layer names or colours, in document order."""
        return list(dict.fromkeys(group_key(p, by) for p in self.polylines))


def group_key(polyline: Polyline, by: str) -> str:
    """The group a stroke belongs to: its layer name (``by='layer'``), its colour (``'color'``), or ``'all'`` (``'none'``)."""
    if by == "layer":
        return polyline.layer
    if by == "color":
        return polyline.color
    if by == "none":
        return "all"
    raise ValueError(f"unknown grouping {by!r} (expected layer, color or none)")


def load_svg(source: str | PathLike[str], tolerance: float = 0.01) -> SvgDocument:
    """Read an SVG file and flatten it to polylines.

    ``tolerance`` is the maximum deviation, in mm, between a curve and the
    straight segments that approximate it.
    """
    return parse_svg(Path(source).read_text(encoding="utf-8"), tolerance)


def parse_svg(text: str, tolerance: float = 0.01) -> SvgDocument:
    """Parse SVG text and flatten it to polylines; see :func:`load_svg`. Raises :class:`SvgError` for malformed documents."""
    if tolerance <= 0:
        raise ValueError("tolerance must be positive")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise SvgError(f"not valid XML: {exc}") from exc
    if _local(root.tag) != "svg":
        raise SvgError(f"root element is <{_local(root.tag)}>, expected <svg>")

    root_matrix, width_mm, height_mm = _root_transform(root)
    walker = _Walker(root, tolerance)
    walker.walk_children(root, root_matrix, _Style(), "default")
    return SvgDocument(walker.out, width_mm, height_mm, walker.warnings)


def _split_tag(tag: str) -> tuple[str, str]:
    """'{ns}name' → ('ns', 'name'); un-namespaced tags get ''."""
    if tag.startswith("{"):
        ns, _, name = tag[1:].partition("}")
        return ns, name
    return "", tag


def _local(tag: str) -> str:
    """Element name without its namespace."""
    return _split_tag(tag)[1]


@dataclass(frozen=True)
class _Style:
    """Inherited presentation state while walking the element tree."""

    stroke: str | None = None
    fill: str = "#000000"  # SVG's initial fill value
    visible: bool = True


class _Walker:
    """Walks the element tree, accumulating the current transform, style and Inkscape layer, and collects polylines and warnings."""

    def __init__(self, root: ET.Element, tolerance: float) -> None:
        self.tolerance = tolerance
        self.out: list[Polyline] = []
        self.warnings: list[str] = []
        self._warned: set[str] = set()
        self._ids = {el.get("id"): el for el in root.iter() if el.get("id")}
        self._use_depth = 0

    def warn_once(self, key: str, message: str) -> None:
        """Add a warning unless one with the same key was already added."""
        if key not in self._warned:
            self._warned.add(key)
            self.warnings.append(message)

    def walk_children(self, el: ET.Element, ctm: Matrix, style: _Style, layer: str) -> None:
        """Walk every child of ``el``."""
        for child in el:
            self.walk(child, ctm, style, layer)

    def walk(self, el: ET.Element, ctm: Matrix, inherited: _Style, layer: str) -> None:
        """Process one element: recurse into groups, expand ``<use>``, emit shapes, warn about text and images."""
        if not isinstance(el.tag, str):  # comments, processing instructions
            return
        ns, tag = _split_tag(el.tag)
        if ns not in ("", SVG_NS) or tag in _SKIP_TAGS:
            return

        props = _presentation(el)
        if props.get("display") == "none":
            return
        style = _Style(
            stroke=props.get("stroke", inherited.stroke),
            fill=props.get("fill", inherited.fill),
            visible=props.get("visibility", "visible" if inherited.visible else "hidden")
            not in ("hidden", "collapse"),
        )
        ctm = _mat_mul(ctm, parse_transform(el.get("transform", "")))

        if tag in _GROUP_TAGS:
            if tag == "svg":  # nested viewport: honour x/y, ignore its viewBox
                ctm = _mat_mul(ctm, _translate(_attr_num(el, "x"), _attr_num(el, "y")))
            if el.get(f"{{{INKSCAPE_NS}}}groupmode") == "layer":
                name = el.get(f"{{{INKSCAPE_NS}}}label") or el.get("id") or "layer"
                layer = name if layer == "default" else f"{layer}/{name}"
            self.walk_children(el, ctm, style, layer)
        elif tag == "use":
            self._walk_use(el, ctm, style, layer)
        elif tag in _SHAPE_TAGS:
            self._emit_shape(el, tag, ctm, style, layer)
        elif tag in _TEXT_TAGS:
            self.warn_once("text", "text elements are ignored; convert text to paths "
                           "first (Inkscape: Path → Object to Path)")
        elif tag == "image":
            self.warn_once("image", "embedded raster images are ignored")

    def _walk_use(self, el: ET.Element, ctm: Matrix, style: _Style, layer: str) -> None:
        """Render the element a ``<use>`` refers to, offset by its x/y."""
        href = el.get("href") or el.get(f"{{{XLINK_NS}}}href") or ""
        target = self._ids.get(href.removeprefix("#"))
        if target is None:
            self.warn_once(f"use:{href}", f"<use> references missing element {href!r}")
            return
        if self._use_depth > 32:
            self.warn_once("use-depth", "<use> nesting too deep (circular reference?)")
            return
        ctm = _mat_mul(ctm, _translate(_attr_num(el, "x"), _attr_num(el, "y")))
        self._use_depth += 1
        try:
            if _local(target.tag) == "symbol":
                self.walk_children(target, ctm, style, layer)
            else:
                self.walk(target, ctm, style, layer)
        finally:
            self._use_depth -= 1

    def _emit_shape(self, el: ET.Element, tag: str, ctm: Matrix, style: _Style, layer: str) -> None:
        """Flatten a visible shape element and add its polylines in the stroke colour (or the fill colour for unstroked shapes)."""
        if not style.visible:
            return
        stroke = _normalize_color(style.stroke) if style.stroke else "none"
        fill = _normalize_color(style.fill) if style.fill else "none"
        if stroke == "none" and fill == "none":
            return
        color = stroke if stroke != "none" else fill

        try:
            commands = _shape_commands(el, tag)
        except ValueError as exc:
            ident = el.get("id") or tag
            self.warnings.append(f"skipped <{tag}> {ident!r}: {exc}")
            return
        for points, closed in flatten(commands, ctm, self.tolerance):
            self.out.append(Polyline(points, closed, layer, color))


def _root_transform(root: ET.Element) -> tuple[Matrix, float | None, float | None]:
    """Matrix mapping root user units to millimetres, plus page size in mm."""
    width = _length_mm(root.get("width"))
    height = _length_mm(root.get("height"))
    vb = root.get("viewBox")
    if not vb:
        px = MM_PER_UNIT["px"]
        return (px, 0.0, 0.0, px, 0.0, 0.0), width, height

    try:
        vx, vy, vw, vh = (float(v) for v in _NUM_RE.findall(vb))
    except ValueError as exc:
        raise SvgError(f"malformed viewBox {vb!r}") from exc
    if vw <= 0 or vh <= 0:
        raise SvgError(f"viewBox {vb!r} has no area")
    px = MM_PER_UNIT["px"]
    width = width if width is not None else vw * px
    height = height if height is not None else vh * px

    sx, sy = width / vw, height / vh
    tx = ty = 0.0
    if root.get("preserveAspectRatio", "").split()[:1] != ["none"]:
        # Default xMidYMid meet: uniform scale, content centred in the viewport.
        s = min(sx, sy)
        tx, ty = (width - vw * s) / 2, (height - vh * s) / 2
        sx = sy = s
    return (sx, 0.0, 0.0, sy, tx - vx * sx, ty - vy * sy), width, height


def _length_mm(value: str | None) -> float | None:
    """An absolute SVG length in millimetres, or None for relative units and missing values."""
    if not value:
        return None
    m = _LENGTH_RE.match(value)
    if not m or m.group(2).lower() not in MM_PER_UNIT:
        return None  # percentages and em-relative sizes have no physical size
    return float(m.group(1)) * MM_PER_UNIT[m.group(2).lower()]


def _mat_mul(m: Matrix, n: Matrix) -> Matrix:
    """m ∘ n: apply n first, then m."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (
        a * A + c * B, b * A + d * B,
        a * C + c * D, b * C + d * D,
        a * E + c * F + e, b * E + d * F + f,
    )


def _apply(m: Matrix, p: Point) -> Point:
    """Apply an SVG matrix to a point."""
    a, b, c, d, e, f = m
    x, y = p
    return a * x + c * y + e, b * x + d * y + f


def _translate(x: float, y: float) -> Matrix:
    """Translation matrix."""
    return (1.0, 0.0, 0.0, 1.0, x, y)


def parse_transform(text: str) -> Matrix:
    """Parse an SVG ``transform`` attribute into a single matrix."""
    m = IDENTITY
    for name, args in _TRANSFORM_RE.findall(text):
        v = [float(x) for x in _NUM_RE.findall(args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate" and v:
            t = _translate(v[0], v[1] if len(v) > 1 else 0.0)
        elif name == "scale" and v:
            t = (v[0], 0.0, 0.0, v[1] if len(v) > 1 else v[0], 0.0, 0.0)
        elif name == "rotate" and v:
            r = math.radians(v[0])
            t = (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0.0, 0.0)
            if len(v) == 3:
                t = _mat_mul(_mat_mul(_translate(v[1], v[2]), t), _translate(-v[1], -v[2]))
        elif name == "skewX" and v:
            t = (1.0, 0.0, math.tan(math.radians(v[0])), 1.0, 0.0, 0.0)
        elif name == "skewY" and v:
            t = (1.0, math.tan(math.radians(v[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            raise SvgError(f"malformed transform {name}({args})")
        m = _mat_mul(m, t)  # type: ignore[arg-type]
    return m


_PRESENTATION = ("stroke", "fill", "display", "visibility")


def _presentation(el: ET.Element) -> dict[str, str]:
    """Presentation attributes, overridden by the inline ``style`` attribute."""
    props = {k: el.get(k, "").strip() for k in _PRESENTATION if el.get(k)}
    for decl in el.get("style", "").split(";"):
        key, sep, value = decl.partition(":")
        key = key.strip()
        if sep and key in _PRESENTATION:
            props[key] = value.replace("!important", "").strip()
    return props


def _normalize_color(value: str) -> str:
    """Normalise an SVG colour to ``#rrggbb`` where possible; gradients and patterns become ``'url'``."""
    v = value.strip().lower()
    if re.fullmatch(r"#[0-9a-f]{3}", v):
        return "#" + "".join(ch * 2 for ch in v[1:])
    if re.fullmatch(r"#[0-9a-f]{6}", v):
        return v
    if m := re.fullmatch(r"rgba?\(([^)]*)\)", v):
        parts = [p.strip() for p in m.group(1).split(",")][:3]
        if len(parts) == 3:
            try:
                rgb = [
                    round(float(p[:-1]) * 2.55) if p.endswith("%") else round(float(p))
                    for p in parts
                ]
                return "#" + "".join(f"{max(0, min(255, c)):02x}" for c in rgb)
            except ValueError:
                pass
    if v.startswith("url("):
        return "url"  # gradients/patterns: one bucket is the best we can do
    return _NAMED_COLORS.get(v, v)


# Path commands in absolute user units:
#   ("M", p) ("L", p) ("C", c1, c2, p) ("Q", c, p)
#   ("A", rx, ry, x_axis_rotation_deg, large_arc, sweep, p) ("Z",)
Command = tuple


def _attr_num(el: ET.Element, name: str, default: float = 0.0) -> float:
    """A numeric attribute in user units; absolute units such as ``mm`` are converted."""
    value = el.get(name)
    if value is None or not value.strip():
        return default
    m = _LENGTH_RE.match(value)
    if not m:
        raise ValueError(f"cannot read {name}={value!r}")
    unit = m.group(2).lower()
    if unit and unit != "px":
        # Lengths inside the drawing are in user units; convert absolute units.
        if unit not in MM_PER_UNIT:
            raise ValueError(f"unsupported unit in {name}={value!r}")
        return float(m.group(1)) * MM_PER_UNIT[unit] / MM_PER_UNIT["px"]
    return float(m.group(1))


def _points_attr(el: ET.Element) -> list[Point]:
    """The coordinate pairs of a ``points`` attribute."""
    nums = [float(n) for n in _NUM_RE.findall(el.get("points", ""))]
    return list(zip(nums[0::2], nums[1::2]))


def _shape_commands(el: ET.Element, tag: str) -> list[Command]:
    """Path commands equivalent to a basic shape element."""
    if tag == "path":
        return parse_path(el.get("d", ""))
    if tag == "line":
        return [
            ("M", (_attr_num(el, "x1"), _attr_num(el, "y1"))),
            ("L", (_attr_num(el, "x2"), _attr_num(el, "y2"))),
        ]
    if tag in ("polyline", "polygon"):
        pts = _points_attr(el)
        if len(pts) < 2:
            return []
        cmds: list[Command] = [("M", pts[0])] + [("L", p) for p in pts[1:]]
        return cmds + [("Z",)] if tag == "polygon" else cmds
    if tag == "rect":
        return _rect_commands(el)
    if tag in ("circle", "ellipse"):
        cx, cy = _attr_num(el, "cx"), _attr_num(el, "cy")
        if tag == "circle":
            rx = ry = _attr_num(el, "r")
        else:
            rx, ry = _attr_num(el, "rx"), _attr_num(el, "ry")
        if rx <= 0 or ry <= 0:
            return []
        return [
            ("M", (cx + rx, cy)),
            ("A", rx, ry, 0.0, False, True, (cx - rx, cy)),
            ("A", rx, ry, 0.0, False, True, (cx + rx, cy)),
            ("Z",),
        ]
    raise ValueError(f"unsupported element <{tag}>")


def _rect_commands(el: ET.Element) -> list[Command]:
    """Path commands for a ``<rect>``, with rounded corners when ``rx``/``ry`` are set."""
    x, y = _attr_num(el, "x"), _attr_num(el, "y")
    w, h = _attr_num(el, "width"), _attr_num(el, "height")
    if w <= 0 or h <= 0:
        return []
    rx_attr, ry_attr = el.get("rx"), el.get("ry")
    rx = _attr_num(el, "rx") if rx_attr not in (None, "auto") else None
    ry = _attr_num(el, "ry") if ry_attr not in (None, "auto") else None
    rx = ry if rx is None else rx
    ry = rx if ry is None else ry
    rx, ry = min(rx or 0.0, w / 2), min(ry or 0.0, h / 2)
    if rx <= 0 or ry <= 0:
        return [("M", (x, y)), ("L", (x + w, y)), ("L", (x + w, y + h)), ("L", (x, y + h)), ("Z",)]

    def arc(p: Point) -> Command:
        """Quarter-ellipse corner ending at ``p``."""
        return ("A", rx, ry, 0.0, False, True, p)

    return [
        ("M", (x + rx, y)),
        ("L", (x + w - rx, y)), arc((x + w, y + ry)),
        ("L", (x + w, y + h - ry)), arc((x + w - rx, y + h)),
        ("L", (x + rx, y + h)), arc((x, y + h - ry)),
        ("L", (x, y + ry)), arc((x + rx, y)),
        ("Z",),
    ]


class _Lexer:
    """Tokeniser for SVG path data."""

    _COMMANDS = "MmZzLlHhVvCcSsQqTtAa"

    def __init__(self, text: str) -> None:
        self.s = text
        self.i = 0

    def _skip(self) -> None:
        """Skip whitespace and commas."""
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n,":
            self.i += 1

    def at_end(self) -> bool:
        """True when only separators remain."""
        self._skip()
        return self.i >= len(self.s)

    def command(self) -> str | None:
        """Consume and return a command letter, or None if the next token is not one."""
        self._skip()
        if self.i < len(self.s) and self.s[self.i] in self._COMMANDS:
            self.i += 1
            return self.s[self.i - 1]
        return None

    def at_number(self) -> bool:
        """True if the next token starts a number."""
        self._skip()
        return self.i < len(self.s) and self.s[self.i] in "+-.0123456789"

    def number(self) -> float:
        """Consume and return a number."""
        self._skip()
        m = _NUM_RE.match(self.s, self.i)
        if not m:
            raise ValueError(f"expected a number at offset {self.i} of path data")
        self.i = m.end()
        return float(m.group())

    def flag(self) -> bool:
        """Consume an arc flag; flags may be written without separators (``a1 1 0 0110 10``)."""
        self._skip()
        if self.i < len(self.s) and self.s[self.i] in "01":
            self.i += 1
            return self.s[self.i - 1] == "1"
        raise ValueError(f"expected an arc flag at offset {self.i} of path data")

    def pair(self) -> Point:
        """Consume an x, y coordinate pair."""
        return self.number(), self.number()


def parse_path(d: str) -> list[Command]:
    """Parse SVG path data into absolute commands (see ``Command``)."""
    lex = _Lexer(d)
    out: list[Command] = []
    cur: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)
    last_cubic: Point | None = None  # second control point of previous C/S
    last_quad: Point | None = None  # control point of previous Q/T
    cmd: str | None = None

    while not lex.at_end():
        explicit = lex.command()
        if explicit is not None:
            cmd = explicit
        elif cmd is None or cmd in "Zz" or not lex.at_number():
            raise ValueError(f"unexpected {lex.s[lex.i]!r} at offset {lex.i} of path data")

        rel = cmd.islower()
        ox, oy = cur if rel else (0.0, 0.0)
        upper = cmd.upper()
        cubic_ctrl: Point | None = None
        quad_ctrl: Point | None = None

        if upper == "M":
            x, y = lex.pair()
            cur = start = (ox + x, oy + y)
            out.append(("M", cur))
            cmd = "l" if rel else "L"  # further coordinate pairs are implicit lineto
        elif upper == "L":
            x, y = lex.pair()
            cur = (ox + x, oy + y)
            out.append(("L", cur))
        elif upper == "H":
            cur = ((ox if rel else 0.0) + lex.number(), cur[1])
            out.append(("L", cur))
        elif upper == "V":
            cur = (cur[0], (oy if rel else 0.0) + lex.number())
            out.append(("L", cur))
        elif upper in ("C", "S"):
            if upper == "C":
                x1, y1 = lex.pair()
                c1 = (ox + x1, oy + y1)
            else:
                c1 = _reflect(last_cubic, cur)
            x2, y2 = lex.pair()
            x, y = lex.pair()
            c2, end = (ox + x2, oy + y2), (ox + x, oy + y)
            out.append(("C", c1, c2, end))
            cur, cubic_ctrl = end, c2
        elif upper in ("Q", "T"):
            if upper == "Q":
                x1, y1 = lex.pair()
                c = (ox + x1, oy + y1)
            else:
                c = _reflect(last_quad, cur)
            x, y = lex.pair()
            end = (ox + x, oy + y)
            out.append(("Q", c, end))
            cur, quad_ctrl = end, c
        elif upper == "A":
            rx, ry, rot = lex.number(), lex.number(), lex.number()
            large, sweep = lex.flag(), lex.flag()
            x, y = lex.pair()
            cur = (ox + x, oy + y)
            out.append(("A", rx, ry, rot, large, sweep, cur))
        elif upper == "Z":
            out.append(("Z",))
            cur = start

        last_cubic, last_quad = cubic_ctrl, quad_ctrl
    return out


def _reflect(ctrl: Point | None, about: Point) -> Point:
    """Reflection of a control point about ``about``, for smooth curve commands (S, T)."""
    if ctrl is None:
        return about
    return 2 * about[0] - ctrl[0], 2 * about[1] - ctrl[1]


def flatten(commands: list[Command], ctm: Matrix, tolerance: float) -> list[tuple[list[Point], bool]]:
    """Turn path commands into transformed polylines: [(points, closed), ...]."""
    result: list[tuple[list[Point], bool]] = []
    pts: list[Point] = []
    cur: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)

    def finish(closed: bool) -> None:
        """Close off the current polyline and keep it if it has at least two distinct points."""
        cleaned = _dedupe(pts)
        if len(cleaned) >= 2:
            result.append((cleaned, closed))

    for op in commands:
        kind = op[0]
        if kind == "M":
            finish(False)
            cur = start = op[1]
            pts = [_apply(ctm, cur)]
            continue
        if not pts:  # drawing command without a preceding moveto
            pts = [_apply(ctm, cur)]
        if kind == "L":
            cur = op[1]
            pts.append(_apply(ctm, cur))
        elif kind == "C":
            p0 = pts[-1]
            c1, c2, p3 = (_apply(ctm, p) for p in op[1:4])
            _flatten_cubic(p0, c1, c2, p3, tolerance, pts, 0)
            cur = op[3]
        elif kind == "Q":
            p0 = pts[-1]
            c, p2 = _apply(ctm, op[1]), _apply(ctm, op[2])
            c1 = (p0[0] + 2 / 3 * (c[0] - p0[0]), p0[1] + 2 / 3 * (c[1] - p0[1]))
            c2 = (p2[0] + 2 / 3 * (c[0] - p2[0]), p2[1] + 2 / 3 * (c[1] - p2[1]))
            _flatten_cubic(p0, c1, c2, p2, tolerance, pts, 0)
            cur = op[2]
        elif kind == "A":
            _, rx, ry, rot, large, sweep, end = op
            pts.extend(_apply(ctm, p) for p in _arc_points(cur, rx, ry, rot, large, sweep, end, ctm, tolerance))
            cur = end
        elif kind == "Z":
            first = pts[0]
            if math.dist(pts[-1], first) > 1e-9:
                pts.append(first)
            finish(True)
            cur = start
            pts = []
    finish(False)
    return result


def _dedupe(pts: list[Point]) -> list[Point]:
    """Drop consecutive duplicate points."""
    out: list[Point] = []
    for p in pts:
        if not out or math.dist(out[-1], p) > 1e-9:
            out.append(p)
    return out


def _flatten_cubic(p0: Point, p1: Point, p2: Point, p3: Point, tol: float, out: list[Point], depth: int) -> None:
    """Append points approximating a cubic Bézier within ``tol`` by recursive subdivision."""
    if depth >= 18 or (_line_dist(p1, p0, p3) <= tol and _line_dist(p2, p0, p3) <= tol):
        out.append(p3)
        return
    # de Casteljau split at t = 0.5
    p01 = _mid(p0, p1)
    p12 = _mid(p1, p2)
    p23 = _mid(p2, p3)
    p012 = _mid(p01, p12)
    p123 = _mid(p12, p23)
    m = _mid(p012, p123)
    _flatten_cubic(p0, p01, p012, m, tol, out, depth + 1)
    _flatten_cubic(m, p123, p23, p3, tol, out, depth + 1)


def _mid(a: Point, b: Point) -> Point:
    """Midpoint of two points."""
    return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2


def _line_dist(p: Point, a: Point, b: Point) -> float:
    """Distance from p to the segment ab."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    seg2 = dx * dx + dy * dy
    if seg2 == 0:
        return math.dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / seg2))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def _arc_points(
    p0: Point, rx: float, ry: float, rot_deg: float, large: bool, sweep: bool,
    p1: Point, ctm: Matrix, tol: float,
) -> list[Point]:
    """Sample an SVG elliptical arc (endpoint form) in untransformed user units."""
    if math.dist(p0, p1) < 1e-12:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-12 or ry < 1e-12:
        return [p1]

    # SVG spec F.6.5: endpoint → centre parameterisation.
    phi = math.radians(rot_deg)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1p = cos_p * dx + sin_p * dy
    y1p = -sin_p * dx + cos_p * dy
    lam = (x1p / rx) ** 2 + (y1p / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp, cyp = coef * rx * y1p / ry, -coef * ry * x1p / rx
    cx = cos_p * cxp - sin_p * cyp + (p0[0] + p1[0]) / 2
    cy = sin_p * cxp + cos_p * cyp + (p0[1] + p1[1]) / 2

    def angle(ux: float, uy: float, vx: float, vy: float) -> float:
        """Signed angle from vector u to vector v."""
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)

    theta1 = angle(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = angle((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi

    # Segment count from the radius as it will appear after transformation.
    a, b, c, d, _, _ = ctm
    r_out = max(rx, ry) * max(math.hypot(a, b), math.hypot(c, d))
    if r_out <= tol:
        return [p1]
    step = 2 * math.acos(max(-1.0, 1 - tol / r_out))
    n = max(2, math.ceil(abs(dtheta) / step))

    pts = []
    for i in range(1, n):
        t = theta1 + dtheta * i / n
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        pts.append((cx + ex * cos_p - ey * sin_p, cy + ex * sin_p + ey * cos_p))
    pts.append(p1)
    return pts
