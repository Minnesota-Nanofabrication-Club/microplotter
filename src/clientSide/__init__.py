"""microplotter — SVG → G-code, machine control, web UI and Qt desktop app.

Importing the package is cheap and Qt-free; the desktop app is only loaded by
:func:`main`, so the Raspberry Pi can run the web server without PySide6.
"""

__all__ = ["main"]


def main() -> None:
    """Desktop-app console script (needs the ``desktop`` extra: PySide6)."""
    from clientSide.app import run

    raise SystemExit(run())
