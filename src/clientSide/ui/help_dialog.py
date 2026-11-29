"""Help › User guide of the desktop app."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout, QWidget

from clientSide import config

GUIDE = """
<h2>Microplotter user guide</h2>
<p>Hover over any button or field to see a short tooltip about it.</p>

<h3 id="quick">Quick start</h3>
<ol>
<li><b>File › Open SVG…</b> (Ctrl+O) and choose your design. The preview shows
the toolpaths on the bed.</li>
<li>On the <b>Export</b> tab, set the size and placement. The preview updates
as you change the settings.</li>
<li>On the <b>Machine</b> tab, choose the serial port and click
<b>Connect</b>.</li>
<li>Click <b>Home</b>, or <b>Unlock</b> if the machine has no limit switches.</li>
<li>Use the arrow pad (and the camera) to move the head to where the design
should start, then click <b>Set XY zero here</b>.</li>
<li>Click <b>Run job</b>.</li>
</ol>

<h3 id="preview">Preview</h3>
<p>Shows the design in machine coordinates (mm), with X to the right and Y up.
The short red and green lines are the +X and +Y axes at the work origin (X0
Y0). Each group (layer or colour) is drawn in its own colour; dashed grey lines
are travel moves. Scroll to zoom and drag to pan. While connected, a red circle
shows where the head is.</p>

<h3 id="export">Export tab</h3>
<ul>
<li><b>Piezo</b>: the G-code that switches the dispenser on and off, and how
long to wait after each.</li>
<li><b>Motion</b>: speed while dispensing (draw feed) and between paths
(travel).</li>
<li><b>Placement</b>: <i>Physical SVG size</i> plots at the size set in the
SVG; <i>Fit to bed</i> scales the design to fill the bed, minus the margin.
The offset shifts the design from the work origin.</li>
<li><b>Paths</b>: split the design by layer or colour, untick groups to skip
them, and optionally pause between groups (M0), e.g. to change ink.</li>
<li><b>Export G-code…</b> (Ctrl+E) saves a <code>.gcode</code> file that can
also be sent with the <code>microplotter-gcode send</code> command.</li>
</ul>

<h3 id="machine">Machine tab</h3>
<ul>
<li><b>Connection</b>: GRBL normally runs at 115200 baud. <i>State</i> and
<i>Position</i> update while connected.</li>
<li><b>Home ($H)</b> finds the limit switches. After a reset or an error GRBL
may show <i>Alarm</i>: home again, or use <b>Unlock ($X)</b> if you know
where the head is.</li>
<li><b>Set XY zero here</b> makes the current head position X0 Y0. Jobs are
plotted relative to this point.</li>
<li><b>Soft reset</b> stops all motion immediately and turns the piezo
off.</li>
</ul>

<h3 id="jog">Moving the head (jog pad)</h3>
<p>Each arrow moves the head one <b>step</b> in that direction; the diagonal
arrows move in X and Y together. Choose the step with the preset buttons
(0.01, 0.1, 1 or 10 mm) or type a value. <b>Feed</b> sets how fast jog moves
are.</p>
<p>The square <b>■</b> in the middle cancels a jog that is still moving.
Moves outside the machine's travel are refused by GRBL if soft limits are
enabled ($20=1).</p>
<p>Tip: start with a large step to get close, then switch to 0.1 or 0.01 mm
while watching the camera crosshair.</p>

<h3 id="job">Running a job</h3>
<p><b>Run job</b> asks for confirmation, then streams the design to the
machine. <b>Pause</b> decelerates and holds; <b>Resume</b> continues (also
after an M0 pause between groups). <b>Stop</b> ends the job and turns the
piezo off. The progress bar counts G-code lines confirmed by GRBL.</p>

<h3 id="camera">Camera</h3>
<p>Open with <b>View › Camera</b>. Choose a camera plugged into the computer,
or <i>Network stream (URL)</i> for a video stream from the plotter, then click
<b>Start</b>. The crosshair marks the centre of the image; <b>Snapshot…</b>
saves the current frame. The camera is released when you click Stop or hide
the panel.</p>

<h3 id="console">Console and log</h3>
<p>The console on the Machine tab sends any G-code line or <code>$</code>
command, e.g. <code>$$</code> to list GRBL's settings. Everything the app and
GRBL report appears in the <b>Log</b> panel (View › Log), including what GRBL
error codes mean.</p>

<h3 id="keys">Keyboard shortcuts</h3>
<table cellpadding="3">
<tr><td><b>Ctrl+O</b></td><td>Open SVG</td></tr>
<tr><td><b>Ctrl+E</b></td><td>Export G-code</td></tr>
<tr><td><b>Ctrl+←/→/↑/↓</b></td><td>Jog X−/X+/Y+/Y− by one step</td></tr>
<tr><td><b>Esc</b></td><td>Cancel the current jog</td></tr>
<tr><td><b>F1</b></td><td>This guide</td></tr>
<tr><td><b>Ctrl+Q</b></td><td>Quit</td></tr>
</table>
<p>Jog shortcuts don't fire while you are typing in a text field.</p>
"""


class HelpDialog(QDialog):
    """The user guide in a scrollable window."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_DISPLAY_NAME} — User guide")
        self.resize(620, 680)

        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        self.browser.setHtml(GUIDE)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)

        layout = QVBoxLayout(self)
        layout.addWidget(self.browser)
        layout.addWidget(buttons)

    def show_section(self, anchor: str) -> None:
        """Show the guide scrolled to the section with id ``anchor``."""
        self.show()
        self.raise_()
        self.activateWindow()
        self.browser.scrollToAnchor(anchor)
