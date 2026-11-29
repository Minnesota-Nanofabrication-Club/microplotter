"""Main window of the desktop app: menus, toolbar, status bar, docks and the central widget."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt, Slot
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QStyle,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
)

from clientSide import config
from clientSide.ui.camera_panel import CameraPanel
from clientSide.ui.central import CentralWidget
from clientSide.ui.help_dialog import HelpDialog
from clientSide.ui.jog_pad import ARROWS, SHORTCUTS, STOP_SHORTCUT


class MainWindow(QMainWindow):
    """The desktop app's main window; restores its geometry and dock layout from the last session."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(config.APP_DISPLAY_NAME)
        self.resize(1360, 860)

        self._help: HelpDialog | None = None
        self._central = CentralWidget(self)
        self.setCentralWidget(self._central)

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_statusbar()
        self._build_log_dock()
        self._build_camera_dock()
        self._restore_geometry()

        self._central.status_message.connect(self.show_status)

    def _build_actions(self) -> None:
        """Create the menu and toolbar actions with their shortcuts."""
        self.action_open = QAction("&Open SVG…", self)
        self.action_open.setShortcut(QKeySequence.StandardKey.Open)
        self.action_open.setStatusTip("Open an SVG design")
        self.action_open.triggered.connect(self.open_file)

        self.action_export = QAction("&Export G-code…", self)
        self.action_export.setShortcut(QKeySequence("Ctrl+E"))
        self.action_export.setStatusTip("Write the design as GRBL G-code")
        self.action_export.triggered.connect(self._central.export_gcode)

        self.action_fit = QAction("&Fit preview", self)
        self.action_fit.setShortcut(QKeySequence("Ctrl+0"))
        self.action_fit.setStatusTip("Zoom the preview to show the whole bed")
        self.action_fit.triggered.connect(self._central.preview.fit)

        style = self.style()
        self.action_open.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.action_export.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.action_fit.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_TitleBarMaxButton))

        self.action_quit = QAction("&Quit", self)
        self.action_quit.setShortcut(QKeySequence.StandardKey.Quit)
        self.action_quit.triggered.connect(self.close)

        machine = self._central.machine_panel
        self.jog_actions: list[QAction] = []
        for _label, dx, dy, _row, _col, name in ARROWS:
            if (dx, dy) not in SHORTCUTS:
                continue
            action = QAction(f"Jog {name}", self)
            action.setShortcut(QKeySequence(SHORTCUTS[dx, dy]))
            action.setStatusTip(f"Move the head one jog step in {name}")
            action.triggered.connect(lambda _=False, dx=dx, dy=dy: machine.jog(dx, dy))
            self.jog_actions.append(action)
        self.action_jog_stop = QAction("Cancel jog", self)
        self.action_jog_stop.setShortcut(QKeySequence(STOP_SHORTCUT))
        self.action_jog_stop.setStatusTip("Stop a jog move that is still running")
        self.action_jog_stop.triggered.connect(machine.jog_cancel)

        self.action_guide = QAction("&User guide", self)
        self.action_guide.setShortcut(QKeySequence.StandardKey.HelpContents)
        self.action_guide.setStatusTip("How to use the microplotter app")
        self.action_guide.triggered.connect(lambda: self.show_help("quick"))

        self.action_shortcuts = QAction("&Keyboard shortcuts", self)
        self.action_shortcuts.triggered.connect(lambda: self.show_help("keys"))

        self.action_about = QAction("&About", self)
        self.action_about.triggered.connect(self.show_about)

        # Toolbar buttons show their tooltip; include the shortcut there.
        for action in (self.action_open, self.action_export, self.action_fit):
            action.setToolTip(f"{action.statusTip()} ({action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)})")

    def _build_menus(self) -> None:
        """Create the File, View, Machine and Help menus."""
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.action_open)
        file_menu.addAction(self.action_export)
        file_menu.addSeparator()
        file_menu.addAction(self.action_quit)

        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(self.action_fit)
        view_menu.addSeparator()
        self._view_menu = view_menu  # dock toggles are appended here

        machine_menu = self.menuBar().addMenu("&Machine")
        machine_menu.addActions(self.jog_actions)
        machine_menu.addAction(self.action_jog_stop)

        help_menu = self.menuBar().addMenu("&Help")
        help_menu.addAction(self.action_guide)
        help_menu.addAction(self.action_shortcuts)
        help_menu.addSeparator()
        help_menu.addAction(self.action_about)

    def _build_toolbar(self) -> None:
        """Create the toolbar."""
        toolbar = self.addToolBar("Main")
        toolbar.setObjectName("main_toolbar")  # required for state save/restore
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(18, 18))
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toolbar.addAction(self.action_open)
        toolbar.addAction(self.action_export)
        toolbar.addSeparator()
        toolbar.addAction(self.action_fit)

    def _build_statusbar(self) -> None:
        """Create the status bar with the version label."""
        self._status_label = QLabel("Ready")
        self.statusBar().addWidget(self._status_label, 1)
        self.statusBar().addPermanentWidget(QLabel(f"v{config.app_version()}"))

    def _build_log_dock(self) -> None:
        """Create the Log dock."""
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setObjectName("log")
        self.log.setMaximumBlockCount(5000)

        dock = QDockWidget("Log", self)
        dock.setObjectName("log_dock")
        dock.setWidget(self.log)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        self._view_menu.addAction(dock.toggleViewAction())

    def _build_camera_dock(self) -> None:
        """Create the Camera dock; hiding it releases the camera."""
        self.camera = CameraPanel()
        self.camera.status_message.connect(self.show_status)

        dock = QDockWidget("Camera", self)
        dock.setObjectName("camera_dock")
        dock.setWidget(self.camera)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self._view_menu.addAction(dock.toggleViewAction())
        # Release the device while the view is hidden or closed.
        dock.visibilityChanged.connect(lambda visible: visible or self.camera.stop())

    @Slot(str)
    def show_status(self, message: str) -> None:
        """Show a message in the status bar and append it to the log."""
        self._status_label.setText(message)
        self.log.appendPlainText(message)

    @Slot()
    def open_file(self) -> None:
        """Ask for an SVG and load it."""
        s = config.settings()
        start = s.value("files/last_dir", "", str)
        path, _ = QFileDialog.getOpenFileName(self, "Open SVG design", start, "SVG (*.svg);;All files (*)")
        if path:
            s.setValue("files/last_dir", str(Path(path).parent))
            self._central.load_svg(path)

    def show_help(self, section: str) -> None:
        """Open the user guide at a section."""
        if self._help is None:
            self._help = HelpDialog(self)
        self._help.show_section(section)

    @Slot()
    def show_about(self) -> None:
        """Show the About box."""
        QMessageBox.about(
            self,
            f"About {config.APP_DISPLAY_NAME}",
            f"<b>{config.APP_DISPLAY_NAME}</b> {config.app_version()}"
            "<p>SVG → GRBL G-code export and streaming for the nanofabClub microplotter.</p>"
            "<p>See Help › User guide (F1) for how to use it.</p>",
        )

    def _restore_geometry(self) -> None:
        """Restore the window and dock layout, or set first-run sizes."""
        s = config.settings()
        geometry = s.value("window/geometry", QByteArray())
        state = s.value("window/state", QByteArray())
        if isinstance(geometry, QByteArray) and not geometry.isEmpty():
            self.restoreGeometry(geometry)
        if isinstance(state, QByteArray) and not state.isEmpty():
            self.restoreState(state)
        else:  # first run: keep the log short and the camera a sensible width
            log_dock = self.findChild(QDockWidget, "log_dock")
            camera_dock = self.findChild(QDockWidget, "camera_dock")
            self.resizeDocks([log_dock], [140], Qt.Orientation.Vertical)
            self.resizeDocks([camera_dock], [380], Qt.Orientation.Horizontal)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Save the layout and stop background work."""
        s = config.settings()
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("window/state", self.saveState())
        self.camera.shutdown()
        self._central.shutdown()
        super().closeEvent(event)
