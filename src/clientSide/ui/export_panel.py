"""Export tab of the desktop app: the :class:`PlotSettings` form and the layer/colour checklist."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from clientSide.gcode import PlotSettings

# Presets for the piezo output; the free-text fields stay editable.
PIEZO_PRESETS = {
    "Spindle enable (M3/M5)": ("M3 S1000", "M5"),
    "Flood coolant (M8/M9)": ("M8", "M9"),
    "Mist coolant (M7/M9)": ("M7", "M9"),
    "Custom": None,
}


def _spin(lo: float, hi: float, value: float, step: float = 1.0, decimals: int = 3, suffix: str = "") -> QDoubleSpinBox:
    """A spin box with range, step, decimals and unit suffix that reports changes when editing finishes."""
    box = QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setDecimals(decimals)
    box.setSingleStep(step)
    box.setValue(value)
    if suffix:
        box.setSuffix(f" {suffix}")
    box.setKeyboardTracking(False)  # only emit when editing finishes
    return box


class ExportPanel(QWidget):
    """Emits ``settings_changed`` (debounced) whenever any field changes."""

    settings_changed = Signal(object)  # PlotSettings

    def __init__(self, settings: PlotSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._groups: list[str] = []
        self._debounce = QTimer(self, singleShot=True, interval=150)
        self._debounce.timeout.connect(lambda: self.settings_changed.emit(self.settings()))

        s = settings
        self.piezo_preset = QComboBox()
        self.piezo_preset.addItems(PIEZO_PRESETS)
        self.tool_on = QLineEdit(s.tool_on)
        self.tool_off = QLineEdit(s.tool_off)
        self.on_dwell = _spin(0, 10, s.tool_on_dwell, 0.05, 3, "s")
        self.off_dwell = _spin(0, 10, s.tool_off_dwell, 0.05, 3, "s")
        self._sync_preset()
        self.piezo_preset.currentTextChanged.connect(self._apply_preset)

        piezo = QFormLayout()
        piezo.addRow("Output", self.piezo_preset)
        piezo.addRow("On", self.tool_on)
        piezo.addRow("Off", self.tool_off)
        piezo.addRow("Dwell after on", self.on_dwell)
        piezo.addRow("Dwell after off", self.off_dwell)

        self.feed = _spin(1, 20000, s.feed_rate, 10, 1, "mm/min")
        self.rapid = QCheckBox("Travel with G0 rapids")
        self.rapid.setChecked(s.travel_rate is None)
        self.travel = _spin(1, 20000, s.travel_rate or 1000, 50, 1, "mm/min")
        self.travel.setEnabled(s.travel_rate is not None)
        self.rapid.toggled.connect(lambda on: self.travel.setEnabled(not on))

        motion = QFormLayout()
        motion.addRow("Draw feed", self.feed)
        motion.addRow(self.rapid)
        motion.addRow("Travel feed", self.travel)

        self.mode = QComboBox()
        self.mode.addItem("Physical SVG size", "physical")
        self.mode.addItem("Fit to bed", "fit")
        self.mode.setCurrentIndex(self.mode.findData(s.scale_mode))
        self.align = QComboBox()
        self.align.addItem("Page corner", "page")
        self.align.addItem("Design bounding box", "bbox")
        self.align.setCurrentIndex(self.align.findData(s.align))
        self.scale = _spin(0.001, 1000, s.scale, 0.1, 4)
        self.margin = _spin(0, 1000, s.margin, 0.5, 3, "mm")
        self.bed_w = _spin(1, 2000, s.bed_width, 1, 2, "mm")
        self.bed_h = _spin(1, 2000, s.bed_height, 1, 2, "mm")
        self.off_x = _spin(-2000, 2000, s.offset_x, 0.5, 3, "mm")
        self.off_y = _spin(-2000, 2000, s.offset_y, 0.5, 3, "mm")
        self.flip = QCheckBox("Flip Y (SVG down → machine up)")
        self.flip.setChecked(s.flip_y)
        self.mode.currentIndexChanged.connect(self._update_mode_fields)

        place = QFormLayout()
        place.addRow("Scaling", self.mode)
        place.addRow("Align", self.align)
        place.addRow("Scale", self.scale)
        place.addRow("Margin", self.margin)
        place.addRow("Bed width", self.bed_w)
        place.addRow("Bed height", self.bed_h)
        place.addRow("Offset X", self.off_x)
        place.addRow("Offset Y", self.off_y)
        place.addRow(self.flip)

        self.group_by = QComboBox()
        self.group_by.addItem("Layer", "layer")
        self.group_by.addItem("Colour", "color")
        self.group_by.addItem("Single group", "none")
        self.group_by.setCurrentIndex(self.group_by.findData(s.group_by))
        self.pause = QCheckBox("Pause (M0) between groups")
        self.pause.setChecked(s.pause_between_groups)
        self.optimize = QCheckBox("Optimise path order")
        self.optimize.setChecked(s.optimize)
        self.tolerance = _spin(0.0001, 1, s.tolerance, 0.005, 4, "mm")
        self.home = QCheckBox("Home ($H) at start")
        self.home.setChecked(s.home_first)
        self.group_list = QListWidget()
        self.group_list.setMaximumHeight(120)
        self._include = list(s.include)

        paths = QFormLayout()
        paths.addRow("Group by", self.group_by)
        paths.addRow("Plot", self.group_list)
        paths.addRow(self.pause)
        paths.addRow(self.optimize)
        paths.addRow("Curve tolerance", self.tolerance)
        paths.addRow(self.home)

        for widget, tip in (
            (self.piezo_preset, "Which CNC-shield output drives the piezo dispenser"),
            (self.tool_on, "G-code that starts dispensing"),
            (self.tool_off, "G-code that stops dispensing"),
            (self.on_dwell, "Wait after switching on, so the droplet stream starts before moving"),
            (self.off_dwell, "Wait after switching off, before travelling"),
            (self.feed, "Speed while dispensing"),
            (self.rapid, "Travel between paths at GRBL's maximum rate ($110/$111)"),
            (self.travel, "Speed for travel moves when not using G0 rapids"),
            (self.mode, "Plot at the SVG's real size, or scale it to fill the bed"),
            (self.align, "Place the SVG page corner, or the design's bounding box, at the offset"),
            (self.scale, "Size multiplier in physical mode (1 = true size)"),
            (self.margin, "Empty border kept around the design in fit mode"),
            (self.bed_w, "Usable travel in X"),
            (self.bed_h, "Usable travel in Y"),
            (self.off_x, "Shift the design in X from the work origin"),
            (self.off_y, "Shift the design in Y from the work origin"),
            (self.flip, "SVG's Y axis points down; flip it so the plot isn't mirrored"),
            (self.group_by, "Split the design into groups by SVG layer or stroke colour"),
            (self.group_list, "Untick groups to leave them out of the job"),
            (self.pause, "Stop with M0 after each group, e.g. to change ink; press Resume to continue"),
            (self.optimize, "Reorder paths to reduce travel time"),
            (self.tolerance, "How closely curves are approximated by lines; smaller is smoother but longer"),
            (self.home, "Run the homing cycle before plotting"),
        ):
            widget.setToolTip(tip)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 10)
        for title, form in (("Piezo", piezo), ("Motion", motion), ("Placement", place), ("Paths", paths)):
            box = QGroupBox(title)
            box.setLayout(form)
            layout.addWidget(box)
        layout.addStretch(1)

        self._update_mode_fields()
        for w in self.findChildren(QDoubleSpinBox):
            w.valueChanged.connect(self._changed)
        for w in self.findChildren(QComboBox):
            w.currentIndexChanged.connect(self._changed)
        for w in self.findChildren(QCheckBox):
            w.toggled.connect(self._changed)
        for w in (self.tool_on, self.tool_off):
            w.editingFinished.connect(self._changed)
            w.textEdited.connect(self._sync_preset)
        self.group_list.itemChanged.connect(self._changed)

    def settings(self) -> PlotSettings:
        """The settings shown in the form."""
        checked = [
            self.group_list.item(i).text()
            for i in range(self.group_list.count())
            if self.group_list.item(i).checkState() == Qt.CheckState.Checked
        ]
        include = [] if len(checked) == self.group_list.count() else checked
        return PlotSettings(
            feed_rate=self.feed.value(),
            travel_rate=None if self.rapid.isChecked() else self.travel.value(),
            tool_on=self.tool_on.text().strip(),
            tool_off=self.tool_off.text().strip(),
            tool_on_dwell=self.on_dwell.value(),
            tool_off_dwell=self.off_dwell.value(),
            scale_mode=self.mode.currentData(),
            scale=self.scale.value(),
            align=self.align.currentData(),
            bed_width=self.bed_w.value(),
            bed_height=self.bed_h.value(),
            margin=self.margin.value(),
            offset_x=self.off_x.value(),
            offset_y=self.off_y.value(),
            flip_y=self.flip.isChecked(),
            tolerance=self.tolerance.value(),
            group_by=self.group_by.currentData(),
            include=include,
            pause_between_groups=self.pause.isChecked(),
            optimize=self.optimize.isChecked(),
            home_first=self.home.isChecked(),
        )

    def set_groups(self, groups: list[str]) -> None:
        """Populate the checklist; previously unchecked groups stay unchecked."""
        previous = {
            self.group_list.item(i).text(): self.group_list.item(i).checkState()
            for i in range(self.group_list.count())
        }
        self.group_list.blockSignals(True)
        self.group_list.clear()
        for name in groups:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            if name in previous:
                state = previous[name]
            elif self._include:
                state = Qt.CheckState.Checked if name in self._include else Qt.CheckState.Unchecked
            else:
                state = Qt.CheckState.Checked
            item.setCheckState(state)
            self.group_list.addItem(item)
        self._include = []  # only applies to the first population
        self.group_list.blockSignals(False)

    @Slot()
    def _changed(self) -> None:
        """Restart the debounce timer."""
        self._debounce.start()

    @Slot()
    def _update_mode_fields(self) -> None:
        """Enable the fields that apply to the chosen scaling mode."""
        fit = self.mode.currentData() == "fit"
        self.align.setEnabled(not fit)
        self.scale.setEnabled(not fit)
        self.margin.setEnabled(fit)

    @Slot(str)
    def _apply_preset(self, name: str) -> None:
        """Fill the on/off commands from a piezo preset."""
        commands = PIEZO_PRESETS.get(name)
        if commands is None:
            return
        self.tool_on.setText(commands[0])
        self.tool_off.setText(commands[1])
        self._changed()

    @Slot()
    def _sync_preset(self) -> None:
        """Select the preset matching the typed commands, or Custom."""
        current = (self.tool_on.text().strip(), self.tool_off.text().strip())
        name = next((k for k, v in PIEZO_PRESETS.items() if v == current), "Custom")
        self.piezo_preset.blockSignals(True)
        self.piezo_preset.setCurrentText(name)
        self.piezo_preset.blockSignals(False)
