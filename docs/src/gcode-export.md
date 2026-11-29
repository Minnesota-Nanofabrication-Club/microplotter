# SVG to G-code

`clientSide.gcode` converts an SVG design into a G-code program for a machine
with a fixed Z height and a piezo dispenser that is switched on for every
stroke and off for every travel move.

```python
from clientSide.gcode import PlotSettings, svg_to_gcode

job = svg_to_gcode("design.svg", PlotSettings(feed_rate=150))
job.write("design.gcode")
print(job.summary())
```

## Conversion steps

1. **Parse** (`gcode/svg.py`). Reads `path`, `line`, `polyline`, `polygon`,
   `rect` (including rounded corners), `circle`, `ellipse` and `use`, applies
   every `transform`, and converts the `viewBox` and `width`/`height` to
   millimetres. Curves and arcs are flattened to straight segments within
   `tolerance`. Each stroke records its Inkscape layer and its colour (the
   stroke colour, or the fill colour for unstroked shapes). Hidden elements are
   skipped. Text and embedded images are skipped with a warning; text must be
   converted to paths first (Inkscape: *Path › Object to Path*).
2. **Place** (`gcode/generate.py`). In `physical` mode the design keeps its
   real size, multiplied by `scale`, and `align` chooses whether the bottom-left
   corner of the page (`page`) or of the design (`bbox`) is placed at the
   offset. In `fit` mode the design is scaled to fill the bed minus `margin`
   and centred. Y is flipped by default because SVG's Y axis points down. A
   warning is added if anything lies outside the bed.
3. **Group**. Strokes are split by layer or colour in document order, and
   `include` restricts the job to some groups. With `pause_between_groups`, an
   `M0` between groups holds the machine until cycle start (Resume), for
   example to change ink.
4. **Order**. Within each group the next stroke is the nearest one. Open
   strokes may be reversed, and closed loops start at the vertex nearest the
   tool. Consecutive strokes closer than `join_tolerance` are drawn without
   switching the dispenser off.
5. **Emit**. The program starts with `G21 G90 G17 G94` and the dispenser off,
   then for each stroke travels to its start (`G0`, or `G1` at `travel_rate`),
   switches the dispenser on (with an optional `G4` dwell), draws with `G1` at
   `feed_rate`, and switches it off. It ends with an optional return to X0 Y0
   and `M2`. Every line fits GRBL's 80-character limit.

## Settings

| Field | Default | Meaning |
| --- | --- | --- |
| `feed_rate` | 200 | Drawing speed, mm/min |
| `travel_rate` | None | Travel speed, mm/min; None uses G0 rapids |
| `tool_on`, `tool_off` | `M3 S1000`, `M5` | G-code that switches the dispenser |
| `tool_on_dwell`, `tool_off_dwell` | 0 | Pause after switching, s |
| `scale_mode` | `physical` | `physical` or `fit` |
| `scale` | 1 | Size multiplier in physical mode |
| `align` | `page` | `page` or `bbox`, physical mode |
| `bed_width`, `bed_height` | 100 | Usable travel, mm |
| `margin` | 0 | Free border in fit mode, mm |
| `offset_x`, `offset_y` | 0 | Shift from the work origin, mm |
| `flip_y` | true | Mirror Y (SVG Y down, machine Y up) |
| `tolerance` | 0.01 | Maximum curve-flattening error on the bed, mm |
| `group_by` | `layer` | `layer`, `color` or `none` |
| `include` | [] | Groups to plot; empty plots all |
| `pause_between_groups` | true | `M0` between groups |
| `optimize` | true | Reorder and reverse paths to shorten travel |
| `join_tolerance` | 0.005 | Maximum gap drawn without switching off, mm |
| `min_path_length` | 0 | Strokes shorter than this are dropped, mm |
| `decimals` | 3 | Digits after the decimal point |
| `home_first` | false | Start with `$H` |
| `return_to_origin` | true | Travel to X0 Y0 at the end |
| `preamble`, `postamble` | "" | Extra G-code after the header and before the end |

## Piezo output

The controller output that drives the piezo driver is set by `tool_on` and
`tool_off`:

| Output | `tool_on` | `tool_off` |
| --- | --- | --- |
| Spindle enable (default) | `M3 S1000` | `M5` |
| Flood coolant | `M8` | `M9` |
| Mist coolant | `M7` | `M9` |

GRBL waits for the planner to empty before changing the spindle or coolant
state, so the dispenser switches exactly at stroke boundaries, at the cost of
a brief stop at each one. Laser mode (`$32`) must be off: with it on, `M3` is
not synchronised with motion and the output switches off during `G0`.

## Streaming to GRBL

`gcode/grbl.py` implements GRBL's character-counting protocol: as many lines
are sent as fit in GRBL's 128-byte receive buffer, which keeps the motion
planner full. Status is requested with `?`.

| Action | Real-time command |
| --- | --- |
| Pause | Feed hold `!` |
| Resume | Cycle start `~`; also continues after `M0` |
| Stop | Feed hold, wait for the machine to stop, then soft reset (Ctrl-X), which switches the dispenser off and keeps the position |
| Jog cancel | `0x85` |

An `error:N` reply stops the stream the same way and reports the offending
line; an `ALARM` aborts the job. Error and alarm codes are reported with their
meaning. Jobs run relative to the work origin, set with `G10 L20 P1 X0 Y0`
(**Set XY zero here**) or by homing (`$H`, with `$22=1`).

## Reading programs

`gcode/program.py` reads a G-code program back into moves for the preview and
the editor, so opened files and hand edits are shown the same way as
generated programs. It interprets `G0`–`G3` (arcs by centre offset or radius),
`G4`, `G20`/`G21`, `G90`/`G91`, `G92` and `M0`–`M9`. A feed move with the
dispenser on (after `M3`, `M4`, `M7` or `M8`) is a draw move; everything else
is travel. `; group: name` comments set the group of the following moves.

Each point records its source line and the number of lines a GRBL stream has
sent up to that line, which relates job progress to the preview. Lines longer
than GRBL's limit, feed moves before any `F` word and commands that are not
drawn (probing, jogs) are reported as warnings with their line numbers.

## Command-line tool

`microplotter-gcode` exposes the same conversion and streaming:

| Command | Purpose |
| --- | --- |
| `export SVG [-o FILE]` | Write the G-code (default: next to the SVG; `-` for standard output) |
| `layers SVG` | Print the page size and the layers and colours with path counts and lengths |
| `ports` | List serial ports |
| `send GCODE --port PORT` | Stream a G-code file |
| `plot SVG --port PORT [-y]` | Convert and stream in one step, after confirmation unless `-y` |

Settings come from the defaults, then `--profile FILE`, then these options:
`--feed`, `--travel`, `--tool-on`, `--tool-off`, `--on-dwell`, `--off-dwell`,
`--mode`, `--scale`, `--align`, `--bed W H`, `--margin`, `--offset X Y`,
`--tolerance`, `--group-by`, `--only GROUP` (repeatable), `--no-pause`,
`--no-optimize`, `--no-flip`, `--home`, `--decimals`. `send` and `plot` also
take `--baud` (default 115200) and `--unlock` (send `$X` first).
