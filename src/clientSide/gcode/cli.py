"""Command-line front end.

    microplotter-gcode export design.svg -o design.gcode --profile profiles/microplotter.toml
    microplotter-gcode layers design.svg
    microplotter-gcode ports
    microplotter-gcode send design.gcode --port /dev/ttyUSB0
    microplotter-gcode plot design.svg --port /dev/ttyUSB0

Settings come from the built-in defaults, then ``--profile`` (TOML with
:class:`PlotSettings` field names), then any options given on the command line.
"""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

from clientSide.gcode.convert import PX_PER_MM, Conversion, convert_file, read_groups
from backend.machine.grbl_protocol import Grbl, GrblError, StreamCancelled, list_ports
from clientSide.gcode.settings import FLAVORS, GROUP_MODES, SCALE_MODES, SVG_UNITS, PlotSettings

# Command-line options that map one-to-one to PlotSettings fields.
_SETTING_OPTIONS = {
    "feed": "feed_rate",
    "travel": "travel_rate",
    "tool_on": "tool_on",
    "tool_off": "tool_off",
    "on_dwell": "tool_on_dwell",
    "off_dwell": "tool_off_dwell",
    "mode": "scale_mode",
    "scale": "scale",
    "align": "align",
    "margin": "margin",
    "tolerance": "tolerance",
    "group_by": "group_by",
    "decimals": "decimals",
    "flavor": "flavor",
    "svg_unit": "svg_unit",
}


def _add_settings_args(p: argparse.ArgumentParser) -> None:
    """Add the options that override plot settings."""
    g = p.add_argument_group("plot settings (override the profile)")
    g.add_argument("--profile", type=Path, help="TOML file of PlotSettings values")
    g.add_argument("--flavor", choices=FLAVORS, help="G-code dialect: grbl or duet")
    g.add_argument("--svg-unit", choices=SVG_UNITS, help="auto: units as declared; mm: one SVG unit is one millimetre")
    g.add_argument("--feed", type=float, help="drawing feed rate, mm/min")
    g.add_argument("--travel", type=float, help="travel feed rate, mm/min (default: G0 rapids)")
    g.add_argument("--tool-on", help="G-code that switches the piezo on, e.g. 'M3 S1000' or 'M8'")
    g.add_argument("--tool-off", help="G-code that switches the piezo off, e.g. 'M5' or 'M9'")
    g.add_argument("--on-dwell", type=float, help="seconds to wait after piezo on")
    g.add_argument("--off-dwell", type=float, help="seconds to wait after piezo off")
    g.add_argument("--mode", choices=SCALE_MODES, help="physical SVG size or fit to bed")
    g.add_argument("--scale", type=float, help="extra scale factor (physical mode)")
    g.add_argument("--align", choices=("page", "bbox"), help="what lands on the offset (physical mode)")
    g.add_argument("--bed", nargs=2, type=float, metavar=("W", "H"), help="bed size in mm")
    g.add_argument("--margin", type=float, help="fit mode: clearance from bed edges, mm")
    g.add_argument("--offset", nargs=2, type=float, metavar=("X", "Y"), help="origin offset in mm")
    g.add_argument("--tolerance", type=float, help="curve flattening tolerance, mm")
    g.add_argument("--group-by", choices=GROUP_MODES, help="split into groups by layer or colour")
    g.add_argument("--only", action="append", metavar="GROUP",
                   help="plot only this layer/colour (repeatable)")
    g.add_argument("--no-pause", action="store_true", help="no M0 pause between groups")
    g.add_argument("--no-optimize", action="store_true", help="keep document path order")
    g.add_argument("--no-flip", action="store_true", help="do not flip Y (SVG Y-down → machine Y-up)")
    g.add_argument("--home", action="store_true", help="start the program with $H")
    g.add_argument("--decimals", type=int, help="coordinate decimals")


def _settings_from_args(args: argparse.Namespace) -> PlotSettings:
    """Plot settings from the defaults, then ``--profile``, then the command-line options."""
    base = PlotSettings.from_toml(args.profile) if args.profile else PlotSettings()
    changes = {
        field: getattr(args, opt)
        for opt, field in _SETTING_OPTIONS.items()
        if getattr(args, opt) is not None
    }
    if args.bed:
        changes["bed_width"], changes["bed_height"] = args.bed
    if args.offset:
        changes["offset_x"], changes["offset_y"] = args.offset
    if args.only:
        changes["include"] = args.only
    if args.no_pause:
        changes["pause_between_groups"] = False
    if args.no_optimize:
        changes["optimize"] = False
    if args.no_flip:
        changes["flip_y"] = False
    if args.home:
        changes["home_first"] = True
    settings = base.replace(**changes)
    settings.validate()
    return settings


