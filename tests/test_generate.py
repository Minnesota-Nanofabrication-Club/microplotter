import math

import pytest

from clientSide.gcode import PlotSettings, build_job, parse_svg
from clientSide.gcode.generate import order_paths

NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
DESIGN = f"""<svg {NS} width="20mm" height="20mm" viewBox="0 0 20 20">
  <g inkscape:groupmode="layer" inkscape:label="one">
    <path d="M 2 2 L 8 2" stroke="black" fill="none"/>
  </g>
  <g inkscape:groupmode="layer" inkscape:label="two">
    <path d="M 10 18 L 18 18" stroke="red" fill="none"/>
  </g>
</svg>"""


def job(**kw):
    return build_job(parse_svg(DESIGN), PlotSettings(**kw))


def moves(lines):
    out = []
    for ln in lines:
        code = ln.split(";")[0].strip()
        if code.startswith(("G0", "G1")):
            words = dict((w[0], float(w[1:])) for w in code.split()[1:])
            out.append((code[:2], words.get("X"), words.get("Y")))
    return out


def test_physical_page_flip():
    j = job()
    # SVG y=2 on a 20 mm page → machine y=18; y=18 → 2.
    assert j.bounds == pytest.approx((2, 2, 18, 18))
    assert ("G1", 8.0, 18.0) in moves(j.gcode)
    assert ("G1", 18.0, 2.0) in moves(j.gcode) or ("G1", 10.0, 2.0) in moves(j.gcode)


def test_piezo_wraps_every_stroke_and_pause_between_groups():
    j = job(tool_on="M8", tool_off="M9", tool_on_dwell=0.2)
    code = [ln.split(";")[0].strip() for ln in j.gcode]
    code = [c for c in code if c]
    assert code.count("M8") == 2
    assert code.count("M0") == 1
    i_on = code.index("M8")
    assert code[i_on + 1] == "G4 P0.2"
    # Never move with G0 while the piezo is on.
    on = False
    for c in code:
        if c == "M8":
            on = True
        elif c == "M9":
            on = False
        elif c.startswith("G0"):
            assert not on
    assert code[-1] == "M2"


def test_fit_mode_centres_with_margin():
    j = job(scale_mode="fit", bed_width=100, bed_height=100, margin=10)
    x0, y0, x1, y1 = j.bounds
    assert x0 == pytest.approx(10) and x1 == pytest.approx(90)
    assert (y0 + y1) / 2 == pytest.approx(50)


def test_bbox_align_and_offset():
    j = job(align="bbox", offset_x=5, offset_y=7, scale=2)
    assert j.bounds[:2] == pytest.approx((5, 7))
    assert j.bounds[2] - j.bounds[0] == pytest.approx(32)


def test_include_filter_and_warning():
    j = job(include=["two", "nope"])
    assert j.groups == ["two"]
    assert any("nope" in w for w in j.warnings)


def test_out_of_bed_warning():
    j = job(bed_width=10, bed_height=10)
    assert any("outside" in w for w in j.warnings)


def test_order_paths_reverses_and_rotates():
    a = [(10, 0), (0, 0)]  # nearest end is (0,0) → reversed
    loop = [(5, 5), (6, 5), (6, 6), (5, 6), (5, 5)]
    out = order_paths([loop, a], (0, 0))
    assert out[0] == [(0, 0), (10, 0)]
    assert out[1][0] == out[1][-1] and len(out[1]) == 5


def test_joined_paths_do_not_toggle_piezo():
    svg = f"""<svg {NS} width="10mm" height="10mm" viewBox="0 0 10 10">
      <path d="M0 0 L5 0" stroke="black" fill="none"/><path d="M5 0 L5 5" stroke="black" fill="none"/></svg>"""
    j = build_job(parse_svg(svg), PlotSettings(optimize=False))
    assert sum(1 for ln in j.gcode if ln.startswith("M3")) == 1


def test_lines_fit_grbl_buffer():
    j = job(decimals=6, offset_x=-1234.123456, offset_y=-1234.123456)
    assert all(len(ln.split(";")[0].replace(" ", "")) < 80 for ln in j.gcode)


def test_settings_validation_and_profile_keys():
    with pytest.raises(ValueError):
        PlotSettings(scale_mode="huge").validate()
    with pytest.raises(ValueError, match="unknown"):
        PlotSettings.from_dict({"feedrate": 10})
    assert PlotSettings.from_dict({"feed-rate": 50}).feed_rate == 50


def test_estimate_is_positive():
    j = job(feed_rate=60)
    assert j.estimated_seconds >= j.draw_length  # 60 mm/min = 1 mm/s
    assert math.isfinite(j.estimated_seconds)
