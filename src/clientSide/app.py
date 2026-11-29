"""Qt desktop application: QApplication setup and the ``microplotter`` entry point.

The desktop app needs the ``desktop`` extra (PySide6). It provides the same
export and machine control as the web interface, for use on a computer
connected directly to the GRBL board.
"""

from __future__ import annotations

import signal
import sys
from collections.abc import Sequence

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from clientSide import config
from clientSide.ui.main_window import MainWindow


def create_app(argv: Sequence[str] | None = None) -> QApplication:
    """Build the QApplication with the identity QSettings and dialogs rely on."""
    app = QApplication(list(argv if argv is not None else sys.argv))
    app.setOrganizationName(config.ORG_NAME)
    app.setOrganizationDomain(config.ORG_DOMAIN)
    app.setApplicationName(config.APP_NAME)
    app.setApplicationDisplayName(config.APP_DISPLAY_NAME)
    app.setApplicationVersion(config.app_version())
    # Fusion renders the same on every platform, so the stylesheet and the
    # palette below look identical on Linux, Windows and macOS.
    app.setStyle("Fusion")
    app.setPalette(_dark_palette())
    app.setStyleSheet(_load_stylesheet())
    return app


def _dark_palette() -> QPalette:
    """Palette matching style.qss, for the parts stylesheets don't reach."""
    role, group = QPalette.ColorRole, QPalette.ColorGroup
    p = QPalette()
    for r, c in (
        (role.Window, "#16191e"),
        (role.WindowText, "#e3e6eb"),
        (role.Base, "#272c35"),
        (role.AlternateBase, "#1e2229"),
        (role.Text, "#e3e6eb"),
        (role.Button, "#272c35"),
        (role.ButtonText, "#e3e6eb"),
        (role.BrightText, "#ffffff"),
        (role.Highlight, "#2f6fdb"),
        (role.HighlightedText, "#ffffff"),
        (role.ToolTipBase, "#272c35"),
        (role.ToolTipText, "#e3e6eb"),
        (role.PlaceholderText, "#6b7380"),
        (role.Link, "#58a6ff"),
        (role.Mid, "#4a5260"),
        (role.Dark, "#12151a"),
        (role.Light, "#343a45"),
    ):
        p.setColor(r, QColor(c))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(group.Disabled, r, QColor("#59606c"))
    return p


def _load_stylesheet() -> str:
    """The application stylesheet from ``resources/style.qss``."""
    from importlib.resources import files

    qss = files("clientSide.resources").joinpath("style.qss")
    return qss.read_text(encoding="utf-8") if qss.is_file() else ""


def _install_sigint_handler(app: QApplication) -> None:
    """Let Ctrl+C in the launching terminal quit the GUI."""
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    # Qt's event loop blocks Python signal delivery; a periodic no-op timer
    # hands control back to the interpreter often enough to notice SIGINT.
    timer = QTimer(app)
    timer.timeout.connect(lambda: None)
    timer.start(200)


def run(argv: Sequence[str] | None = None) -> int:
    """Show the main window and run the event loop; returns the exit code."""
    app = create_app(argv)
    _install_sigint_handler(app)

    window = MainWindow()
    window.show()

    return app.exec()
