import math

import pytest

from clientSide.gcode import PlotSettings, convert_svg
from clientSide.gcode.program import parse_program
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "calibration.svg"


def test_draw_and_travel_moves_with_lines_and_steps():
    program = parse_program("; header\nG21 G90\nG0 X1 Y1\nM3 S1000\nG1 X5 Y1 F600\nG1 X5 Y4\nM5\nG0 X0 Y0\n")
    kinds = [p.kind for p in program.paths]
    assert kinds == ["travel", "draw", "travel"]
    draw = program.paths[1]
    assert draw.points == [(1, 1), (5, 1), (5, 4)]
    assert draw.lines == [5, 5, 6] and draw.steps == [4, 4, 5]
    assert program.step_count == 7 and program.line_count == 8
    assert math.isclose(program.draw_length, 7.0)
    assert program.bounds == (1, 1, 5, 4)
    assert program.estimated_seconds == pytest.approx(0.7 + 60 * (math.dist((0, 0), (1, 1)) + math.dist((5, 4), (0, 0))) / 1000)


def test_relative_inches_and_g92():
    program = parse_program("G20 G91\nM8\nG1 X1 F10\nG90 G21\nG92 X0\nG1 X2\n")
    points = [pt for p in program.paths for pt in p.points]
    assert points[0] == (0, 0) and points[1] == pytest.approx((25.4, 0))
    assert points[-1] == pytest.approx((27.4, 0))


def test_arcs_are_flattened():
    program = parse_program("M3\nG0 X10 Y0\nG3 X-10 Y0 I-10 J0 F100\n")
    arc = [p for p in program.paths if p.kind == "draw"][0]
    assert len(arc.points) > 10
    assert all(math.isclose(math.hypot(x, y), 10, abs_tol=1e-6) for x, y in arc.points)
    assert max(y for _, y in arc.points) == pytest.approx(10, abs=0.01)


def test_warnings_pauses_and_groups():
    program = parse_program("; group: a\nM3\nG1 X1 Y1\nM0\n; group: b\nG1 X2 Y2 F100\nG38.2 Z-1\n" + "G1 X1" + " " * 0 + "Y" + "1" * 90 + "\n")
    lines = [line for line, _ in program.warnings]
    assert 3 in lines  # feed move before any F word
    assert 7 in lines  # G38.2 not previewed
    assert 8 in lines  # longer than GRBL's limit
    assert program.pauses == [4]
    assert program.groups == ["a", "b"]


def test_generated_program_round_trips():
    conversion = convert_svg(EXAMPLE.read_text(), PlotSettings())
    program = parse_program(conversion.text())
    assert program.groups == conversion.groups
    assert program.draw_length == pytest.approx(conversion.program.draw_length)
    assert program.pauses


def test_pen_plotter_program_without_tool_commands():
    program = parse_program("G21\nG0 Z5\nG0 X10 Y10\nG1 Z0 F300\nG1 X40 Y10 F1000\nG1 X40 Y40\nG0 Z5\nG0 X0 Y0\n")
    assert [p.kind for p in program.paths] == ["travel", "draw", "travel"]
    assert program.draw_length == pytest.approx(60)


def test_empty_program():
    program = parse_program("")
    assert program.bounds is None and program.paths == [] and "no motion" in program.summary()
