"""The loaded SVG design, the G-code program, and the plot settings.

The SVG and the program are held separately:

* Opening a **G-code file** replaces the program.
* Opening an **SVG** loads the design. It is converted to G-code at once when
  the program is empty or is an unedited conversion; otherwise the program is
  kept and marked out of date until **Convert** is used.
* Changing a setting reconverts an unedited conversion; a program edited by
  hand or opened from a file is never overwritten without :meth:`convert`.

Everything is saved in the data directory so it survives restarts and deployments.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from clientSide.gcode import Conversion, PlotSettings, convert_svg, parse_program
from clientSide.gcode.program import Program

SETTINGS_FILE = "settings.json"
META_FILE = "design.json"
SVG_FILE = "design.svg"
PROGRAM_FILE = "program.gcode"
GCODE_SUFFIXES = {".gcode", ".gc", ".g", ".nc", ".ngc", ".tap", ".txt"}


def is_svg(name: str, text: str) -> bool:
    """True if a file looks like SVG, by name or by content."""
    suffix = Path(name).suffix.lower()
    if suffix == ".svg":
        return True
    if suffix in GCODE_SUFFIXES:
        return False
    head = text.lstrip()[:500].lower()
    return head.startswith("<") and "<svg" in head


class Design:
    """The SVG, the program and the settings shared by all clients.

    ``source`` says where the program came from: ``"svg"`` (converted),
    ``"gcode"`` (opened or written as G-code) or None (no program). ``edited``
    is true when a converted program was changed by hand. ``stale`` is true
    when the SVG or the settings changed after the program was converted.
    ``revision`` increases on every change so clients know when to reload.
    """

    def __init__(self, data_dir: Path, default_profile: Path | None = None) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.default_profile = default_profile
        self.settings = self._load_settings()
        self.svg: str | None = None
        self.svg_name: str | None = None
        self.svg_info: dict | None = None
        self.program = ""
        self.name: str | None = None
        self.source: str | None = None
        self.edited = False
        self.stale = False
        self.parsed: Program = parse_program("")
        self.revision = 0
        self._lock = threading.Lock()
        self._restore()

    @property
    def has_program(self) -> bool:
        """True when the program contains motion."""
        return self.parsed.bounds is not None

    @property
    def converted(self) -> bool:
        """True when the program is an unedited conversion of the SVG."""
        return self.source == "svg" and not self.edited

    def lines(self) -> list[str]:
        """The program's lines, as sent to the machine."""
        return self.program.splitlines()

    def open(self, name: str, text: str) -> None:
        """Open a file as an SVG design or a G-code program, by its name or content."""
        if is_svg(name, text):
            self.open_svg(name, text)
        else:
            self.open_gcode(name, text)

    def open_svg(self, name: str, text: str) -> None:
        """Load an SVG design. Raises ``ValueError`` if it cannot be converted."""
        conversion = convert_svg(text, self.settings.replace(include=[]), name)
        with self._lock:
            self.svg, self.svg_name = text, name
            self.settings.include = []
            if not self.program.strip() or self.converted:
                self._apply_conversion(conversion)
            else:
                self.svg_info = self._svg_info(conversion)
                self.stale = True
                self.revision += 1
        self._save()

    def open_gcode(self, name: str, text: str) -> None:
        """Replace the program with G-code text."""
        with self._lock:
            self.name, self.source = name, "gcode"
            self._set_program(text, edited=False)
            self.stale = False
        self._save()

    def set_program(self, text: str) -> None:
        """Replace the program text after editing it."""
        with self._lock:
            if self.source is None:
                self.name, self.source = "untitled.gcode", "gcode"
            self._set_program(text, edited=self.source == "svg")
        self._save()

    def convert(self) -> None:
        """Convert the SVG with the current settings, replacing the program. Raises ``ValueError`` without an SVG."""
        if self.svg is None:
            raise ValueError("no SVG design is loaded")
        conversion = convert_svg(self.svg, self.settings, self.svg_name or "")
        with self._lock:
            self._apply_conversion(conversion)
        self._save()

    def update_settings(self, changes: dict[str, Any]) -> None:
        """Apply changed :class:`PlotSettings` fields. Raises ``ValueError`` for invalid values."""
        settings = PlotSettings.from_dict({**self.settings.to_dict(), **changes})
        if settings.group_by != self.settings.group_by:
            settings.include = []
        conversion = convert_svg(self.svg, settings, self.svg_name or "") if self.svg is not None else None
        with self._lock:
            self.settings = settings
            if conversion is not None and self.converted:
                self._apply_conversion(conversion)
            else:
                if conversion is not None:
                    self.svg_info = self._svg_info(conversion)
                    self.stale = self.source is not None
                self.revision += 1
        (self.data_dir / SETTINGS_FILE).write_text(json.dumps(self.settings.to_dict(), indent=2))
        self._save()

    def svg_for_preview(self) -> str | None:
        """The SVG with its root ``width``/``height`` set to its page size in pixels.

        Browsers then draw it at the size vpype measured, so the placement
        transform positions it exactly on the stage.
        """
        if self.svg is None or not self.svg_info or not self.svg_info["placement"]["page"]:
            return self.svg
        width, height = self.svg_info["placement"]["page"]
        root = re.search(r"<svg\b[^>]*>", self.svg, re.IGNORECASE | re.DOTALL)
        if not root:
            return self.svg
        tag = re.sub(r"""\s(width|height)\s*=\s*("[^"]*"|'[^']*')""", "", root.group(0))
        tag = tag[:4] + f' width="{width:.4f}px" height="{height:.4f}px"' + tag[4:]
        return self.svg[:root.start()] + tag + self.svg[root.end():]

    def to_dict(self) -> dict[str, Any]:
        """The design as JSON-ready data; the program and SVG texts are served separately."""
        return {
            "revision": self.revision,
            "name": self.name,
            "source": self.source,
            "edited": self.edited,
            "stale": self.stale,
            "settings": self.settings.to_dict(),
            "svg": self.svg_info if self.svg is not None else None,
            "program": self.parsed.to_dict(),
        }

    def _apply_conversion(self, conversion: Conversion) -> None:
        """Use a conversion as the program. Must be called with the lock held."""
        self.svg_info = self._svg_info(conversion)
        self.name = Path(self.svg_name or "design").with_suffix(".gcode").name
        self.source = "svg"
        self.stale = False
        self._set_program(conversion.text(), edited=False)

    def _svg_info(self, conversion: Conversion) -> dict:
        """What the web interface needs to show the SVG and its groups."""
        return {
            "name": self.svg_name,
            "groups": conversion.groups,
            "colors": conversion.colors,
            "warnings": conversion.warnings,
            "placement": conversion.placement.to_dict(),
        }

    def _set_program(self, text: str, *, edited: bool) -> None:
        """Store and parse program text. Must be called with the lock held."""
        self.program = text
        self.edited = edited
        self.parsed = parse_program(text)
        self.revision += 1

    def _load_settings(self) -> PlotSettings:
        """Saved settings, else the default profile, else the built-in defaults."""
        try:
            return PlotSettings.from_dict(json.loads((self.data_dir / SETTINGS_FILE).read_text()))
        except (OSError, ValueError, TypeError):
            pass
        if self.default_profile and self.default_profile.is_file():
            try:
                return PlotSettings.from_toml(self.default_profile)
            except (OSError, ValueError):
                pass
        return PlotSettings()

    def _save(self) -> None:
        """Write the program, the SVG and their state to the data directory."""
        meta = {"name": self.name, "source": self.source, "edited": self.edited, "stale": self.stale,
                "svg_name": self.svg_name}
        (self.data_dir / META_FILE).write_text(json.dumps(meta))
        (self.data_dir / PROGRAM_FILE).write_text(self.program, encoding="utf-8")
        svg_path = self.data_dir / SVG_FILE
        if self.svg is not None:
            svg_path.write_text(self.svg, encoding="utf-8")
        elif svg_path.exists():
            svg_path.unlink()

    def _restore(self) -> None:
        """Reload the state saved by the previous run."""
        try:
            meta = json.loads((self.data_dir / META_FILE).read_text())
            program = (self.data_dir / PROGRAM_FILE).read_text(encoding="utf-8")
        except (OSError, ValueError):
            return
        self.name, self.source = meta.get("name"), meta.get("source")
        self.edited, self.stale = bool(meta.get("edited")), bool(meta.get("stale"))
        self.svg_name = meta.get("svg_name")
        try:
            self.svg = (self.data_dir / SVG_FILE).read_text(encoding="utf-8")
            self.svg_info = self._svg_info(convert_svg(self.svg, self.settings, self.svg_name or ""))
        except (OSError, ValueError):
            self.svg = None
        self._set_program(program, edited=self.edited)

