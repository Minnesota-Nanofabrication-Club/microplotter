"""Arrow pad for moving the head by hand: 8 directions, a stop button, step presets."""

from __future__ import annotations

from PySide6.QtCore import QSize, Signal, Slot
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from clientSide import config

STEP_PRESETS = (0.01, 0.1, 1.0, 10.0)  # mm

# (label, dx, dy, row, col, direction name) — +Y is up, matching the preview.
ARROWS = (
    ("↖", -1, 1, 0, 0, "X− Y+"),
    ("↑", 0, 1, 0, 1, "Y+"),
    ("↗", 1, 1, 0, 2, "X+ Y+"),
    ("←", -1, 0, 1, 0, "X−"),
    ("→", 1, 0, 1, 2, "X+"),
    ("↙", -1, -1, 2, 0, "X− Y−"),
    ("↓", 0, -1, 2, 1, "Y−"),
    ("↘", 1, -1, 2, 2, "X+ Y−"),
)

# Keyboard shortcuts for the four main directions (installed as menu actions
# by the main window so they work from any tab).
SHORTCUTS = {(0, 1): "Ctrl+Up", (0, -1): "Ctrl+Down", (-1, 0): "Ctrl+Left", (1, 0): "Ctrl+Right"}
STOP_SHORTCUT = "Esc"


def _spin(lo: float, hi: float, value: float, decimals: int, suffix: str) -> QDoubleSpinBox:
    """A spin box with range, decimals and unit suffix."""
    box = QDoubleSpinBox()
    box.setDecimals(decimals)
    box.setRange(lo, hi)
    box.setValue(value)
    box.setSuffix(f" {suffix}")
    return box


class JogPad(QWidget):
    """Emits ``jog_requested(dx_mm, dy_mm, feed)`` and ``stop_requested``."""

    jog_requested = Signal(float, float, float)
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        s = config.settings()

        grid = QGridLayout()
        grid.setSpacing(6)
        self.arrow_buttons: list[QPushButton] = []
        for label, dx, dy, row, col, name in ARROWS:
            b = self._pad_button(label)
            tip = f"Move {name} by one step"
            if (dx, dy) in SHORTCUTS:
                tip += f"  ({SHORTCUTS[dx, dy]})"
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, dx=dx, dy=dy: self.jog(dx, dy))
            grid.addWidget(b, row, col)
            self.arrow_buttons.append(b)
        self.stop_btn = self._pad_button("■")
        self.stop_btn.setObjectName("jog_stop")
        self.stop_btn.setToolTip(f"Cancel the current jog move  ({STOP_SHORTCUT})")
        self.stop_btn.clicked.connect(self.stop_requested)
        grid.addWidget(self.stop_btn, 1, 1)

        self.step = _spin(0.001, 100, s.value("jog/step", 1.0, float), 3, "mm")
        self.step.setToolTip("Distance moved per arrow click")
        self._presets: list[QPushButton] = []
        presets = QHBoxLayout()
        presets.setSpacing(2)
        for mm in STEP_PRESETS:
            b = QPushButton(f"{mm:g}")
            b.setObjectName("step_preset")
            b.setCheckable(True)
            b.setMinimumWidth(48)
            b.setToolTip(f"Step {mm:g} mm per click")
            b.clicked.connect(lambda _=False, mm=mm: self._pick_step(mm))
            self._presets.append(b)
            presets.addWidget(b)
        self.step.valueChanged.connect(self._step_changed)
        self._step_changed(self.step.value())

        self.feed = _spin(1, 10000, s.value("jog/feed", 500.0, float), 0, "mm/min")
        self.feed.setToolTip("Speed of jog moves")
        self.feed.valueChanged.connect(lambda v: config.settings().setValue("jog/feed", v))

        form = QFormLayout()
        form.addRow("Step", self.step)
        form.addRow("", presets)
        form.addRow("Feed", self.feed)

        pad_row = QHBoxLayout()
        pad_row.addStretch(1)
        pad_row.addLayout(grid)
        pad_row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(pad_row)
        layout.addLayout(form)

    @staticmethod
    def _pad_button(label: str) -> QPushButton:
        """A square arrow button."""
        b = QPushButton(label)
        b.setObjectName("jog")
        b.setFixedSize(QSize(52, 52))
        return b

    def jog(self, dx: int, dy: int) -> None:
        """Request a move of one step in direction (dx, dy), each −1, 0 or 1."""
        step = self.step.value()
        self.jog_requested.emit(dx * step, dy * step, self.feed.value())

    def set_jog_enabled(self, enabled: bool) -> None:
        """Enable or disable the arrow buttons."""
        for b in self.arrow_buttons:
            b.setEnabled(enabled)

    def set_stop_enabled(self, enabled: bool) -> None:
        """Enable or disable the jog-cancel button."""
        self.stop_btn.setEnabled(enabled)

    def _pick_step(self, mm: float) -> None:
        """Use a preset step size."""
        self.step.setValue(mm)
        self._step_changed(mm)  # re-check the button even if the value didn't change

    @Slot(float)
    def _step_changed(self, value: float) -> None:
        """Remember the step and highlight the matching preset."""
        config.settings().setValue("jog/step", value)
        for b in self._presets:
            b.setChecked(abs(float(b.text()) - value) < 1e-9)
