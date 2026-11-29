import math

import pytest

from clientSide.gcode.svg import SvgError, parse_path, parse_svg

NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'


def svg(body: str, attrs: str = 'width="100mm" height="50mm" viewBox="0 0 100 50"') -> str:
    return f"<svg {NS} {attrs}>{body}</svg>"


def test_units_viewbox_maps_to_mm():
    doc = parse_svg(svg('<line x1="0" y1="0" x2="100" y2="50" stroke="black"/>'))
    assert (doc.width_mm, doc.height_mm) == (100, 50)
    assert doc.polylines[0].points == [(0, 0), (100, 50)]


def test_unitless_size_is_css_pixels():
    doc = parse_svg(svg('<line x1="0" y1="0" x2="96" y2="0" stroke="black"/>', 'width="96" height="96"'))
    assert doc.polylines[0].points[-1][0] == pytest.approx(25.4)


def test_inch_document_with_viewbox_scale():
    doc = parse_svg(svg('<line x1="0" y1="0" x2="10" y2="0" stroke="black"/>', 'width="1in" height="1in" viewBox="0 0 10 10"'))
    assert doc.polylines[0].points[-1][0] == pytest.approx(25.4)


def test_nested_transforms():
    body = '<g transform="translate(10,5)"><g transform="scale(2)"><line x1="1" y1="1" x2="2" y2="1" stroke="red"/></g></g>'
    pts = parse_svg(svg(body)).polylines[0].points
    assert pts == [(12, 7), (14, 7)]


def test_rotate_about_point():
    body = '<line x1="10" y1="0" x2="20" y2="0" stroke="black" transform="rotate(90 10 0)"/>'
    (a, b) = parse_svg(svg(body)).polylines[0].points
    assert a == pytest.approx((10, 0)) and b == pytest.approx((10, 10))


def test_circle_is_closed_and_accurate():
    doc = parse_svg(svg('<circle cx="50" cy="25" r="10" fill="none" stroke="black"/>'), tolerance=0.001)
    pl = doc.polylines[0]
    assert pl.closed and pl.points[0] == pl.points[-1]
    assert all(math.dist(p, (50, 25)) == pytest.approx(10, abs=1e-6) for p in pl.points)
    assert pl.length() == pytest.approx(2 * math.pi * 10, rel=1e-3)


def test_cubic_flattening_respects_tolerance():
    doc = parse_svg(svg('<path d="M0 0 C 0 50 100 50 100 0" stroke="black" fill="none"/>'), tolerance=0.01)
    pts = doc.polylines[0].points

    def bez(t):
        mt = 1 - t
        return (3 * mt * t * t * 100 + t**3 * 100, 3 * mt * mt * t * 50 + 3 * mt * t * t * 50)

    samples = [bez(i / 400) for i in range(401)]
    # Every true curve point lies close to the polyline.
    for s in samples:
        d = min(_seg_dist(s, a, b) for a, b in zip(pts, pts[1:]))
        assert d < 0.011


def _seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def test_path_relative_implicit_and_packed_arc_flags():
    cmds = parse_path("m10 10 5 0 0 5h-5z M0,0 a5 5 0 0110 0")
    kinds = [c[0] for c in cmds]
    assert kinds == ["M", "L", "L", "L", "Z", "M", "A"]
    assert cmds[1][1] == (15, 10) and cmds[2][1] == (15, 15) and cmds[3][1] == (10, 15)
    assert cmds[6][4:6] == (False, True) and cmds[6][6] == (10, 0)


def test_compact_numbers():
    cmds = parse_path("M.5.5L1e1-2")
    assert cmds == [("M", (0.5, 0.5)), ("L", (10.0, -2.0))]


def test_smooth_curves_reflect_controls():
    cmds = parse_path("M0 0 C0 10 10 10 10 0 S20 -10 20 0")
    assert cmds[2] == ("C", (10, -10), (20, -10), (20, 0))


def test_layers_colors_and_hidden():
    body = """
      <g inkscape:groupmode="layer" inkscape:label="A">
        <path d="M0 0 L1 1" style="stroke:#F00;fill:none"/>
        <g inkscape:groupmode="layer" inkscape:label="sub"><path d="M0 0 L2 2" stroke="rgb(0,0,255)" fill="none"/></g>
      </g>
      <g inkscape:groupmode="layer" inkscape:label="hidden" style="display:none"><path d="M0 0 L3 3" stroke="black"/></g>
      <path d="M0 0 L4 4" fill="none"/>
      <rect x="1" y="1" width="2" height="2"/>
    """
    doc = parse_svg(svg(body))
    assert [(p.layer, p.color) for p in doc.polylines] == [
        ("A", "#ff0000"), ("A/sub", "#0000ff"), ("default", "#000000"),
    ]


def test_rounded_rect_and_use():
    body = """
      <defs><rect id="r" width="10" height="10" rx="2" stroke="black" fill="none"/></defs>
      <use href="#r" x="5" y="5"/>
    """
    pl = parse_svg(svg(body)).polylines[0]
    xs, ys = [p[0] for p in pl.points], [p[1] for p in pl.points]
    assert pl.closed
    assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((5, 15, 5, 15))


def test_text_warns():
    doc = parse_svg(svg("<text>hi</text>"))
    assert doc.polylines == [] and "text" in doc.warnings[0]


def test_bad_input():
    with pytest.raises(SvgError):
        parse_svg("<html/>")
    with pytest.raises(SvgError):
        parse_svg("not xml")
    doc = parse_svg(svg('<path d="M0 0 L oops" stroke="black"/>'))
    assert doc.polylines == [] and "skipped" in doc.warnings[0]
