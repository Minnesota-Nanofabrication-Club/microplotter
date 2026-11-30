"""Files stored on the microplotter, one folder per researcher, with project sub-folders.

Each researcher has a folder ``<root>/<name>``; the root is ``$MICROPLOTTER_FILES``
or the service user's home directory, so on the Pi the folders are
``/home/plotter/<name>``. A folder counts as a researcher folder only if it
contains the marker file ``.microplotter-files``, which :meth:`Library.add_user`
creates; other folders in the root (such as ``microplotter`` or ``.ssh``) are
never listed or touched.

Inside a researcher folder, files can be kept in sub-folders, one per project
(and further sub-folders inside those, up to :data:`MAX_DEPTH` levels). Paths
are given relative to the researcher folder with ``/`` between the parts, for
example ``wafer-12/run3.gcode``.

Names are restricted to letters, digits and ``. _ - ( )`` plus spaces in file
and folder names, and every path is checked to stay inside its folder.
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
MAX_DEPTH = 6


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


def split_path(path: str) -> list[str]:
    """The parts of a relative path (``""`` is the researcher folder itself), each validated.

    Raises :class:`FileError` for invalid names, ``..``, absolute paths and paths nested too deeply.
    """
    path = (path or "").strip().strip("/")
    if not path:
        return []
    parts = path.split("/")
    if len(parts) > MAX_DEPTH + 1:
        raise FileError(f"folders can be nested at most {MAX_DEPTH} deep")
    for part in parts:
        if not FILE_NAME.match(part) or part.strip() != part or part in (".", ".."):
            raise FileError(f"invalid name {part!r}: names use letters, digits, spaces and . _ - ( ), "
                            "up to 120 characters")
    return parts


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

    def files(self, user: str, folder: str = "") -> list[dict]:
        """The sub-folders and files in a researcher folder (or one of its sub-folders).

        Each entry has ``name``, ``path`` (relative to the researcher folder),
        ``kind`` (``folder``, ``svg``, ``gcode`` or ``other``), ``size`` in bytes
        (the number of entries for a folder) and ``modified`` (ISO 8601).
        Folders come first.
        """
        directory = self._resolve(user, folder)
        if not directory.is_dir():
            raise FileError(f"{user} has no folder named {folder}")
        prefix = "/".join(split_path(folder))
        folders, files = [], []
        for path in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
            if path.name.startswith(".") or path.is_symlink():
                continue
            stat = path.stat()
            entry = {
                "name": path.name,
                "path": f"{prefix}/{path.name}" if prefix else path.name,
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            }
            if path.is_dir():
                entry.update(kind="folder", size=sum(1 for p in path.iterdir() if not p.name.startswith(".")))
                folders.append(entry)
            elif path.is_file():
                entry.update(kind=file_kind(path.name), size=stat.st_size)
                files.append(entry)
        return folders + files

    def add_folder(self, user: str, path: str) -> None:
        """Create a sub-folder (and any missing parents). Raises :class:`FileError` if a file is in the way."""
        if not split_path(path):
            raise FileError("give the new folder's name")
        directory = self._resolve(user, path)
        if directory.exists() and not directory.is_dir():
            raise FileError(f"{path} already exists and is a file")
        directory.mkdir(parents=True, exist_ok=True)

    def read(self, user: str, path: str) -> bytes:
        """A file's contents."""
        target = self._resolve(user, path)
        if not split_path(path) or not target.is_file():
            raise FileError(f"{user} has no file named {path}")
        return target.read_bytes()

    def write(self, user: str, path: str, data: bytes, *, overwrite: bool = False) -> None:
        """Store a file, creating its folder if needed; an existing file is replaced only with ``overwrite``."""
        if len(data) > MAX_FILE_BYTES:
            raise FileError("file too large (20 MB maximum)")
        if not split_path(path):
            raise FileError("give the file's name")
        target = self._resolve(user, path)
        if target.is_dir():
            raise FileError(f"{path} is a folder")
        if target.exists() and not overwrite:
            raise FileError(f"{path} already exists")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.part")
        temporary.write_bytes(data)
        temporary.replace(target)

    def delete(self, user: str, path: str) -> None:
        """Delete a file, or an empty sub-folder."""
        if not split_path(path):
            raise FileError("the researcher folder itself cannot be deleted here")
        target = self._resolve(user, path)
        if target.is_dir():
            if any(target.iterdir()):
                raise FileError(f"{path} is not empty; delete or move its files first")
            target.rmdir()
        elif target.is_file():
            target.unlink()
        else:
            raise FileError(f"{user} has no file named {path}")

    def _folder(self, user: str) -> Path:
        """A researcher's folder; raises :class:`FileError` if it is not one."""
        if not USER_NAME.match(user) or not (self.root / user / MARKER).is_file():
            raise FileError(f"no researcher folder named {user}")
        return self.root / user

    def _resolve(self, user: str, path: str) -> Path:
        """The absolute path of ``path`` inside a researcher's folder, after validating every part."""
        folder = self._folder(user).resolve()
        target = folder.joinpath(*split_path(path))
        resolved = target.resolve()
        if resolved != folder and folder not in resolved.parents:
            raise FileError("invalid path")
        return target
