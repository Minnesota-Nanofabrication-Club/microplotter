"""The loaded program, where it came from, and the plot settings.

The G-code program is the central object: the preview, the editor, the
download and the job all use it. A program is either opened directly from a
G-code file, or generated from an SVG design with the plot settings; a
generated program can then be edited by hand, and regenerated from the SVG.

The settings, the program and its source are saved in the data directory so
they survive restarts and deployments.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from clientSide.gcode import PlotSettings, SvgDocument, build_job, flatten_tolerance, parse_svg
from clientSide.gcode.program import Program, parse_program

SETTINGS_FILE = "settings.json"
META_FILE = "design.json"
SVG_FILE = "design.svg"
PROGRAM_FILE = "program.gcode"
MAX_CACHED_DOCUMENTS = 4
GCODE_SUFFIXES = {".gcode", ".gc", ".g", ".nc", ".ngc", ".tap", ".txt"}


def is_svg(name: str, text: str) -> bool:
    """True if a file looks like SVG, by name or by content."""
    if Path(name).suffix.lower() == ".svg":
        return True
    if Path(name).suffix.lower() in GCODE_SUFFIXES:
        return False
    head = text.lstrip()[:500].lower()
    return head.startswith("<") and "<svg" in head


class Design:
    """The current program and its source, shared by all clients.

    ``source`` is ``"svg"``, ``"gcode"`` or None. ``edited`` is true when a
    generated program was changed by hand. ``revision`` increases on every
    change so clients know when to reload.
    """

    def __init__(self, data_dir: Path, default_profile: Path | None = None) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.default_profile = default_profile
        self.name: str | None = None
        self.source: str | None = None
        self.svg: str | None = None
        self.program = ""
        self.edited = False
        self.settings = self._load_settings()
        self.parsed: Program = parse_program("")
        self.groups: list[str] = []
        self.colors: dict[str, str] = {}
        self.svg_warnings: list[str] = []
        self.error: str | None = None
        self.revision = 0
        self._documents: dict[float, SvgDocument] = {}
        self._lock = threading.Lock()
        self._restore()

    @property
    def has_program(self) -> bool:
        """True when the program contains motion."""
        return self.parsed.bounds is not None

    def lines(self) -> list[str]:
        """The program's lines, as sent to the machine."""
        return self.program.splitlines()

    def load(self, name: str, text: str) -> None:
        """Open a file: an SVG is converted with the current settings, anything else is taken as G-code.

        Raises ``ValueError`` if an SVG cannot be parsed or converted.
        """
        if is_svg(name, text):
            document = parse_svg(text, self.settings.tolerance)
            with self._lock:
                self.name, self.source, self.svg = name, "svg", text
                self._documents = {self.settings.tolerance: document}
                self.settings.include = []
                self._generate()
                if self.error:
                    raise ValueError(self.error)
        else:
            with self._lock:
                self.name, self.source, self.svg = name, "gcode", None
                self._documents = {}
                self.groups, self.colors, self.svg_warnings, self.error = [], {}, [], None
                self._set_program(text, edited=False)
        self._save()

    def set_program(self, text: str) -> None:
        """Replace the program text, e.g. after editing it."""
        with self._lock:
            if self.source is None:
                self.name, self.source = "untitled.gcode", "gcode"
            self._set_program(text, edited=self.source == "svg")
        self._save()

    def regenerate(self) -> None:
        """Rebuild the program from the SVG, discarding hand edits. Raises ``ValueError`` without an SVG."""
        if self.source != "svg":
            raise ValueError("the program was not generated from an SVG")
        with self._lock:
            self._generate()
        self._save()

    def update_settings(self, changes: dict[str, Any]) -> None:
        """Apply changed :class:`PlotSettings` fields; an SVG design is regenerated.

        Raises ``ValueError`` for invalid values.
        """
        settings = PlotSettings.from_dict({**self.settings.to_dict(), **changes})
        with self._lock:
            if settings.group_by != self.settings.group_by:
                settings.include = []
            self.settings = settings
            if self.source == "svg":
                self._generate()
            else:
                self.revision += 1
        (self.data_dir / SETTINGS_FILE).write_text(json.dumps(self.settings.to_dict(), indent=2))
        self._save()

    def to_dict(self) -> dict[str, Any]:
        """The design as JSON-ready data: source, settings, SVG groups and the parsed program.

        The program text itself is served separately (``GET /api/program``).
        """
        return {
            "revision": self.revision,
            "name": self.name,
            "source": self.source,
            "edited": self.edited,
            "settings": self.settings.to_dict(),
            "groups": self.groups,
            "colors": self.colors,
            "svg_warnings": self.svg_warnings,
            "error": self.error,
            "program": self.parsed.to_dict(),
        }

    def _set_program(self, text: str, *, edited: bool) -> None:
        """Store and parse program text. Must be called with the lock held."""
        self.program = text
        self.edited = edited
        self.parsed = parse_program(text)
        self.revision += 1

    def _generate(self) -> None:
        """Convert the SVG with the current settings. Must be called with the lock held."""
        self.error = None
        try:
            document = self._document(self.settings.tolerance)
            finer = flatten_tolerance(document, self.settings)
            if finer < self.settings.tolerance:
                document = self._document(finer)
            self.groups = document.group_keys(self.settings.group_by)
            include = [g for g in self.settings.include if g in self.groups]
            self.settings.include = [] if set(include) == set(self.groups) else include
            job = build_job(document, self.settings, source=self.name or "")
        except ValueError as exc:
            self.error = str(exc)
            self._set_program("", edited=False)
            return
        self.colors = {tp.group: tp.color for tp in job.toolpaths}
        self.svg_warnings = job.warnings
        self._set_program(job.text(), edited=False)

    def _document(self, tolerance: float) -> SvgDocument:
        """The SVG parsed at a flattening tolerance, cached for a few tolerances."""
        if tolerance not in self._documents:
            if len(self._documents) >= MAX_CACHED_DOCUMENTS:
                self._documents.clear()
            self._documents[tolerance] = parse_svg(self.svg, tolerance)
        return self._documents[tolerance]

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
        """Write the program and its source to the data directory."""
        meta = {"name": self.name, "source": self.source, "edited": self.edited}
        (self.data_dir / META_FILE).write_text(json.dumps(meta))
        (self.data_dir / PROGRAM_FILE).write_text(self.program, encoding="utf-8")
        svg_path = self.data_dir / SVG_FILE
        if self.svg is not None:
            svg_path.write_text(self.svg, encoding="utf-8")
        elif svg_path.exists():
            svg_path.unlink()

    def _restore(self) -> None:
        """Reload the program saved by the previous run, keeping hand edits."""
        try:
            meta = json.loads((self.data_dir / META_FILE).read_text())
            program = (self.data_dir / PROGRAM_FILE).read_text(encoding="utf-8")
        except (OSError, ValueError):
            return
        self.name, self.source = meta.get("name"), meta.get("source")
        if self.source == "svg":
            try:
                self.svg = (self.data_dir / SVG_FILE).read_text(encoding="utf-8")
                self._generate()
            except (OSError, ValueError):
                self.source = "gcode"
        if self.source == "gcode" or meta.get("edited"):
            self._set_program(program, edited=bool(meta.get("edited")))
