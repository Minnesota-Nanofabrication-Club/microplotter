"""Reading a G-code program back into toolpaths, for the preview and the editor.

:func:`parse_program` interprets the subset of G-code the microplotter uses
(``G0``–``G3``, ``G4``, ``G17``, ``G20``/``G21``, ``G90``/``G91``, ``G92``,
``M0``–``M9``) and returns the moves in machine coordinates. A move is a
*draw* when it is a feed move (``G1``–``G3``) in X or Y with the dispenser
on, and a *travel* otherwise. The dispenser is considered on after ``M3``,
``M4``, ``M7`` or ``M8`` and off after ``M5`` or ``M9``. Programs that never
use these commands, such as pen-plotter programs that lower the pen with Z,
count every feed move in X or Y as a draw.

Every point records the source line that produced it and its *step*: the
number of lines a GRBL stream has sent up to and including that line (blank
and comment-only lines are not sent). Job progress, which counts acknowledged
lines, can therefore be shown on the preview.

``; group: name`` comments, written by :mod:`clientSide.gcode.generate`, set
the group of the moves that follow.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from backend.machine.grbl_protocol import LINE_LIMIT, clean_line

RAPID_ESTIMATE_MM_MIN = 1000.0
ARC_TOLERANCE_MM = 0.005
TOOL_ON_CODES = {3, 4, 7, 8}
TOOL_OFF_CODES = {5, 9}
DEFAULT_GROUP = "program"

_WORD = re.compile(r"([A-Z])([-+]?(?:\d+\.?\d*|\.\d+))")
_GROUP_COMMENT = re.compile(r";\s*group:\s*(.+)$", re.IGNORECASE)
_TOOL_COMMAND = re.compile(r"M0*[345789](?!\d)")


@dataclass
class Path:
    """Consecutive moves of one kind in one group.

    ``points`` holds (x, y) in mm. ``lines`` and ``steps`` run parallel to
    ``points`` and give, for each point, the 1-based source line and the
    stream step of the move that reached it (the first point is where the
    path starts).
    """

    kind: str
    group: str
    points: list[tuple[float, float]] = field(default_factory=list)
    lines: list[int] = field(default_factory=list)
    steps: list[int] = field(default_factory=list)


@dataclass
class Program:
    """A parsed program: its paths, statistics and the problems found.

    ``bounds`` is (min_x, min_y, max_x, max_y) of the draw moves, or of all
    moves when nothing is drawn, or None for a program without motion.
    ``z_range`` is (min_z, max_z) when Z moves. ``warnings`` holds
    (line, message) pairs. ``pauses`` lists the lines with ``M0``/``M1``.
    """

    paths: list[Path]
    groups: list[str]
    bounds: tuple[float, float, float, float] | None
    z_range: tuple[float, float] | None
    draw_length: float
    travel_length: float
    estimated_seconds: float
    line_count: int
    step_count: int
    pauses: list[int]
    warnings: list[tuple[int, str]]

    def summary(self) -> str:
        """One line describing the program: paths, extent, lengths, time and size."""
        draws = sum(1 for p in self.paths if p.kind == "draw")
        if self.bounds is None:
            return f"no motion; {self.step_count} G-code lines"
        x0, y0, x1, y1 = self.bounds
        minutes, seconds = divmod(round(self.estimated_seconds), 60)
        text = (f"{draws} paths in {len(self.groups)} group(s); X {x0:.3f}–{x1:.3f}, Y {y0:.3f}–{y1:.3f} mm; "
                f"draw {self.draw_length:.1f} mm, travel {self.travel_length:.1f} mm; ≈{minutes}m{seconds:02d}s; "
                f"{self.step_count} lines")
        if self.pauses:
            text += f"; {len(self.pauses)} pause(s)"
        return text

    def to_dict(self) -> dict:
        """JSON-ready data with paths as flat coordinate lists."""
        return {
            "summary": self.summary(),
            "groups": self.groups,
            "bounds": self.bounds,
            "z_range": self.z_range,
            "line_count": self.line_count,
            "step_count": self.step_count,
            "pauses": self.pauses,
            "warnings": [{"line": line, "message": message} for line, message in self.warnings],
            "paths": [
                {"kind": p.kind, "group": p.group, "points": [round(v, 4) for xy in p.points for v in xy],
                 "lines": p.lines, "steps": p.steps}
                for p in self.paths
            ],
        }


class _State:
    """Modal state while interpreting a program."""

    def __init__(self) -> None:
        self.pos = [0.0, 0.0, 0.0]
        self.offset = [0.0, 0.0, 0.0]
        self.motion = 0
        self.absolute = True
        self.scale = 1.0
        self.feed: float | None = None
        self.tool_on = False
        self.group = DEFAULT_GROUP


def parse_program(text: str) -> Program:
    """Interpret G-code text; unsupported commands are reported as warnings, not errors."""
    state = _State()
    paths: list[Path] = []
    groups: list[str] = []
    warnings: list[tuple[int, str]] = []
    pauses: list[int] = []
    draw_length = travel_length = seconds = 0.0
    step = 0
    z_values: list[float] = []
    lines = text.splitlines()
    uses_tool = any(_TOOL_COMMAND.search(clean_line(line).upper()) for line in lines)

    for number, raw in enumerate(lines, start=1):
        comment = _GROUP_COMMENT.search(raw)
        if comment:
            state.group = comment.group(1).strip()
        cleaned = clean_line(raw).upper()
        if not cleaned:
            continue
        step += 1
        if len(cleaned) >= LINE_LIMIT:
            warnings.append((number, f"longer than GRBL's {LINE_LIMIT - 1}-character line limit"))
        if cleaned.startswith("$"):
            if cleaned.startswith("$J="):
                warnings.append((number, "jog commands are not shown in the preview"))
            continue

        words: dict[str, list[float]] = {}
        for letter, value in _WORD.findall(cleaned):
            words.setdefault(letter, []).append(float(value))
        if not words:
            warnings.append((number, "not a G-code line"))
            continue

        axes_given = any(axis in words for axis in "XYZ")
        for g in words.get("G", []):
            code = round(g, 1)
            if code in (0, 1, 2, 3):
                state.motion = int(code)
            elif code == 90:
                state.absolute = True
            elif code == 91:
                state.absolute = False
            elif code == 20:
                state.scale = 25.4
            elif code == 21:
                state.scale = 1.0
            elif code == 4:
                seconds += words.get("P", [0.0])[0]
            elif code == 92:
                for i, axis in enumerate("XYZ"):
                    if axis in words:
                        state.offset[i] = state.pos[i] - words[axis][0] * state.scale
                axes_given = False
            elif code == 10:
                axes_given = False  # G10 L20 sets the work offset; its axis words are not a move
            elif code in (17, 40, 49, 53, 54, 80, 94):
                pass
            else:
                warnings.append((number, f"G{g:g} is not shown in the preview"))
        for m in words.get("M", []):
            code = int(m)
            if code in TOOL_ON_CODES:
                state.tool_on = True
            elif code in TOOL_OFF_CODES:
                state.tool_on = False
            elif code in (0, 1):
                pauses.append(number)
            elif code in (2, 30):
                state.tool_on = False
        if "F" in words:
            state.feed = words["F"][-1] * state.scale
        if not axes_given:
            continue

        target = list(state.pos)
        for i, axis in enumerate("XYZ"):
            if axis in words:
                value = words[axis][0] * state.scale
                target[i] = (value + state.offset[i]) if state.absolute else state.pos[i] + value
        if target[2] != state.pos[2] or "Z" in words:
            z_values.extend([state.pos[2], target[2]])

        if state.motion in (2, 3):
            if "R" in words:
                points = _arc_from_radius(state.pos, target, words["R"][0] * state.scale, state.motion == 2)
            else:
                center = (state.pos[0] + words.get("I", [0.0])[0] * state.scale,
                          state.pos[1] + words.get("J", [0.0])[0] * state.scale)
                points = _arc_points(state.pos, target, center, state.motion == 2)
        else:
            points = [(target[0], target[1])]

        moves_xy = target[0] != state.pos[0] or target[1] != state.pos[1]
        dispensing = state.tool_on if uses_tool else True
        kind = "draw" if state.motion != 0 and moves_xy and dispensing else "travel"
        length = 0.0
        previous = (state.pos[0], state.pos[1])
        for point in points:
            length += math.dist(previous, point)
            previous = point
        length = math.hypot(length, target[2] - state.pos[2])
        if kind == "draw":
            draw_length += length
        else:
            travel_length += length
        if state.motion == 0 or state.feed is None:
            rate = RAPID_ESTIMATE_MM_MIN
            if state.motion != 0 and state.feed is None:
                warnings.append((number, "feed move before any F word"))
        else:
            rate = state.feed
        seconds += 60 * length / rate if rate > 0 else 0.0

        if length > 1e-9:
            if not paths or paths[-1].kind != kind or paths[-1].group != state.group:
                paths.append(Path(kind, state.group, [(state.pos[0], state.pos[1])], [number], [step]))
            path = paths[-1]
            for point in points:
                path.points.append(point)
                path.lines.append(number)
                path.steps.append(step)
            if kind == "draw" and state.group not in groups:
                groups.append(state.group)
        state.pos = target

    return Program(
        paths=paths,
        groups=groups,
        bounds=_bounds(paths),
        z_range=(min(z_values), max(z_values)) if z_values else None,
        draw_length=draw_length,
        travel_length=travel_length,
        estimated_seconds=seconds,
        line_count=len(lines),
        step_count=step,
        pauses=pauses,
        warnings=warnings,
    )


def _arc_points(start: list[float], end: list[float], center: tuple[float, float], clockwise: bool) -> list[tuple[float, float]]:
    """Points along a circular arc in the XY plane, ending at ``end``."""
    radius = math.dist((start[0], start[1]), center)
    if radius < 1e-9:
        return [(end[0], end[1])]
    a0 = math.atan2(start[1] - center[1], start[0] - center[0])
    a1 = math.atan2(end[1] - center[1], end[0] - center[0])
    sweep = a1 - a0
    if clockwise and sweep >= -1e-12:
        sweep -= 2 * math.pi
    elif not clockwise and sweep <= 1e-12:
        sweep += 2 * math.pi
    step = 2 * math.acos(max(-1.0, 1 - ARC_TOLERANCE_MM / radius)) if radius > ARC_TOLERANCE_MM else math.pi / 4
    count = max(2, math.ceil(abs(sweep) / max(step, 1e-3)))
    points = [(center[0] + radius * math.cos(a0 + sweep * i / count),
               center[1] + radius * math.sin(a0 + sweep * i / count)) for i in range(1, count)]
    return points + [(end[0], end[1])]


def _arc_from_radius(start: list[float], end: list[float], radius: float, clockwise: bool) -> list[tuple[float, float]]:
    """Points along an arc given by its radius (``R`` word); a negative radius selects the longer arc."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    chord = math.hypot(dx, dy)
    if chord < 1e-9 or abs(radius) < chord / 2:
        return [(end[0], end[1])]
    height = math.sqrt(radius * radius - chord * chord / 4)
    if clockwise == (radius > 0):
        height = -height
    mid = (start[0] + dx / 2, start[1] + dy / 2)
    center = (mid[0] - height * dy / chord, mid[1] + height * dx / chord)
    return _arc_points(start, end, center, clockwise)


def _bounds(paths: list[Path]) -> tuple[float, float, float, float] | None:
    """Extent of the draw moves, or of all moves if nothing is drawn."""
    chosen = [p for p in paths if p.kind == "draw"] or paths
    xs = [x for p in chosen for x, _ in p.points]
    ys = [y for p in chosen for _, y in p.points]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)
