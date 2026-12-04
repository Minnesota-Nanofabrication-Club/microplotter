# Using the web interface

The interface is laid out like a desktop application. A menu bar and toolbar
run along the top. The centre shows the program as previews or as editable
G-code. To its right are the **Export**, **Machine**, **Piezo** and **Files**
tabs, then the **Camera** dock; the **Log** dock and the status bar are at the
bottom. Hovering over a control shows a description of it, and a short guide
is available under **Help › User guide** (F1).

All state lives on the Pi: the SVG, the program, the settings, the machine and
piezo connections, the camera and the stored files are shared by every browser
connected to it. Display preferences (dock sizes, previews shown, jog steps,
ports last used) are stored in each browser.

## SVG design and G-code program

The SVG design and the G-code program are held separately.

- **Open G-code** loads a G-code file (`.gcode`, `.nc`, `.ngc`, `.gc`, `.tap`,
  `.txt`) as the program, which is run as it is.
- **Open SVG** loads a design. It is converted to G-code at once when the
  program is empty or is an unedited conversion; otherwise the program is
  kept and the SVG can be converted when wanted.
- **Convert to G-code** converts the SVG with the Export settings and
  replaces the program, asking first if that would discard hand edits or an
  opened G-code file.

A converted program follows the Export settings while it is unedited. After
it is edited in the G-code tab, or when a G-code file is open, setting changes
do not overwrite it; the preview bar then shows *G-code is out of date* with a
**Convert** button.

## Typical session

1. **Load file** (toolbar, preview bar *Change file…*, or the Machine tab's
   Job box): an SVG or G-code file from a researcher's project folder on the
   microplotter, or from this computer.
2. In the preview, choose the **Stage** size and check the SVG and G-code
   previews side by side. Drag inside the dashed box to move the design and
   drag a corner handle to resize it, or set size and placement in the Export
   tab, or use **Fit SVG to stage**.
3. On the **Machine** tab, **Connect**; then **Home**, or **Unlock** on a
   machine without limit switches.
4. On the **Piezo** tab, **Connect**, set the frequency and amplitude, and test
   with **Pulse** in direct mode; select external mode and **On** for the job.
5. Jog the tip onto the substrate's alignment marker with the arrow keys
   (Page Up / Page Down for Z) and the camera crosshair. In **Alignment**,
   enter the start offset (where the design's X0 Y0 lies relative to the
   marker) and press **Zero from marker**. Set the Z zero with **Set zero Z**.
6. **Run job**.

## Menus and toolbar

| Menu | Entry | Shortcut | Action |
| --- | --- | --- | --- |
| File | Load file… | Ctrl+L | Load a file from a researcher folder on the microplotter or from this computer |
| File | Open G-code… | Ctrl+O | Open a G-code file from this computer as the program |
| File | Open SVG… | Ctrl+Shift+O | Open an SVG design from this computer |
| File | Convert SVG to G-code | | Convert the SVG, replacing the program |
| File | Download G-code | Ctrl+E | Save the program on this computer |
| File | Download SVG | | Save the SVG on this computer |
| File | Files on the microplotter… | | Show the Files tab |
| File | Load machine profile… | | Replace the Export settings with a profile from `profiles/` |
| View | Preview, G-code editor | Alt+1, Alt+2 | Switch the centre panel |
| View | Fit preview | Ctrl+0 | Zoom both previews to the stage and content |
| View | Camera, Log | | Show or hide the docks |
| Machine | Jog Y+, Y−, X−, X+ | ↑ ↓ ← → | Move one XY step |
| Machine | Jog Z+, Z− | Page Up, Page Down | Move one Z step |
| Machine | Cancel jog | Esc | Stop a jog that is still moving |
| Machine | Stop | | Stop the job, or reset the board when no job runs |
| Help | User guide, Keyboard shortcuts, About | F1 | |

The toolbar has **Open G-code**, **Open SVG**, **Convert to G-code**,
**Download G-code**, **Fit preview** and **Stop**. Jog keys send one step per
press; holding a key does not repeat. They are ignored while a text field or
the G-code editor has focus, or a dialog or menu is open.

## Preview tab