def _export(args: argparse.Namespace) -> Conversion:
    """Convert the SVG named on the command line."""
    settings = _settings_from_args(args)
    job = convert_file(args.svg, settings)
    for w in job.warnings:
        print(f"warning: {w}", file=sys.stderr)
    print(job.summary(), file=sys.stderr)
    return job


def cmd_export(args: argparse.Namespace) -> int:
    """``export``: write the G-code to ``-o`` (default: the SVG's name with ``.gcode``; ``-`` for standard output)."""
    job = _export(args)
    out = args.output or args.svg.with_suffix(".gcode")
    if str(out) == "-":
        sys.stdout.write(job.text())
    else:
        job.write(out)
        print(f"wrote {out}", file=sys.stderr)
    return 0


def cmd_layers(args: argparse.Namespace) -> int:
    """``layers``: print the page size and the design's layers and colours with path counts and lengths."""
    svg = args.svg.read_text(encoding="utf-8")
    for by in ("layer", "color"):
        document = read_groups(svg, PlotSettings(group_by=by), PX_PER_MM * 0.05)
        if by == "layer":
            page = document.page_size
            print(f"page: {page[0] / PX_PER_MM:.2f} × {page[1] / PX_PER_MM:.2f} mm" if page else "page: ?")
        print(f"\nby {by}:")
        for layer in document.layers.values():
            print(f"  {str(layer.property('vp_name')):<24} {len(layer):>6} paths  {layer.length() / PX_PER_MM:>10.1f} mm")
    return 0


def cmd_ports(_args: argparse.Namespace) -> int:
    """``ports``: list the serial ports."""
    ports = list_ports()
    if not ports:
        print("no serial ports found", file=sys.stderr)
        return 1
    for device, desc in ports:
        print(f"{device}\t{desc}")
    return 0


def _stream(lines: list[str], args: argparse.Namespace) -> int:
    """Stream G-code lines to GRBL, printing progress; Ctrl-C stops the machine. Returns the exit status."""
    stop = threading.Event()

    def progress(done: int, total: int) -> None:
        """Print the number of acknowledged lines on one updating line."""
        pct = 100 * done // total if total else 100
        print(f"\r{done}/{total} lines ({pct}%)", end="", file=sys.stderr, flush=True)

    grbl = Grbl(args.port, args.baud, on_message=lambda m: print(f"\n[grbl] {m}", file=sys.stderr))
    try:
        with grbl:
            print(f"connected: {grbl.version}", file=sys.stderr)
            if args.unlock:
                grbl.command("$X")
            print("streaming — Ctrl+C stops the machine", file=sys.stderr)
            try:
                grbl.stream(lines, progress=progress, stop=stop)
            except KeyboardInterrupt:
                stop.set()
                grbl.stop_motion()
                print("\nstopped", file=sys.stderr)
                return 130
    except StreamCancelled:
        print("\nstopped", file=sys.stderr)
        return 130
    except GrblError as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 1
    print("\ndone", file=sys.stderr)
    return 0


def cmd_send(args: argparse.Namespace) -> int:
    """``send``: stream an existing G-code file."""
    return _stream(args.gcode.read_text(encoding="ascii").splitlines(), args)


def cmd_plot(args: argparse.Namespace) -> int:
    """``plot``: export an SVG and stream it in one step."""
    job = _export(args)
    if not job.toolpaths:
        return 1
    if not args.yes:
        answer = input("start plotting? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            return 1
    return _stream(job.gcode, args)


def _add_port_args(p: argparse.ArgumentParser) -> None:
    """Add ``--port`` and ``--baud``."""
    p.add_argument("--port", required=True, help="serial port, e.g. /dev/ttyUSB0 or COM3")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--unlock", action="store_true", help="send $X before streaming (clears an alarm)")


def build_parser() -> argparse.ArgumentParser:
    """The argument parser with all sub-commands."""
    parser = argparse.ArgumentParser(
        prog="microplotter-gcode",
        description="Convert microplotter SVG designs to GRBL G-code and stream them.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("export", help="convert an SVG to a .gcode file")
    p.add_argument("svg", type=Path)
    p.add_argument("-o", "--output", type=Path, help="output path ('-' for stdout; default: next to the SVG)")
    _add_settings_args(p)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("layers", help="list the layers and colours in an SVG")
    p.add_argument("svg", type=Path)
    p.set_defaults(func=cmd_layers)

    p = sub.add_parser("ports", help="list serial ports")
    p.set_defaults(func=cmd_ports)

    p = sub.add_parser("send", help="stream a .gcode file to GRBL")
    p.add_argument("gcode", type=Path)
    _add_port_args(p)
    p.set_defaults(func=cmd_send)

    p = sub.add_parser("plot", help="convert an SVG and stream it straight to GRBL")
    p.add_argument("svg", type=Path)
    p.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    _add_settings_args(p)
    _add_port_args(p)
    p.set_defaults(func=cmd_plot)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point of ``microplotter-gcode``; returns the exit status."""
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
