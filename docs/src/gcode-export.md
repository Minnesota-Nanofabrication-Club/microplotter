# SVG → G-code export

The microplotter runs GRBL 1.1 on an Arduino Uno with a CNC shield. Z stays
fixed during a job. A piezo dispenser is switched **on for every stroke** and
**off for every travel move**.

## Pipeline

1. **Parse** (`gcode/svg.py`). Reads `path`, `line`, `polyline`, `polygon`,
   `rect` (including rounded corners), `circle`, `ellipse` and `use`. It applies
   every `transform` and converts the `viewBox` and `width`/`height` to
   millimetres. Curves and arcs are flattened to straight segments within
   `tolerance` mm. Each stroke records its Inkscape layer and its colour (the
   stroke colour, or the fill colour if there is no stroke). Hidden elements
   (`display:none`) are skipped. Text is skipped with a warning, so convert text
   to paths first (Inkscape: *Path → Object to Path*).
2. **Place** (`gcode/generate.py`). Two scaling modes:
   - `physical`: keeps the SVG's real size (× `scale`). The `align` setting
     chooses what sits at the offset: the bottom-left of the page (`page`) or of
     the design itself (`bbox`).
   - `fit`: scales the design to fill the bed minus `margin` and centres it.

   Y is flipped by default, because SVG Y points down and machine Y points up.
   A warning appears if anything falls outside the bed.
3. **Group**. Strokes are split by layer or colour, in document order, and
   `include` can restrict the job to some groups. Between groups the program
   inserts `M0`. GRBL then holds until you press **Resume** (cycle start `~`),
   which gives you a chance to change ink or needle.
4. **Order**. Within each group the next stroke is chosen by nearest
   neighbour. Open strokes can be reversed, and closed loops start at the vertex
   nearest the tool. Strokes that join end-to-start are drawn without switching
   the piezo off.
5. **Emit**. The output is `G21 G90`, then for each stroke: `G0` to its start,
   piezo on (with an optional `G4` dwell), `G1` moves at `feed_rate`, piezo off.
   It ends with `M2`. Every line stays within GRBL's 80-character limit.

## Piezo output

The shield output that drives the piezo hasn't been decided yet, so the
commands are settings:

| Wiring | `tool_on` | `tool_off` |
| --- | --- | --- |
| Spindle enable (default) | `M3 S1000` | `M5` |
| Flood coolant | `M8` | `M9` |
| Mist coolant | `M7` | `M9` |

GRBL waits for the planner to empty before changing the spindle or coolant
state. That means the piezo switches exactly at stroke boundaries, at the cost
of a brief stop at each one. Leave laser mode (`$32`) **off**: with it on, `M3`
is not synchronised and the spindle output switches off during `G0`.

## Streaming (`gcode/grbl.py`)

The streamer uses GRBL's character-counting protocol. It keeps as many lines
in flight as fit in the 128-byte receive buffer, which keeps the planner full.
It polls status with `?`.

- **Pause** sends feed hold `!`. **Resume** sends cycle start `~`, which also
  continues past an `M0`.
- **Stop** sends feed hold, waits for the machine to stop, then soft-resets
  (Ctrl-X). That turns the piezo off and keeps the position.
- If GRBL returns an `error:N`, the stream stops the same way and reports the
  offending line. An `ALARM` also aborts the job.

Jobs run from the current work zero. Use **Set XY zero here**
(`G10 L20 P1 X0 Y0`), or home with `$H` if the machine has homing switches
(`$22=1`).

## Profiles

`profiles/microplotter.toml` holds machine settings. The keys are the field
names of `PlotSettings`. Pass it with `--profile`; any CLI option overrides it.
The GUI remembers its own settings in `QSettings`.
