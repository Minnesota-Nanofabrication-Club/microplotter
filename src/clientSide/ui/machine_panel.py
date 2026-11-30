"""Machine tab of the desktop app: GRBL connection, jog pad, console and job controls."""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from clientSide import config
from backend.machine.grbl_protocol import GrblStatus, list_ports
from clientSide.ui.jog_pad import JogPad
from clientSide.workers import MachineWorker

BAUD_RATES = ["115200", "250000", "57600", "38400", "9600"]


class MachinePanel(QWidget):
    """Controls for one GRBL connection, run by a :class:`MachineWorker` on its own thread.

    Signals: ``status_message`` for the status bar, ``position_changed`` with the
    work position (None when unknown), and ``run_requested`` when Run job is clicked.
    """

    status_message = Signal(str)
    position_changed = Signal(object, object)  # work X, Y (None when unknown)
    run_requested = Signal()  # the central widget supplies the job

    # Emitted to run worker slots on the worker thread (queued connections).
    _open = Signal(str, int)
    _close = Signal()
    _command = Signal(str)
    _run = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._connected = False
        self._busy = False
        self._running = False

        self._thread = QThread(self)
        self._worker = MachineWorker()
        self._worker.moveToThread(self._thread)
        self._thread.finished.connect(self._worker.deleteLater)
        self._open.connect(self._worker.open_port)
        self._close.connect(self._worker.close_port)
        self._command.connect(self._worker.send_command)
        self._run.connect(self._worker.run_job)
        self._worker.connected.connect(self._on_connected)
        self._worker.disconnected.connect(self._on_disconnected)
        self._worker.status.connect(self._on_status)
        self._worker.message.connect(lambda m: self.status_message.emit(f"GRBL: {m}"))
        self._worker.failed.connect(lambda m: self.status_message.emit(f"Error: {m}"))
        self._worker.busy.connect(self._on_busy)
        self._worker.progress.connect(self._on_progress)
        self._worker.job_started.connect(self._on_job_started)
        self._worker.job_finished.connect(self._on_job_finished)
        self._thread.start()

        self.port = QComboBox(editable=True)
        self.refresh_btn = QPushButton("↻")
        self.refresh_btn.setToolTip("Rescan serial ports")
        self.refresh_btn.clicked.connect(self.refresh_ports)
        self.baud = QComboBox(editable=True)
        self.baud.addItems(BAUD_RATES)
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setObjectName("primary")
        self.connect_btn.clicked.connect(self._toggle_connection)
        self.state_label = QLabel()
        self.state_label.setObjectName("state_badge")
        self._set_state("Disconnected")

        self.x_value = QLabel("—")
        self.y_value = QLabel("—")
        dro = QFrame()
        dro.setObjectName("dro")
        dro_grid = QGridLayout(dro)
        dro_grid.setContentsMargins(12, 8, 12, 8)
        dro_grid.setHorizontalSpacing(10)
        for col, (axis, value) in enumerate((("X", self.x_value), ("Y", self.y_value))):
            name = QLabel(axis)
            name.setObjectName("dro_axis")
            value.setObjectName("dro_value")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            dro_grid.addWidget(name, 0, 2 * col)
            dro_grid.addWidget(value, 0, 2 * col + 1)
            dro_grid.setColumnStretch(2 * col + 1, 1)
        self.dro = dro

        port_row = QHBoxLayout()
        port_row.addWidget(self.port, 1)
        port_row.addWidget(self.refresh_btn)
        state_row = QHBoxLayout()
        state_row.addWidget(self.state_label)
        state_row.addStretch(1)
        conn = QFormLayout()
        conn.addRow("Port", port_row)
        conn.addRow("Baud", self.baud)
        conn.addRow(self.connect_btn)
        conn.addRow("State", state_row)
        conn.addRow(dro)

        self.unlock_btn = QPushButton("Unlock ($X)")
        self.home_btn = QPushButton("Home ($H)")
        self.zero_btn = QPushButton("Set XY zero here")
        self.origin_btn = QPushButton("Go to XY zero")
        self.reset_btn = QPushButton("Soft reset")
        self.reset_btn.setObjectName("danger")
        self.unlock_btn.clicked.connect(lambda: self._command.emit("$X"))
        self.home_btn.clicked.connect(lambda: self._command.emit("$H"))
        self.zero_btn.clicked.connect(lambda: self._command.emit("G10 L20 P1 X0 Y0"))
        self.origin_btn.clicked.connect(lambda: self._command.emit("G90 G0 X0 Y0"))
        self.reset_btn.clicked.connect(self._worker.soft_reset)
        self.port.setToolTip("Serial port of the Arduino running GRBL (e.g. /dev/ttyUSB0 or COM3)")
        self.baud.setToolTip("Serial speed; GRBL 1.1 uses 115200 by default")
        self.connect_btn.setToolTip("Open or close the serial connection to GRBL")
        self.state_label.setToolTip("GRBL machine state (Idle, Run, Hold, Jog, Alarm…)")
        self.dro.setToolTip("Head position in work coordinates (mm)")
        self.unlock_btn.setToolTip("Clear an alarm lock without homing. Only do this if you know where the head is.")
        self.home_btn.setToolTip("Run the homing cycle to find the limit switches (needs homing enabled, $22=1)")
        self.zero_btn.setToolTip("Make the current head position the work origin X0 Y0; jobs start from here")
        self.origin_btn.setToolTip("Move the head to the work origin X0 Y0")
        self.reset_btn.setToolTip("Soft reset GRBL: stops motion immediately and turns the piezo off")
        cmds = QGridLayout()
        for i, b in enumerate((self.unlock_btn, self.home_btn, self.zero_btn, self.origin_btn, self.reset_btn)):
            cmds.addWidget(b, i // 2, i % 2)

        self.jog_pad = JogPad()
        self.jog_pad.jog_requested.connect(self._jog)
        self.jog_pad.stop_requested.connect(self.jog_cancel)
        jog = QVBoxLayout()
        jog.addWidget(self.jog_pad)

        self.console = QLineEdit(placeholderText="G-code or $ command, Enter to send")
        self.console.returnPressed.connect(self._send_console)

        self.run_btn = QPushButton("▶  Run job")
        self.run_btn.setObjectName("run")
        self.pause_btn = QPushButton("❚❚  Pause")
        self.resume_btn = QPushButton("⏵  Resume")
        self.stop_btn = QPushButton("■  Stop")
        self.stop_btn.setObjectName("stop")
        self.run_btn.clicked.connect(self.run_requested)
        self.pause_btn.clicked.connect(self._worker.feed_hold)
        self.resume_btn.clicked.connect(self._worker.resume)
        self.stop_btn.clicked.connect(self._worker.stop)
        self.run_btn.setToolTip("Send the current design to the machine (starts from the work origin)")
        self.pause_btn.setToolTip("Feed hold: decelerate and pause the running job")
        self.resume_btn.setToolTip("Continue after a pause or an M0 stop between groups")
        self.stop_btn.setToolTip("Stop the job and switch the piezo off")
        self.console.setToolTip("Send a raw G-code line or $ command, e.g. $$ to list GRBL settings")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        job_btns = QGridLayout()
        for i, b in enumerate((self.run_btn, self.stop_btn, self.pause_btn, self.resume_btn)):
            job_btns.addWidget(b, i // 2, i % 2)
        job = QVBoxLayout()
        job.addLayout(job_btns)
        job.addWidget(self.progress)
        hint = QLabel("Resume also continues after an M0 pause between groups.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        job.addWidget(hint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 10)
        for title, inner in (("Connection", conn), ("Job", job), ("Jog", jog), ("Machine", cmds)):
            box = QGroupBox(title)
            box.setLayout(inner)
            layout.addWidget(box)
        console_box = QGroupBox("Console")
        QVBoxLayout(console_box).addWidget(self.console)
        layout.addWidget(console_box)
        layout.addStretch(1)

        s = config.settings()
        self.refresh_ports()
        saved_port = s.value("machine/port", "", str)
        if saved_port:
            self.port.setCurrentText(saved_port)
        self.baud.setCurrentText(s.value("machine/baud", "115200", str))
        self._update_enabled()

    def jog(self, dx: int, dy: int) -> None:
        """Jog one step in direction (dx, dy); used by the keyboard shortcuts."""
        if not self.can_run:
            self.status_message.emit("Connect to the machine first" if not self._connected else "Machine is busy")
            return
        self.jog_pad.jog(dx, dy)

    @Slot()
    def jog_cancel(self) -> None:
        """Cancel a running jog."""
        self._worker.jog_cancel()

    def run_job(self, lines: list[str]) -> None:
        """Stream G-code lines to the machine."""
        self._run.emit(lines)

    @property
    def can_run(self) -> bool:
        """True when connected and not busy."""
        return self._connected and not self._busy

    def shutdown(self) -> None:
        """Stop any job, disconnect and end the worker thread."""
        if self._running:
            self._worker.stop()
        self._close.emit()
        self._thread.quit()
        self._thread.wait(5000)

    @Slot()
    def refresh_ports(self) -> None:
        """Rescan the serial ports."""
        current = self.port.currentText()
        self.port.clear()
        for device, desc in list_ports():
            self.port.addItem(device)
            self.port.setItemData(self.port.count() - 1, desc, Qt.ItemDataRole.ToolTipRole)
        if current:
            self.port.setCurrentText(current)

    @Slot()
    def _toggle_connection(self) -> None:
        """Connect to, or disconnect from, the selected port."""
        if self._connected:
            self._close.emit()
            return
        port = self.port.currentText().strip()
        if not port:
            self.status_message.emit("Choose a serial port first")
            return
        try:
            baud = int(self.baud.currentText())
        except ValueError:
            self.status_message.emit("Baud rate must be a number")
            return
        s = config.settings()
        s.setValue("machine/port", port)
        s.setValue("machine/baud", str(baud))
        self._set_state("Connecting…")
        self.status_message.emit(f"Connecting to {port} @ {baud}…")
        self._open.emit(port, baud)

    @Slot(str)
    def _on_connected(self, banner: str) -> None:
        """Worker connected."""
        self._connected = True
        self.connect_btn.setText("Disconnect")
        self.status_message.emit(f"Connected: {banner}")
        self._update_enabled()

    @Slot()
    def _on_disconnected(self) -> None:
        """Worker disconnected."""
        self._connected = False
        self.connect_btn.setText("Connect")
        self._set_state("Disconnected")
        self.x_value.setText("—")
        self.y_value.setText("—")
        self.position_changed.emit(None, None)
        self.status_message.emit("Disconnected")
        self._update_enabled()

    @Slot(object)
    def _on_status(self, st: GrblStatus) -> None:
        """Show a status report in the state badge and position readout."""
        self._set_state(st.state)
        pos = st.wpos or st.mpos
        if pos and len(pos) >= 2:
            self.x_value.setText(f"{pos[0]:.3f}")
            self.y_value.setText(f"{pos[1]:.3f}")
            self.position_changed.emit(pos[0], pos[1])

    @Slot(bool)
    def _on_busy(self, busy: bool) -> None:
        """Track whether the worker is busy."""
        self._busy = busy
        self._update_enabled()

    @Slot(int, int)
    def _on_progress(self, done: int, total: int) -> None:
        """Update the job progress bar."""
        self.progress.setValue(round(100 * done / total) if total else 100)
        self.progress.setFormat(f"{done}/{total} lines  %p%")

    @Slot()
    def _on_job_started(self) -> None:
        """A job started."""
        self._running = True
        self.status_message.emit("Job started")
        self._update_enabled()

    @Slot(bool, str)
    def _on_job_finished(self, ok: bool, summary: str) -> None:
        """A job ended; report how."""
        self._running = False
        self.status_message.emit(summary)
        self._update_enabled()

    @Slot(float, float, float)
    def _jog(self, dx: float, dy: float, feed: float) -> None:
        """Send a relative jog move."""
        self._command.emit(f"$J=G91 G21 X{dx:.3f} Y{dy:.3f} F{feed:.0f}")

    @Slot()
    def _send_console(self) -> None:
        """Send the console line."""
        line = self.console.text().strip()
        if line:
            self.status_message.emit(f"> {line}")
            self._command.emit(line)
            self.console.clear()

    def _set_state(self, state: str) -> None:
        """Show GRBL's state word in the badge, coloured by the stylesheet."""
        self.state_label.setText(state)
        key = state.split(":")[0].lower()  # "Hold:0" -> "hold"
        if key == "connecting…":
            key = "busy"
        self.state_label.setProperty("state", key)
        self.state_label.style().unpolish(self.state_label)
        self.state_label.style().polish(self.state_label)

    def _update_enabled(self) -> None:
        """Enable controls according to the connection and busy state."""
        idle = self._connected and not self._busy
        for w in (self.unlock_btn, self.home_btn, self.zero_btn, self.origin_btn, self.console,
                  self.run_btn):
            w.setEnabled(idle)
        self.jog_pad.set_jog_enabled(idle)
        self.jog_pad.set_stop_enabled(self._connected and not self._running)
        self.reset_btn.setEnabled(self._connected)
        for w in (self.pause_btn, self.resume_btn, self.stop_btn):
            w.setEnabled(self._connected)
        self.connect_btn.setEnabled(not self._busy)
        self.port.setEnabled(not self._connected)
        self.baud.setEnabled(not self._connected)
