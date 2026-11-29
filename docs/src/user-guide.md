# Using the web interface

The interface is laid out like a desktop application. A menu bar and toolbar
run along the top. The centre holds the program, shown either as a toolpath
preview or as editable G-code. To its right are the **Export**, **Machine** and
**Piezo** tabs, then the **Camera** dock; the **Log** dock is at the bottom,
above the status bar. Hovering over a control shows a description of it, and
the same guide is available in the interface under **Help › User guide** (F1).

All state lives on the Pi: the program, the settings, the machine and piezo
connections and the camera are shared by every browser connected to it.
Display preferences (dock sizes, jog steps, ports last used) are stored in
each browser.

## The program

The central object is a G-code program. It is created in one of two ways:

- **Opening an SVG design.** The design is converted to G-code with the
  Export settings. The program is marked *SVG → G-code*, and changing an Export
  setting regenerates it.
- **Opening a G-code file** (`.gcode`, `.nc`, `.ngc`, `.gc`, `.tap`, `.txt`).
  The program is used as it is and marked *G-code file*; the Export settings do
  not apply, except the bed size shown in the preview.

A program can be edited in the **G-code** tab. Edits to a generated program
mark it *edited*; regenerating it from the SVG, or changing an Export setting,
discards the edits after a confirmation.

## Typical session

1. **File › Open…** (Ctrl+O) opens an SVG design or a G-code file; a file can
   also be dropped onto the centre panel.
2. The **Preview** shows the toolpath; the **G-code** tab shows and edits the
   program. For an SVG, the **Export** tab sets size and placement.
3. On the **Machine** tab, **Connect** opens the connection to the motion
   board; **Home** runs the homing cycle, or **Unlock** clears the alarm on a
   machine without limit switches.
4. On the **Piezo** tab, **Connect** opens the piezo board; the waveform is set
   and tested with **Pulse**.
5. The arrow keys, the jog pad and the camera crosshair position the head;
   **Set XY zero here** (and **Set zero Z** at the substrate) define the work
   origin.
6. **Run job** sends the program after a confirmation.

## Menus and toolbar

| Menu | Entry | Shortcut | Action |
| --- | --- | --- | --- |
| File | Open SVG or G-code… | Ctrl+O | Upload a file to the Pi as the program |
| File | Save G-code… | Ctrl+E | Download the program as a `.gcode` file |
| File | Regenerate G-code from SVG | | Rebuild the program from the SVG and the Export settings, discarding edits |
| File | Load machine profile… | | Replace the Export settings with a profile from `profiles/` |
| View | Preview, G-code editor | Alt+1, Alt+2 | Switch the centre panel |
| View | Fit preview | Ctrl+0 | Zoom the preview to the bed and program |
| View | Camera, Log | | Show or hide the docks |
| Machine | Jog Y+, Y−, X−, X+ | ↑ ↓ ← → | Move one XY step |
| Machine | Jog Z+, Z− | Page Up, Page Down | Move one Z step |
| Machine | Cancel jog | Esc | Stop a jog that is still moving |
| Machine | Stop | | Stop the job, or reset the board when no job runs |
| Help | User guide, Keyboard shortcuts, About | F1 | |

The toolbar has **Open**, **Save G-code**, **Fit preview** and **Stop**.

Jog keys send one step per key press; holding a key down does not repeat.
They are ignored while a text field or the G-code editor has focus, or while a
dialog or menu is open.

## Preview

The preview draws the program in machine coordinates (mm) with X to the right
and Y up. Draw moves (feed moves with the dispenser on) are solid, one colour
per group; travel moves are dashed grey. The short red and green lines are the
+X and +Y axes at the work origin, and the grid spacing adapts to the bed
size (shown in the corner). While a machine is connected, a red circle marks
the head. During a job, moves already sent to the machine are drawn solid and
the rest faded. The moves of the line under the G-code editor's cursor are
highlighted in orange.

Scrolling zooms about the pointer, dragging pans, and double-clicking fits.
Below the centre panel are the program summary (paths, groups, extent, draw
and travel length, estimated time, line count, pauses) and the first warnings.

## G-code tab

A Monaco editor with G-code syntax colouring. Edits are applied 0.4 s after
typing stops: the Pi parses the program and the preview, summary and warnings
update. Lines with problems are underlined, with the message on hover:
lines longer than GRBL's 79-character limit, feed moves before any `F` word,
and commands the preview does not draw (such as probing). The editor is read
only while a job runs.

| Control | Action |
| --- | --- |
| Status text | Number of lines, lines sent to the machine (without blank and comment lines), warnings |
| Regenerate from SVG | Shown for an edited generated program; rebuilds it from the SVG |
| Save | Download the program |

## Export tab

The settings convert an SVG design to G-code (see
[SVG to G-code](./gcode-export.md)). Changes are applied 150 ms after the last
edit and saved on the Pi.