| Control | Action |
| --- | --- |
| Change file… | Load another file to preview (from the microplotter or this computer) |
| G-code, SVG toggles | Show the G-code preview, the SVG preview, or both side by side |
| Stage | Stage size: 100, 150, 200 or 300 mm square, or Custom (set in the Export tab) |
| Fit SVG to stage | Scale the SVG, keeping its proportions, until it fills the width or the height of the stage's active area (inside the margin), centred along the other side; the offset is cleared (Export › Scaling: Fit to the active area). If the program was edited or opened as G-code, asks before replacing it with the fitted conversion |
| Resize handles | Show the design's box with corner handles: drag inside to move the design, drag a corner to resize it (proportions kept). Sets Export › Scaling *Physical size*, Align *Design bounding box*, Scale and Offset; like Fit, asks before replacing an edited program |
| G-code is out of date, Convert | Shown when the SVG or settings changed after the program was converted |

The **G-code preview** draws the program in stage coordinates (mm), X right
and Y up: draw moves solid in their group's colour, travel moves dashed. The
**SVG preview** draws the original SVG, rendered by the browser, where the
conversion places it; its page outline is dashed blue. Both show the stage,
a grid, the +X (red) and +Y (green) axes at the work origin, and, while a
machine is connected, the head as a red circle. During a job, G-code moves
already sent are solid and the rest faded. The moves of the line last clicked
in the G-code editor are highlighted magenta, with a note at the top naming
the line; clicking the preview or loading another file clears it. A purple
cross-hair marks the alignment marker (work position −start offset) when a
start offset is set. Scrolling zooms, dragging empty space pans,
double-clicking fits. Below the centre panel are the program summary and the first warnings.

## G-code tab

A Monaco editor with G-code syntax colouring. Edits are applied 0.4 s after
typing stops; the previews, summary and warnings follow. Lines with problems
are underlined, with the message on hover: lines over GRBL's 79-character
limit, feed moves before any `F` word, and commands the preview does not draw.
The editor is read only while a job runs.

| Control | Action |
| --- | --- |
| Status text | Lines, lines sent to the machine (without blank and comment lines), warnings |
| Convert SVG again | Shown when an SVG is loaded and the program was edited, opened or is out of date |
| Save to files | Store the program in a researcher folder on the microplotter |
| Download | Save the program on this computer |

## Export tab

The settings convert the SVG to G-code (see [SVG to G-code](./gcode-export.md)
and [Units and coordinates](./units.md)). Changes are applied 150 ms after the
last edit and saved on the Pi. Without an SVG only the stage size can be
changed.

| Group | Setting | Meaning |
| --- | --- | --- |
| Machine | G-code for | GRBL 1.1 or Duet 3 (RepRapFirmware); sets the pause, dwell and homing commands |
| Piezo | Output | Preset for the controller output that switches the dispenser |
| | On, Off | G-code that starts and stops dispensing |
| | Dwell after on, after off | Pause after switching, before moving |
| Motion | Draw feed | Speed while dispensing (mm/min) |
| | Travel with G0 rapids | Travel at the machine's maximum rate |
| | Travel feed | Travel speed when G0 rapids are off |
| Placement | SVG units | As declared in the SVG, or 1 SVG unit = 1 mm |
| | Scaling | Physical size, or Fit to the active area |
| | Align | Physical size: page corner or the design's bounding box at the offset |
| | Scale | Physical size: size multiplier |
| | Margin | Fit: border kept free on every side |
| | Stage width, height | Stage size |
| | Offset X, Y | Shift from the work origin |
| | Flip Y | Mirror Y so the plot matches the SVG |
| Paths | Group by | Layer, colour, or a single group |
| | Plot | Groups included |
| | Pause (M0) between groups | Hold after each group until Resume |
| | Optimise path order | Merge and reorder paths to shorten travel |
| | Curve tolerance | Maximum deviation of simplified curves |
| | Home ($H) at start | Home first |

**Convert to G-code** at the bottom converts with these settings.

## Machine tab

