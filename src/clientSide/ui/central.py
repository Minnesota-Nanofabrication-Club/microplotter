"""Central widget of the desktop app: the toolpath preview beside the Export and Machine tabs."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from clientSide import config
from clientSide.gcode import PlotJob, PlotSettings, SvgDocument, build_job, flatten_tolerance, load_svg
from clientSide.ui.export_panel import ExportPanel
from clientSide.ui.machine_panel import MachinePanel
from clientSide.ui.preview import PreviewView


def _saved_settings() -> PlotSettings:
    """Plot settings saved by the previous session, or the defaults."""
    raw = config.settings().value("plot/settings", "", str)
    try:
        return PlotSettings.from_dict(json.loads(raw)) if raw else PlotSettings()
    except (ValueError, TypeError):
        return PlotSettings()  # stale or corrupt: fall back to defaults


class CentralWidget(QWidget):
    """Holds the loaded design and builds the job from it; ``status_message`` reports to the status bar."""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._svg_path: Path | None = None
        self._docs: dict[float, SvgDocument] = {}  # parsed SVG per flattening tolerance
        self._job: PlotJob | None = None

        self._heading = QLabel("Microplotter")
        self._heading.setObjectName("heading")
        self._file_label = QLabel("No design loaded")
        self._file_label.setObjectName("file_chip")
        self._file_label.setProperty("empty", True)
        self._summary = QLabel()
        self._summary.setObjectName("summary")
        self._summary.setWordWrap(True)
        self._summary.hide()
        self._warnings = QLabel()
        self._warnings.setObjectName("warnings")
        self._warnings.setWordWrap(True)
        self._warnings.hide()

        self.preview = PreviewView()

        settings = _saved_settings()
        self.export_panel = ExportPanel(settings)
        self.export_panel.settings_changed.connect(self._settings_changed)
        self.export_button = QPushButton("Export G-code…")
        self.export_button.setObjectName("primary")
        self.export_button.setToolTip("Save the design as a G-code file (Ctrl+E)")
        self.export_button.clicked.connect(self.export_gcode)
        export_page = QWidget()
        export_layout = QVBoxLayout(export_page)
        export_layout.setContentsMargins(0, 0, 0, 8)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(self.export_panel)
        export_layout.addWidget(scroll, 1)
        button_row = QHBoxLayout()
        button_row.setContentsMargins(10, 0, 10, 0)
        button_row.addWidget(self.export_button)
        export_layout.addLayout(button_row)

        self.machine_panel = MachinePanel()
        self.machine_panel.status_message.connect(self.status_message)
        self.machine_panel.position_changed.connect(self.preview.set_tool_position)
        self.machine_panel.run_requested.connect(self.run_on_machine)
        machine_scroll = QScrollArea(widgetResizable=True)
        machine_scroll.setWidget(self.machine_panel)

        tabs = QTabWidget()
        tabs.addTab(export_page, "Export")
        tabs.addTab(machine_scroll, "Machine")
        tabs.setTabToolTip(0, "How the SVG is turned into G-code")
        tabs.setTabToolTip(1, "Connect to the plotter, move the head and run jobs")
        tabs.setMinimumWidth(360)
        tabs.setDocumentMode(False)

        card = QFrame()
        card.setObjectName("preview_card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(12, 10, 12, 10)
        card_layout.setSpacing(8)
        header = QHBoxLayout()
        header.addWidget(self._heading)
        header.addStretch(1)
        header.addWidget(self._file_label, 0, Qt.AlignmentFlag.AlignVCenter)
        card_layout.addLayout(header)
        card_layout.addWidget(self.preview, 1)
        card_layout.addWidget(self._summary)
        card_layout.addWidget(self._warnings)

        splitter = QSplitter()
        splitter.setHandleWidth(10)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(card)
        splitter.addWidget(tabs)
        splitter.setStretchFactor(0, 1)
        splitter.setSizes([760, 380])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(splitter)

        self.preview.set_bed(settings.bed_width, settings.bed_height)
        self._update_actions()

    def load_svg(self, path: str | Path) -> None:
        """Load an SVG file and show its job."""
        path = Path(path)
        try:
            doc = load_svg(path, self.export_panel.settings().tolerance)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Cannot open design", f"{path.name}: {exc}")
            return
        self._svg_path = path
        self._docs = {self.export_panel.settings().tolerance: doc}
        self._file_label.setText(path.name)
        self._file_label.setToolTip(str(path))
        self._file_label.setProperty("empty", False)
        self._file_label.style().unpolish(self._file_label)
        self._file_label.style().polish(self._file_label)
        self.status_message.emit(f"Opened {path}")
        self._rebuild(refit=True)

    def _doc_for(self, settings: PlotSettings) -> SvgDocument:
        """The design parsed finely enough for the current scale."""
        doc = self._docs.get(settings.tolerance) or self._load_cached(settings.tolerance)
        tolerance = flatten_tolerance(doc, settings)
        if tolerance < settings.tolerance:
            doc = self._docs.get(tolerance) or self._load_cached(tolerance)
        return doc

    def _load_cached(self, tolerance: float) -> SvgDocument:
        """Parse the design at a tolerance, keeping a few results."""
        assert self._svg_path is not None
        if len(self._docs) > 4:
            self._docs.clear()
        doc = self._docs[tolerance] = load_svg(self._svg_path, tolerance)
        return doc

    @Slot(object)
    def _settings_changed(self, settings: PlotSettings) -> None:
        """Save the settings and rebuild the job."""
        config.settings().setValue("plot/settings", json.dumps(settings.to_dict()))
        self.preview.set_bed(settings.bed_width, settings.bed_height)
        self._rebuild()

    def _rebuild(self, refit: bool = False) -> None:
        """Rebuild the job and update the preview, summary and warnings."""
        if self._svg_path is None:
            return
        settings = self.export_panel.settings()
        try:
            settings.validate()
            doc = self._doc_for(settings)
            self.export_panel.set_groups(doc.group_keys(settings.group_by))
            settings = self.export_panel.settings()  # picks up the group checklist
            self._job = build_job(doc, settings, source=self._svg_path.name)
        except (OSError, ValueError) as exc:
            self._job = None
            self._summary.setText(f"Cannot build job: {exc}")
            self._summary.show()
            self._warnings.hide()
            self.preview.set_job(None)
            self._update_actions()
            return
        self._summary.setText(self._job.summary())
        self._summary.show()
        if self._job.warnings:
            self._warnings.setText("⚠  " + "\n⚠  ".join(self._job.warnings))
            self._warnings.show()
        else:
            self._warnings.hide()
        self.preview.set_job(self._job, refit=refit)
        self._update_actions()

    def _update_actions(self) -> None:
        """Enable Export only when there is something to export."""
        has_job = self._job is not None and bool(self._job.toolpaths)
        self.export_button.setEnabled(has_job)

    @Slot()
    def export_gcode(self) -> None:
        """Ask for a file name and write the G-code."""
        if self._job is None or self._svg_path is None:
            self.status_message.emit("Open an SVG design first")
            return
        suggested = str(self._svg_path.with_suffix(".gcode"))
        path, _ = QFileDialog.getSaveFileName(self, "Export G-code", suggested, "G-code (*.gcode *.nc *.gc);;All files (*)")
        if not path:
            return
        try:
            self._job.write(path)
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        self.status_message.emit(f"Exported {path} — {self._job.summary()}")

    @Slot()
    def run_on_machine(self) -> None:
        """Confirm, then send the job to the machine."""
        job = self._job
        if job is None or not job.toolpaths:
            self.status_message.emit("Open an SVG design first")
            return
        if not self.machine_panel.can_run:
            self.status_message.emit("Connect to the machine first")
            return
        text = f"Plot {self._svg_path.name if self._svg_path else 'design'}?\n\n{job.summary()}"
        if job.warnings:
            text += "\n\nWarnings:\n• " + "\n• ".join(job.warnings)
        text += "\n\nThe job starts from the current work zero (X0 Y0)."
        answer = QMessageBox.question(self, "Run job", text)
        if answer == QMessageBox.StandardButton.Yes:
            self.machine_panel.run_job(job.gcode)

    def shutdown(self) -> None:
        """Stop background work before the window closes."""
        self.machine_panel.shutdown()
