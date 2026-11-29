"""The loaded design, its plot settings, and the G-code job built from them.

The settings and the last uploaded SVG are saved in the data directory so they
survive restarts and deployments.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from clientSide.gcode import PlotJob, PlotSettings, SvgDocument, build_job, flatten_tolerance, parse_svg

SETTINGS_FILE = "settings.json"
DESIGN_FILE = "design.svg"
DESIGN_META_FILE = "design.json"
MAX_CACHED_DOCUMENTS = 4


class Design:
    """The current SVG design and job, shared by all clients.

    ``revision`` increases on every change so clients can tell when to
    reload the job.
    """

    def __init__(self, data_dir: Path, default_profile: Path | None = None) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.default_profile = default_profile
        self.name: str | None = None
        self.svg: str | None = None
        self.settings = self._load_settings()
        self.job: PlotJob | None = None
        self.error: str | None = None
        self.groups: list[str] = []
        self.revision = 0
        self._documents: dict[float, SvgDocument] = {}
        self._lock = threading.Lock()
        self._restore_design()

    def load(self, name: str, svg: str) -> None:
        """Replace the design with SVG text. Raises ``ValueError`` if it cannot be parsed."""
        document = parse_svg(svg, self.settings.tolerance)
        with self._lock:
            self.name, self.svg = name, svg
            self._documents = {self.settings.tolerance: document}
            self.settings.include = []
            self._rebuild()
        (self.data_dir / DESIGN_FILE).write_text(svg, encoding="utf-8")
        (self.data_dir / DESIGN_META_FILE).write_text(json.dumps({"name": name}))

    def update_settings(self, changes: dict[str, Any]) -> None:
        """Apply changed :class:`PlotSettings` fields. Raises ``ValueError`` for invalid values."""
        settings = PlotSettings.from_dict({**self.settings.to_dict(), **changes})
        with self._lock:
            if settings.group_by != self.settings.group_by:
                settings.include = []
            self.settings = settings
            self._rebuild()
        (self.data_dir / SETTINGS_FILE).write_text(json.dumps(self.settings.to_dict(), indent=2))

    def to_dict(self) -> dict[str, Any]:
        """The design, settings and job as JSON-ready data, including toolpaths for the preview.

        Toolpaths are flat ``[x0, y0, x1, y1, …]`` lists in machine millimetres.
        """
        data: dict[str, Any] = {
            "revision": self.revision,
            "name": self.name,
            "settings": self.settings.to_dict(),
            "groups": self.groups,
            "error": self.error,
            "job": None,
        }
        job = self.job
        if job is not None:
            data["job"] = {
                "summary": job.summary(),
                "warnings": job.warnings,
                "bounds": job.bounds,
                "lines": len(job.gcode),
                "groups": job.groups,
                "toolpaths": [
                    {"group": tp.group, "color": tp.color, "points": [round(v, 4) for p in tp.points for v in p]}
                    for tp in job.toolpaths
                ],
            }
        return data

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

    def _restore_design(self) -> None:
        """Reload the design saved by the previous run, if any."""
        try:
            name = json.loads((self.data_dir / DESIGN_META_FILE).read_text())["name"]
            svg = (self.data_dir / DESIGN_FILE).read_text(encoding="utf-8")
            self.load(name, svg)
        except (OSError, ValueError, KeyError):
            pass

    def _document(self, tolerance: float) -> SvgDocument:
        """The SVG parsed at a flattening tolerance, cached for a few tolerances."""
        if tolerance not in self._documents:
            if len(self._documents) >= MAX_CACHED_DOCUMENTS:
                self._documents.clear()
            self._documents[tolerance] = parse_svg(self.svg, tolerance)
        return self._documents[tolerance]

    def _rebuild(self) -> None:
        """Rebuild the job from the SVG and settings. Must be called with the lock held."""
        self.revision += 1
        self.job, self.error = None, None
        if self.svg is None:
            self.groups = []
            return
        try:
            document = self._document(self.settings.tolerance)
            finer = flatten_tolerance(document, self.settings)
            if finer < self.settings.tolerance:
                document = self._document(finer)
            self.groups = document.group_keys(self.settings.group_by)
            include = [g for g in self.settings.include if g in self.groups]
            self.settings.include = [] if set(include) == set(self.groups) else include
            self.job = build_job(document, self.settings, source=self.name or "")
        except ValueError as exc:
            self.error = str(exc)
