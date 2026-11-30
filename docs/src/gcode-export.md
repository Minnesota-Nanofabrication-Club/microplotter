# SVG to G-code

`clientSide.gcode.convert` converts an SVG design into a G-code program for a
machine with a fixed Z height and a piezo dispenser that is switched on for
every stroke and off for every travel move. It uses
[vpype](https://github.com/abey79/vpype) to read and process the drawing and
[vpype-gcode](https://github.com/plottertools/vpype-gcode) to write G-code,
with a profile for GRBL or for Duet 3 (RepRapFirmware).

```python
from clientSide.gcode import PlotSettings, convert_file

conversion = convert_file("design.svg", PlotSettings(feed_rate=150, flavor="grbl"))
conversion.write("design.gcode")
print(conversion.summary(), conversion.warnings)
```

In the web interface the conversion runs when an SVG is opened (if the
current program is empty or an unedited conversion), when **Convert to
G-code** is clicked, and when a setting changes while the program is an
unedited conversion.

## Conversion steps

1. **Read** with vpype (svgelements underneath): every shape, transform and
   unit is applied, and curves become line segments of at most 0.05 mm on the
   stage. Paths are grouped by Inkscape layer, by stroke colour, or into one
   group. Text and embedded images are not converted (a warning is given);
   text must be converted to paths first (Inkscape: *Path › Object to Path*).
2. **Place** on the stage: units are converted to millimetres, Y is flipped,
   and the design is kept at its size or fitted to the stage
   (see [Units and coordinates](./units.md)). The placement is one affine
   transform, also used to draw the SVG in the SVG preview.
3. **Optimise** with vpype commands: `linesimplify` removes points within
   `tolerance` of a straight line; with `optimize`, `linemerge` joins paths
   whose ends are closer than `join_tolerance` and `linesort` orders paths to
   shorten travel; `filter` drops paths shorter than `min_path_length`.
4. **Write** with vpype-gcode's `gwrite` and a profile built from the
   settings (`gwrite_profile`): a header, then per group a `; group:` comment,
   and per path a travel move to its start, the dispenser on command (and
   dwell), the feed rate, the `G1` moves, and the dispenser off command (and
   dwell). Groups are separated by a pause when `pause_between_groups` is set.
   The program ends with an optional return to X0 Y0 and `M2`.

The written program is read back by `gcode/program.py` for the preview and
the statistics.

## Dialects

| | GRBL 1.1 (`flavor = "grbl"`) | Duet 3 / RepRapFirmware (`"duet"`) |
| --- | --- | --- |
| Pause between groups | `M0` (resume with cycle start) | `M226` (resume with `M24`) |
| Dwell | `G4 P<seconds>` | `G4 S<seconds>` |
| Home (`home_first`) | `$H` | `G28` |
| Header | `G21 G90 G17 G94`, dispenser off | same |

Example (GRBL, dwell 0.1 s):

```text
; group: outline
G0 X5.000 Y15.000
M3 S1000
G4 P0.1
G1 F200
G1 X15.000 Y15.000
G1 X15.000 Y5.000
M5
```

## Settings

| Field | Default | Meaning |
| --- | --- | --- |
| `flavor` | `grbl` | G-code dialect: `grbl` or `duet` |
| `feed_rate` | 200 | Drawing speed, mm/min |
| `travel_rate` | None | Travel speed, mm/min; None uses G0 rapids |
| `tool_on`, `tool_off` | `M3 S1000`, `M5` | G-code that switches the dispenser |
| `tool_on_dwell`, `tool_off_dwell` | 0 | Pause after switching, s |
| `svg_unit` | `auto` | `auto`: units as declared; `mm`: one SVG user unit per millimetre |
| `scale_mode` | `physical` | `physical` or `fit` (fit to the stage's active area) |
| `scale` | 1 | Size multiplier in physical mode |
| `align` | `page` | `page` or `bbox`, physical mode |
| `bed_width`, `bed_height` | 100 | Stage size, mm |
| `margin` | 0 | Free border in fit mode, mm |
| `offset_x`, `offset_y` | 0 | Shift from the work origin, mm |
| `flip_y` | true | Mirror Y (SVG Y down, machine Y up) |
| `tolerance` | 0.01 | Maximum deviation of simplified curves, mm |
| `group_by` | `layer` | `layer`, `color` or `none` |
| `include` | [] | Groups to plot; empty plots all |
| `pause_between_groups` | true | Pause between groups |
| `optimize` | true | Merge and reorder paths |
| `join_tolerance` | 0.005 | Maximum gap merged when optimising, mm |
| `min_path_length` | 0 | Shorter strokes are dropped, mm |
| `decimals` | 3 | Digits after the decimal point |
| `home_first` | false | Home at the start |
| `return_to_origin` | true | Travel to X0 Y0 at the end |
| `preamble`, `postamble` | "" | Extra G-code after the header and before the end |

## Piezo output

The controller output that drives the piezo board's trigger is set by
`tool_on` and `tool_off`:

| Output | `tool_on` | `tool_off` |
| --- | --- | --- |
| Spindle enable (default) | `M3 S1000` | `M5` |
| Flood coolant | `M8` | `M9` |
| Mist coolant | `M7` | `M9` |

GRBL waits for the planner to empty before changing the spindle or coolant
state, so the dispenser switches exactly at stroke boundaries, at the cost of
a brief stop at each one. Laser mode (`$32`) must be off: with it on, `M3` is
not synchronised with motion.

## Reading programs

`gcode/program.py` reads any G-code program back into moves for the
previews and the editor. It interprets `G0`–`G3` (arcs by centre offset or
radius), `G4`, `G20`/`G21`, `G90`/`G91`, `G92` and `M0`–`M9`. A feed move in X
or Y while the dispenser is on (after `M3`, `M4`, `M7` or `M8`) is a draw
move; programs that never use these commands, such as pen-plotter programs
that lower a pen with Z, count every feed move in X or Y as drawing.
`; group: name` comments set the group of the following moves.

Each point records its source line and the number of lines a GRBL stream has
sent up to that line, which relates job progress to the preview. Lines over
GRBL's length limit, feed moves before any `F`, and commands that are not
drawn (probing, jogs) are reported with their line numbers.

## Viewing programs in other software

The programs are plotter (CNC) G-code: `G0`/`G1` moves in X and Y at a fixed
Z, with the dispenser switched by `M3`/`M5` or `M8`/`M9`, and no extrusion.
3D-printer G-code viewers such as the PrusaSlicer G-code viewer draw a move
only when it extrudes filament (an `E` word) and hide travel moves by
default, so they show these programs as empty. The program can be checked in
the previews here, or in CNC G-code viewers such as
[NC Viewer](https://ncviewer.com), [CAMotics](https://camotics.org) or CNCjs.
Adding `E` words to make a printer viewer show the moves would make the
program unusable on GRBL, which rejects `E`.

## Command-line tool

`microplotter-gcode` exposes the same conversion and GRBL streaming:

| Command | Purpose |
| --- | --- |
| `export SVG [-o FILE]` | Write the G-code (default: next to the SVG; `-` for standard output) |
| `layers SVG` | Print the page size and the layers and colours with path counts and lengths |
| `ports` | List serial ports |
| `send GCODE --port PORT` | Stream a G-code file to GRBL |
| `plot SVG --port PORT [-y]` | Convert and stream in one step, after confirmation unless `-y` |

Settings come from the defaults, then `--profile FILE`, then these options:
`--flavor`, `--svg-unit`, `--feed`, `--travel`, `--tool-on`, `--tool-off`,
`--on-dwell`, `--off-dwell`, `--mode`, `--scale`, `--align`, `--bed W H`,
`--margin`, `--offset X Y`, `--tolerance`, `--group-by`, `--only GROUP`
(repeatable), `--no-pause`, `--no-optimize`, `--no-flip`, `--home`,
`--decimals`. `send` and `plot` also take `--baud` (default 115200) and
`--unlock` (send `$X` first).
