from pathlib import Path

import pytest

from clientSide.gcode import PlotSettings, convert_svg
from clientSide.gcode.convert import user_unit_px

EXAMPLE = (Path(__file__).resolve().parents[1] / "examples" / "calibration.svg").read_text()
UNITLESS = ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50" viewBox="0 0 100 50">'
            '<path d="M10 10 L90 10 L90 40" stroke="black" fill="none"/></svg>')


def test_physical_size_and_groups():
    conversion = convert_svg(EXAMPLE, PlotSettings(), "calibration.svg")
    assert conversion.groups == ["outline", "cross"]
    assert conversion.colors == {"outline": "#000000", "cross": "#ff0000"}
    assert conversion.program.bounds == pytest.approx((2, 2, 18, 18), abs=1e-3)
    assert conversion.program.groups == ["outline", "cross"]
    assert not conversion.warnings


def test_grbl_and_duet_dialects():
    settings = PlotSettings(tool_on_dwell=0.1, home_first=True)
    grbl = convert_svg(EXAMPLE, settings).text()
    duet = convert_svg(EXAMPLE, settings.replace(flavor="duet")).text()
    assert "\nM0\n" in grbl and "G4 P0.1" in grbl and "\n$H\n" in grbl
    assert "\nM226\n" in duet and "G4 S0.1" in duet and "\nG28\n" in duet and "\nM0\n" not in duet
    assert all(len(line) < 80 for line in grbl.splitlines() if not line.startswith(";"))


def test_fit_to_stage():
    conversion = convert_svg(EXAMPLE, PlotSettings(scale_mode="fit", margin=5, bed_width=200, bed_height=100))
    x0, y0, x1, y1 = conversion.program.bounds
    assert y0 == pytest.approx(5, abs=1e-3) and y1 == pytest.approx(95, abs=1e-3)
    assert (x0 + x1) / 2 == pytest.approx(100, abs=1e-3)


def test_svg_unit_mm_reads_user_units_as_millimetres():
    assert user_unit_px(UNITLESS) == 1
    auto = convert_svg(UNITLESS, PlotSettings(align="bbox")).program.bounds
    mm = convert_svg(UNITLESS, PlotSettings(align="bbox", svg_unit="mm")).program.bounds
    assert auto[2] == pytest.approx(80 * 25.4 / 96, abs=1e-3)
    assert mm == pytest.approx((0, 0, 80, 30), abs=1e-3)
    same = convert_svg(EXAMPLE, PlotSettings(svg_unit="mm")).program.bounds
    assert same == pytest.approx((2, 2, 18, 18), abs=1e-3)


def test_flip_and_offset():
    flipped = convert_svg(UNITLESS, PlotSettings(svg_unit="mm", align="bbox", offset_x=5, offset_y=5)).program
    first_draw = next(p for p in flipped.paths if p.kind == "draw")
    assert first_draw.points[0] == pytest.approx((5, 35))


def test_group_filter_and_colour_grouping():
    by_color = convert_svg(EXAMPLE, PlotSettings(group_by="color", include=["#ff0000"]))
    assert by_color.groups == ["#000000", "#ff0000"] and by_color.program.groups == ["#ff0000"]
    missing = convert_svg(EXAMPLE, PlotSettings(include=["nope"]))
    assert any("not in the design" in w for w in missing.warnings)
    assert any("nothing to plot" in w for w in missing.warnings)


def test_outside_stage_and_text_warnings():
    svg = EXAMPLE.replace("</svg>", "<text x='1' y='1'>hi</text></svg>")
    conversion = convert_svg(svg, PlotSettings(scale=10))
    assert any("outside" in w for w in conversion.warnings)
    assert any("text elements" in w for w in conversion.warnings)


def test_invalid_input():
    with pytest.raises(ValueError):
        convert_svg("<html/>", PlotSettings())
    with pytest.raises(ValueError):
        convert_svg(EXAMPLE, PlotSettings(flavor="marlin"))


def _rect_svg(width_mm, height_mm):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_mm}mm" height="{height_mm}mm" '
            f'viewBox="0 0 {width_mm} {height_mm}"><rect x="0" y="0" width="{width_mm}" height="{height_mm}" '
            'fill="none" stroke="#000"/></svg>')


@pytest.mark.parametrize("design, stage, expected", [
    ((40, 10), (100, 100), (2, 38, 98, 62)),     # wide design: fills the width, centred vertically
    ((10, 40), (100, 100), (38, 2, 62, 98)),     # tall design: fills the height, centred horizontally
    ((30, 30), (200, 100), (52, 2, 148, 98)),    # square design on a wide stage: height limits
    ((50, 10), (100, 200), (2, 90.4, 98, 109.6)),  # wide design on a tall stage: width limits
])
def test_fit_fills_the_limiting_side_without_distortion(design, stage, expected):
    settings = PlotSettings(scale_mode="fit", margin=2, bed_width=stage[0], bed_height=stage[1],
                            offset_x=25, offset_y=-7)  # the offset is ignored in fit mode
    conversion = convert_svg(_rect_svg(*design), settings)
    x0, y0, x1, y1 = conversion.program.bounds
    assert (x0, y0, x1, y1) == pytest.approx(expected, abs=1e-3)
    assert (x1 - x0) / (y1 - y0) == pytest.approx(design[0] / design[1], rel=1e-6)
    assert conversion.placement.a == pytest.approx(-conversion.placement.d)
