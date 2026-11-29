# Using the web interface

The interface is laid out like a desktop application: a menu bar and toolbar
at the top, the toolpath preview with the **Export** and **Machine** tabs in
the centre, the **Camera** dock on the right, the **Log** dock at the bottom,
and a status bar. Hovering over a control shows a description of it. The same
guide is available in the interface under **Help › User guide** (F1).

All state lives on the Pi: the loaded design, the settings, the machine
connection and the camera are shared by every browser connected to it.
Preferences that only affect the display, such as dock sizes and the jog step,
are stored in each browser.

## Typical session

1. **File › Open SVG…** (Ctrl+O) opens a design. An SVG file can also be
   dropped onto the preview.
2. The **Export** tab sets the size and placement; the preview updates as
   settings change.
3. On the **Machine** tab, choosing the serial port and clicking **Connect**
   opens the connection to the board.
4. **Home** runs the homing cycle; **Unlock** clears the alarm on machines
   without limit switches.
5. The jog pad and the camera crosshair position the head at the start of the
   design; **Set XY zero here** makes that point the work origin.
6. **Run job** sends the design to the machine after a confirmation.

## Menus and toolbar

| Menu | Entry | Shortcut | Action |
| --- | --- | --- | --- |
| File | Open SVG… | Ctrl+O | Upload an SVG design to the Pi |
| File | Export G-code… | Ctrl+E | Download the job as a `.gcode` file |
| File | Load machine profile… | | Replace the settings with a profile from `profiles/` |
| View | Fit preview | Ctrl+0 | Zoom the preview to the bed |
| View | Camera, Log | | Show or hide the docks |
| Machine | Jog Y+, Y−, X−, X+ | Ctrl+↑ ↓ ← → | Move one jog step |
| Machine | Cancel jog | Esc | Stop a jog that is still moving |
| Help | User guide, Keyboard shortcuts, About | F1 | |

Jog shortcuts are ignored while a text field has focus or a dialog is open.

## Preview

The preview shows the design in machine coordinates (mm) with X to the right
and Y up. The short red and green lines are the +X and +Y axes at the work
origin. Each group (layer or colour) has its own colour; dashed grey lines are
travel moves. The grid spacing adapts to the bed size, with every fifth line
darker; the spacing and bed size are shown in the corner. While a machine is
connected, a red circle marks the head position.

Scrolling zooms about the pointer, dragging pans, and double-clicking fits
the bed. Below the preview are the job summary (paths, groups, extent, draw
and travel length, estimated time) and any warnings, such as parts of the
design outside the bed or text elements that were ignored.

## Export tab

The settings correspond to the fields of `PlotSettings` (see
[SVG to G-code](./gcode-export.md)). Changes are applied 150 ms after the last
edit and saved on the Pi.

| Group | Setting | Meaning |
| --- | --- | --- |
| Piezo | Output | Preset for the controller output that drives the dispenser |
| | On, Off | G-code that starts and stops dispensing |
| | Dwell after on, after off | Pause after switching, before moving |
| Motion | Draw feed | Speed while dispensing (mm/min) |
| | Travel with G0 rapids | Travel at the machine's maximum rate |
| | Travel feed | Travel speed when G0 rapids are off |
| Placement | Scaling | *Physical SVG size* or *Fit to bed* |
| | Align | Physical mode: place the page corner or the design's bounding box at the offset |
| | Scale | Physical mode: size multiplier |
| | Margin | Fit mode: border kept free around the design |
| | Bed width, height | Usable travel |
| | Offset X, Y | Shift from the work origin |
| | Flip Y | Mirror Y so the plot matches the SVG |
| Paths | Group by | Layer, colour, or a single group |
| | Plot | Groups included in the job |
| | Pause (M0) between groups | Hold after each group until Resume |
| | Optimise path order | Reorder paths to shorten travel |
| | Curve tolerance | Maximum deviation of flattened curves |
| | Home ($H) at start | Run the homing cycle first |

**Export G-code…** downloads the job, which can also be sent with
`microplotter-gcode send`.

## Machine tab

**Connection.** *Board* selects GRBL (serial) or Duet 3 (network). For GRBL,
*Port* lists the Pi's serial ports; `/dev/grbl` always refers to the Arduino
and `sim` to a simulated machine. GRBL uses 115200 baud by default. *State*
shows the controller state (Idle, Run, Hold, Jog, Alarm, …) and the readout
shows the work position.

**Job.** *Run job* asks for confirmation and starts the job from the work
origin. *Pause* decelerates and holds; *Resume* continues, including after an
`M0` between groups; *Stop* ends the job and switches the dispenser off. The
progress bar counts G-code lines acknowledged by the board.

**Jog.** Each arrow moves the head one step; the diagonals move both axes.
The step is set with the presets (0.01, 0.1, 1, 10 mm) or typed; *Feed* sets
the jog speed. The centre button cancels a jog in progress. GRBL rejects jogs
beyond the machine's travel when soft limits are enabled (`$20=1`).

**Machine.** *Unlock ($X)* clears an alarm without homing. *Home ($H)* runs
the homing cycle (requires `$22=1`). *Set XY zero here* makes the current
position X0 Y0. *Go to XY zero* moves there. *Soft reset* stops all motion
immediately and switches the dispenser off.

**Console.** Sends one G-code line or `$` command, for example `$$` to list
GRBL's settings. Replies appear in the log.

Buttons are enabled according to the state: commands require a connected,
idle machine; Stop, Pause, Resume and Soft reset are available whenever
connected.

## Camera dock

The source list contains the cameras attached to the Pi (the camera on the
CSI connector and USB cameras), a test pattern, and *Network stream (URL)* for
any Motion-JPEG stream, which the browser opens directly. **Start** and
**Stop** control the live view; the refresh button rescans cameras. The
crosshair marks the image centre. **Snapshot…** downloads the current frame.

The Pi has one shared camera, so choosing a source changes it for every
viewer. Capture stops a few seconds after the last viewer stops, when the dock
is hidden, or while the browser tab is in the background.

## Log and status bar

The log lists messages from the Pi (connections, commands, replies from the
board including explanations of GRBL error codes, job results) and from the
browser. The status bar shows the latest message, whether the browser can
reach the Pi, and the software version.
