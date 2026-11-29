"""SVG → G-code export and GRBL streaming for the microplotter.

Qt-free so it can be used from the CLI, scripts and tests as well as the GUI.

    from clientSide.gcode import PlotSettings, svg_to_gcode
    job = svg_to_gcode("design.svg", PlotSettings(feed_rate=150))
    job.write("design.gcode")
"""

from clientSide.gcode.generate import (
    PlotJob,
    PlotSettings,
    Toolpath,
    build_job,
    flatten_tolerance,
    svg_to_gcode,
)
from clientSide.gcode.svg import Polyline, SvgDocument, SvgError, load_svg, parse_svg

__all__ = [
    "PlotJob",
    "PlotSettings",
    "Polyline",
    "SvgDocument",
    "SvgError",
    "Toolpath",
    "build_job",
    "flatten_tolerance",
    "load_svg",
    "parse_svg",
    "svg_to_gcode",
]
