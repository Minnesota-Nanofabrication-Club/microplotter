"""G-code for the microplotter: converting SVG designs, reading programs, and talking to GRBL.

    from clientSide.gcode import PlotSettings, convert_file

    conversion = convert_file("design.svg", PlotSettings(feed_rate=150, flavor="grbl"))
    conversion.write("design.gcode")

* :mod:`~clientSide.gcode.settings`: :class:`PlotSettings`
* :mod:`~clientSide.gcode.convert`: SVG to G-code with vpype and vpype-gcode
* :mod:`~clientSide.gcode.program`: reading G-code back into moves
* :mod:`~backend.machine.grbl_protocol`: the GRBL serial protocol
* :mod:`~clientSide.gcode.cli`: the ``microplotter-gcode`` command
"""

from clientSide.gcode.convert import Conversion, ConversionError, Placement, Toolpath, convert_file, convert_svg
from clientSide.gcode.program import Program, parse_program
from clientSide.gcode.settings import PlotSettings

__all__ = [
    "Conversion",
    "ConversionError",
    "Placement",
    "PlotSettings",
    "Program",
    "Toolpath",
    "convert_file",
    "convert_svg",
    "parse_program",
]