| Group | Control | Action |
| --- | --- | --- |
| Connection | Board | GRBL (serial) or Duet 3 (network) |
| | Port, ↻ | Serial port and rescan; `/dev/grbl` is the Arduino, `sim` a simulated machine |
| | Baud | Serial speed, 115200 for GRBL 1.1 |
| | Host, Password | Duet address and password |
| | Connect / Disconnect | Open or close the connection |
| | State | Controller state: Idle, Run, Hold, Jog, Alarm, Door… |
| | X, Y, Z readout | Head position in work coordinates (mm) |
| Job | Program, Load file… | The program a job sends; load another file first |
| | Run job | Confirm, then send the program; it runs relative to the work origin |
| | Stop | Stop the job (decelerate, then reset) and switch the piezo off |
| | Pause, Resume | Feed hold; continue, also after a pause between groups |
| | Progress bar | Lines acknowledged by the board |
| Jog | Arrow pad, Z+, Z− | Move one step; ■ cancels a jog in progress |
| | XY step, presets, Z step, Feed | Step sizes and jog speed |
| Alignment | Start offset X, Y | Where the design's origin X0 Y0 lies relative to the alignment marker (mm); stored on the Pi. 0, 0 makes the marker the zero |
| | Zero from marker | With the tip on the marker: work zero = marker + offset (the tip's position becomes −offset) |
| | Go to marker | Move the tip back to the marker (work position −offset) to check the alignment |
| | Go to start | Move to the work zero, where the job starts |
| | Offset 0, 0 | Reset the start offset |
| Position | X, Y, Z, Move to | Move to a position in work coordinates; empty fields keep their axis |
| | Use current | Fill the fields with the current position |
| | Go to XY zero, Set XY zero here | Move to X0 Y0; make the current position X0 Y0 |
| | Set zero X, Y, Z, All | Make the current position zero on one axis or all |
| Machine | Unlock ($X), Home ($H), Soft reset | Clear an alarm; home; stop at once and switch the piezo off |
| Console | Command line, Send | Send one G-code line or `$` command; replies appear in the log |

Commands need a connected, idle machine; Stop, Pause, Resume and Soft reset
are available whenever connected. Jogs and Move to are sent as GRBL jog
commands, so soft limits apply and they can be cancelled.

## Piezo tab

The Piezo tab controls the Pico on the piezo amplifier board (see
[Piezo board](./piezo.md)).

| Group | Control | Action |
| --- | --- | --- |
| Connection | Port, ↻ | Serial port; `/dev/piezo` is the Pico, `sim` a simulated board |
| | Connect / Disconnect | Open the connection, or stop the output and close it |
| | Output | Off, On, Waiting for trigger (requested in external mode, trigger low), or Fault |
| Output | On, Off | Request output (in external mode: allow the trigger) / stop it |
| | Pulse, ms | One burst of 1–60000 ms |
| Waveform | Frequency | Sine frequency, 10 kHz to 1 MHz |
| | Amplitude | Percent of the DAC range; on and pulse need a non-zero amplitude |
| | Mode | Direct (software), Loopback (GP16 → J5) or External trigger (GRBL output or a switch); changing it stops the output |
| | Apply waveform | Send the frequency and amplitude |
| Console | Command line, Send | Send a firmware command, e.g. `status` |

A rejected command stops the output; the firmware's message appears in the
status bar.

## Files tab

Files stored on the microplotter, in one folder per researcher
(`/home/plotter/<name>`), with a sub-folder per project.

| Control | Action |
| --- | --- |
| Researcher, person icon | Choose a researcher folder; create a new one |
| ↑, folder path | Go up; click a folder in the path to go back to it |
| New folder | Create a project folder inside the folder shown |
| Upload from computer… | Copy files from this computer into the folder shown |
| Save G-code here…, Save SVG here… | Store the current program or SVG in the folder shown, under a chosen name |
| Refresh | Reload the list |
| Folder (row) | Click to open it; the bin deletes it when it is empty |
| Load (row) | Load a stored SVG as the design or G-code as the program |
| Download (row) | Save the file on this computer |
| Delete (row) | Delete the file from the microplotter, after confirmation |

Existing files are replaced only after confirmation.

## Camera dock

The source list contains the cameras attached to the Pi (CSI camera, USB
cameras), a test pattern, and *Network stream (URL)* for any Motion-JPEG
stream. **Start** and **Stop** control the live view; ↻ rescans cameras;
**Crosshair** marks the image centre; **Snapshot…** downloads the current frame.
One camera is shared by all viewers; capture stops a few seconds after the
last viewer stops, when the dock is hidden, or while the tab is in the background.

## Log and status bar

The log lists messages from the Pi (connections, commands, board replies with
explanations of GRBL error codes, job results, file operations) and from the
browser. The status bar shows the latest message, whether the browser can
reach the Pi, and the software version.
