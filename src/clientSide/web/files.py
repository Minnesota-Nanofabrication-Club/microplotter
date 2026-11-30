"""Files stored on the microplotter, one folder per researcher.

Each researcher has a folder ``<root>/<name>``; the root is ``$MICROPLOTTER_FILES``
or the service user's home directory, so on the Pi the folders are
``/home/plotter/<name>``. A folder counts as a researcher folder only if it
contains the marker file ``.microplotter-files``, which :meth:`Library.add_user`
creates; other folders in the root (such as ``microplotter`` or ``.ssh``) are
never listed or touched.

Names are restricted to letters, digits and ``. _ - ( )`` plus spaces in file
names, and every path is checked to stay inside its folder.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

MARKER = ".microplotter-files"
USER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
FILE_NAME = re.compile(r"^[A-Za-z0-9_(][A-Za-z0-9 ._()-]{0,119}$")
MAX_FILE_BYTES = 20 * 1024 * 1024


class FileError(ValueError):
    """An invalid name, a missing file or folder, or a file that already exists."""


def default_root() -> Path:
    """``$MICROPLOTTER_FILES``, or the home directory of the user running the service."""
    return Path(os.environ.get("MICROPLOTTER_FILES", Path.home()))


def file_kind(name: str) -> str:
    """``svg``, ``gcode`` or ``other``, from the file extension."""
    suffix = Path(name).suffix.lower()
    if suffix == ".svg":
        return "svg"
    if suffix in {".gcode", ".gc", ".g", ".nc", ".ngc", ".tap", ".txt"}:
        return "gcode"
    return "other"


class Library:
    """The researcher folders under ``root``."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or default_root()

    def users(self) -> list[str]:
        """Names of the researcher folders, sorted case-insensitively."""
        if not self.root.is_dir():
            return []
        return sorted((p.name for p in self.root.iterdir() if (p / MARKER).is_file()), key=str.lower)

    def add_user(self, name: str) -> None:
        """Create a researcher folder. Raises :class:`FileError` for invalid or taken names."""
        if not USER_NAME.match(name):
            raise FileError("names use letters, digits, '.', '_' and '-', up to 32 characters")
        folder = self.root / name
        if (folder / MARKER).is_file():
            return
        if folder.exists():
            raise FileError(f"{folder} already exists and is not a researcher folder")
        folder.mkdir(parents=True)
        (folder / MARKER).write_text("Files of this researcher, managed by the microplotter web interface.\n")

    def files(self, user: str) -> list[dict]:
        """The files in a researcher folder: name, size in bytes, modification time (ISO 8601) and kind."""
        folder = self._folder(user)
        entries = []
        for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            if path.is_file() and not path.name.startswith("."):
                stat = path.stat()
                entries.append({
                    "name": path.name,
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                    "kind": file_kind(path.name),
                })
        return entries

    def read(self, user: str, name: str) -> bytes:
        """A file's contents."""
        path = self._path(user, name)
        if not path.is_file():
            raise FileError(f"{user} has no file named {name}")
        return path.read_bytes()

    def write(self, user: str, name: str, data: bytes, *, overwrite: bool = False) -> None:
        """Store a file; an existing file is replaced only with ``overwrite``."""
        if len(data) > MAX_FILE_BYTES:
            raise FileError("file too large (20 MB maximum)")
        path = self._path(user, name)
        if path.exists() and not overwrite:
            raise FileError(f"{name} already exists")
        temporary = path.with_name(f".{path.name}.part")
        temporary.write_bytes(data)
        temporary.replace(path)

    def delete(self, user: str, name: str) -> None:
        """Delete a file."""
        path = self._path(user, name)
        if not path.is_file():
            raise FileError(f"{user} has no file named {name}")
        path.unlink()

    def _folder(self, user: str) -> Path:
        """A researcher's folder; raises :class:`FileError` if it is not one."""
        if not USER_NAME.match(user) or not (self.root / user / MARKER).is_file():
            raise FileError(f"no researcher folder named {user}")
        return self.root / user

    def _path(self, user: str, name: str) -> Path:
        """The path of a file in a researcher's folder, after validating the name."""
        if not FILE_NAME.match(name) or name.strip() != name:
            raise FileError("file names use letters, digits, spaces and . _ - ( ), up to 120 characters")
        folder = self._folder(user).resolve()
        path = (folder / name).resolve()
        if path.parent != folder:
            raise FileError("invalid file name")
        return path