| Group | Setting | Meaning |
| --- | --- | --- |
| Piezo | Output | Preset for the controller output that switches the dispenser |
| | On, Off | G-code that starts and stops dispensing |
| | Dwell after on, after off | Pause after switching, before moving |
| Motion | Draw feed | Speed while dispensing (mm/min) |
| | Travel with G0 rapids | Travel at the machine's maximum rate |
| | Travel feed | Travel speed when G0 rapids are off |
| Placement | Scaling | *Physical SVG size* or *Fit to bed* |
| | Align | Physical mode: page corner or the design's bounding box at the offset |
| | Scale | Physical mode: size multiplier |
| | Margin | Fit mode: border kept free around the design |
| | Bed width, height | Usable travel; also the bed drawn in the preview |
| | Offset X, Y | Shift from the work origin |
| | Flip Y | Mirror Y so the plot matches the SVG |
| Paths | Group by | Layer, colour, or a single group |
| | Plot | Groups included in the job |
| | Pause (M0) between groups | Hold after each group until Resume |
| | Optimise path order | Reorder paths to shorten travel |
| | Curve tolerance | Maximum deviation of flattened curves |
| | Home ($H) at start | Run the homing cycle first |

**Save G-code…** at the bottom downloads the program.

## Machine tab

| Group | Control | Action |
| --- | --- | --- |
| Connection | Board | GRBL (serial) or Duet 3 (network) |
| | Port, ↻ | Serial port of the GRBL board and rescan; `/dev/grbl` is the Arduino, `sim` a simulated machine |
| | Baud | Serial speed, 115200 for GRBL 1.1 |
| | Host, Password | Duet address and password |
| | Connect / Disconnect | Open or close the connection |
| | State | Controller state: Idle, Run, Hold, Jog, Alarm, Door… |
| | X, Y, Z readout | Head position in work coordinates (mm) |
| Job | Run job | Confirm, then send the program; it runs relative to the work origin |
| | Stop | Stop the job (decelerate, then reset) and switch the dispenser off |
| | Pause | Feed hold: decelerate and hold |
| | Resume | Continue after Pause or an `M0` between groups |
| | Progress bar | Lines acknowledged by the board |
| Jog | Arrow pad | Move one XY step in eight directions; ■ cancels a jog in progress |
| | Z+, Z− | Move one Z step |
| | XY step, presets | Distance per XY step: 0.01, 0.1, 1, 10 mm or any value |
| | Z step | Distance per Z step |
| | Feed | Speed of jogs and of Move to |
| Position | X, Y, Z fields, Move to | Move to a position in work coordinates; empty fields leave their axis unchanged |
| | Use current | Fill the fields with the current position |
| | Go to XY zero | Move to X0 Y0 |
| | Set XY zero here | Make the current position X0 Y0 |
| | Set zero X, Y, Z, All | Make the current position zero on one axis or all |
| Machine | Unlock ($X) | Clear an alarm without homing |
| | Home ($H) | Run the homing cycle (requires `$22=1`) |
| | Soft reset | Stop all motion at once and switch the dispenser off |
| Console | Command line, Send | Send one G-code line or `$` command, e.g. `$$`; replies appear in the log |

Commands need a connected, idle machine; Stop, Pause, Resume and Soft reset
are available whenever connected. Jogs and Move to are sent as GRBL jog
commands, so they respect soft limits and can be cancelled.

## Piezo tab

The Piezo tab controls the Raspberry Pi Pico on the piezo amplifier board (see
[Piezo board](./piezo.md)).

| Group | Control | Action |
| --- | --- | --- |
| Connection | Port, ↻ | Serial port of the Pico; `/dev/piezo` is the Pico, `sim` a simulated board |
| | Connect / Disconnect | Open the connection, or switch the output off and close it |
| | Output | Whether the amplifier output is on, and whether it follows the trigger |
| Output | On, Off | Switch the amplifier output |
| | Pulse, ms | Switch the output on for the given time, then off |
| Waveform | Frequency | Sine frequency, 1 Hz to 12.5 MHz |
| | Amplitude | Drive amplitude in percent of the DAC range |
| | Follow the GRBL trigger during jobs | Let the trigger input, wired to the GRBL dispenser output, switch the amplifier, so the program's on/off commands control the piezo in step with motion |
| | Apply waveform | Send the frequency and amplitude |
| Console | Command line, Send | Send a raw command (`STATUS`, `PING`, …) and log the reply |

## Camera dock

The source list contains the cameras attached to the Pi (the camera on the
CSI connector and USB cameras), a test pattern, and *Network stream (URL)* for
any Motion-JPEG stream, which the browser opens directly. **Start** and
**Stop** control the live view; ↻ rescans cameras. **Crosshair** marks the
image centre. **Snapshot…** downloads the current frame. One camera is shared
by all viewers; capture stops a few seconds after the last viewer stops, when
the dock is hidden, or while the browser tab is in the background.

## Log and status bar

The log lists messages from the Pi (connections, commands, replies from the
boards with explanations of GRBL error codes, job results) and from the
browser. The status bar shows the latest message, whether the browser can
reach the Pi, and the software version.
