"""The projects opened lately, newest first.

Kept in the user's settings rather than anywhere a project could carry it: it is
a list of where *this person* has been working, and it has to survive every one
of those projects being closed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings

SETTINGS_KEY = "recent/projects"
LIMIT = 12


@dataclass(frozen=True, slots=True)
class RecentProject:
    path: Path

    @property
    def name(self) -> str:
        return self.path.stem

    @property
    def folder(self) -> str:
        """Where it lives, with the home directory written the short way."""
        parent = str(self.path.parent)
        home = str(Path.home())
        return "~" + parent[len(home):] if parent.startswith(home) else parent

    @property
    def exists(self) -> bool:
        return self.path.is_file()

    @property
    def modified(self) -> str:
        """When it was last saved, said the way a person would."""
        try:
            stamp = self.path.stat().st_mtime
        except OSError:
            return "missing"
        days = (time.time() - stamp) / 86400
        if days < 1 and time.localtime(stamp).tm_yday == time.localtime().tm_yday:
            return "today " + time.strftime("%H:%M", time.localtime(stamp))
        if days < 2:
            return "yesterday"
        if days < 7:
            return f"{int(days)} days ago"
        return time.strftime("%d %b %Y", time.localtime(stamp))


def _read() -> list[str]:
    value = QSettings("vedit", "vedit").value(SETTINGS_KEY, [])
    if isinstance(value, str):      # a one-item list comes back as a bare string
        value = [value]
    return [str(item) for item in (value or []) if item]


def _write(paths: list[str]) -> None:
    QSettings("vedit", "vedit").setValue(SETTINGS_KEY, paths)


def projects() -> list[RecentProject]:
    return [RecentProject(Path(path)) for path in _read()]


def add(path: str | Path) -> None:
    """Note that a project was just opened or saved. Moves it to the top."""
    resolved = str(Path(path).expanduser().resolve())
    paths = [item for item in _read() if item != resolved]
    _write([resolved] + paths[: LIMIT - 1])


def remove(path: str | Path) -> None:
    resolved = str(Path(path).expanduser().resolve())
    _write([item for item in _read() if item not in (resolved, str(path))])


def clear() -> None:
    _write([])
