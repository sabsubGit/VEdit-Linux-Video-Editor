"""Looking through folders without importing them.

Importing a file is expensive on purpose: it is probed, a proxy is encoded, the
waveform is measured and a filmstrip is cut, so that the clip plays and scrubs
well on the timeline. Doing that for a whole folder to find the three shots you
wanted is the wrong order, and on a real shoot's worth of footage it takes
minutes.

So a folder here is only *listed*. Listing is one directory read. Each file gets
a thumbnail — a single small frame, made in the background, and only for the
tiles actually on screen — and nothing else happens to it until it is dragged
onto the timeline, at which point it is imported like any other file.

The thumbnail is written to the same cache file the importer would write, under
the same id, so browsing warms the cache for importing and the other way round.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QMimeData,
    QModelIndex,
    QObject,
    QRunnable,
    QSettings,
    QSize,
    Qt,
    QThreadPool,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from vedit import theme
from vedit.core.ffmpeg import ffmpeg_path
from vedit.media import thumbs
from vedit.media.pool import SCANNABLE_SUFFIXES
from vedit.media.probe import IMAGE_SUFFIXES, media_id_for
from vedit.media.proxy import THUMB_BOX, CachePaths

AUDIO_SUFFIXES = frozenset(
    {".wav", ".aiff", ".aif", ".mp3", ".m4a", ".aac", ".flac", ".opus", ".ogg",
     ".wma", ".ac3", ".eac3", ".caf"}
)

TILE = QSize(168, 95)          # the picture on a tile, 16:9
SETTINGS_KEY = "media/folders"

PATH_ROLE = Qt.UserRole + 1
IS_DIR_ROLE = Qt.UserRole + 2

# A frame from a little way in: many clips open on black or a slate. Not the
# importer's "10% in", because that needs the duration and finding the duration
# means probing, which is the cost this whole module exists to avoid.
THUMB_SEEK_SECONDS = 1.0
THUMB_TIMEOUT_SECONDS = 20


@dataclass(frozen=True, slots=True)
class Entry:
    """One thing in a folder: a subfolder, or a file that looks like media."""

    path: Path
    is_dir: bool
    size: int = 0

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def is_audio(self) -> bool:
        return not self.is_dir and self.path.suffix.lower() in AUDIO_SUFFIXES


def list_folder(folder: str | Path) -> list[Entry]:
    """Subfolders, then media files, each sorted by name.

    Not recursive: a folder is shown the way it is laid out on disk, and its
    subfolders are things to step into. Files are chosen by extension alone —
    opening each one to check would be the slow import again by another name.
    """
    folders: list[Entry] = []
    files: list[Entry] = []
    try:
        with os.scandir(folder) as found:
            for item in found:
                if item.name.startswith("."):
                    continue
                try:
                    if item.is_dir():
                        folders.append(Entry(Path(item.path), True))
                    elif item.is_file() and Path(item.name).suffix.lower() in SCANNABLE_SUFFIXES:
                        files.append(Entry(Path(item.path), False, item.stat().st_size))
                except OSError:
                    continue
    except OSError:
        return []
    key = lambda entry: entry.name.casefold()  # noqa: E731
    return sorted(folders, key=key) + sorted(files, key=key)


# -- remembered folders --------------------------------------------------------


def saved_folders() -> list[str]:
    """Folders added on earlier runs. They belong to the person, not to a
    project: the footage drive is the same whichever edit is open."""
    value = QSettings("vedit", "vedit").value(SETTINGS_KEY, [])
    if isinstance(value, str):
        value = [value]
    return [str(item) for item in (value or []) if item]


def save_folders(folders: list[str]) -> None:
    QSettings("vedit", "vedit").setValue(SETTINGS_KEY, list(folders))


# -- thumbnails ----------------------------------------------------------------


class _ThumbSignals(QObject):
    done = Signal(str, str)     # source path, thumbnail path ("" if none could be made)


class _ThumbJob(QRunnable):
    """One frame of one file, written to the shared thumbnail cache."""

    def __init__(self, source: Path, target: Path, signals: _ThumbSignals) -> None:
        super().__init__()
        self.source = source
        self.target = target
        self.signals = signals
        self.cancelled = False

    def run(self) -> None:
        if self.cancelled:
            return
        made = self.target.exists() or self._make()
        if not self.cancelled:
            try:
                self.signals.done.emit(str(self.source), str(self.target) if made else "")
            except RuntimeError:
                pass    # the browser was closed while this was running

    def _make(self) -> bool:
        width, height = THUMB_BOX
        self.target.parent.mkdir(parents=True, exist_ok=True)
        # The marker goes before the extension, as in the importer: ffmpeg
        # picks its muxer from the file name. A name of this job's own, though:
        # the importer makes the same thumbnail at the same path when a tile is
        # dragged out mid-flight, and two writers sharing one temporary file
        # each rename it out from under the other.
        temporary = self.target.with_name(
            f"{self.target.stem}.browse-{os.getpid()}-{id(self):x}{self.target.suffix}"
        )
        # A second try from the very start, for a clip shorter than the seek.
        # A picture has only its one frame, and must not be sought in at all:
        # a `-ss`, even of zero, makes ffmpeg return nothing from a JPEG.
        still = self.source.suffix.lower() in IMAGE_SUFFIXES
        for seek in ((0.0,) if still else (THUMB_SEEK_SECONDS, 0.0)):
            if self.cancelled:
                return False
            try:
                subprocess.run(
                    [
                        ffmpeg_path(), "-nostdin", "-v", "error", "-y",
                        *(["-ss", f"{seek:.3f}"] if seek > 0 else []),
                        "-i", str(self.source),
                        "-an", "-sn", "-frames:v", "1",
                        "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease",
                        "-q:v", "3", str(temporary),
                    ],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=THUMB_TIMEOUT_SECONDS, check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                temporary.unlink(missing_ok=True)
                return False
            if temporary.exists() and temporary.stat().st_size > 0:
                temporary.replace(self.target)
                return True
            temporary.unlink(missing_ok=True)
        return False


class FolderThumbnailer(QObject):
    """Makes thumbnails for browsed files, newest request first.

    Newest first because requests come from what the view is painting: after a
    scroll, the tiles now on screen matter and the ones scrolled past do not.
    """

    ready = Signal(str, str)    # source path, thumbnail path

    def __init__(self, parent: QObject | None = None, max_jobs: int = 3) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max_jobs)
        self._signals = _ThumbSignals()
        self._signals.done.connect(self._on_done)
        self._jobs: dict[str, _ThumbJob] = {}
        self._failed: set[str] = set()
        self._targets: dict[str, Path] = {}
        self._order = 0

    @staticmethod
    def cache_path(source: Path) -> Path | None:
        """Where this file's thumbnail lives — the importer's own cache entry."""
        try:
            return CachePaths.for_id(media_id_for(source)).thumb
        except OSError:
            return None

    def request(self, source: Path) -> Path | None:
        """The thumbnail if it exists already; otherwise start making it and
        return None. `ready` fires when it lands."""
        key = str(source)
        if key in self._failed:
            return None
        # Remembered, because a tile waiting for its thumbnail asks again on
        # every repaint and working the path out means a stat and a hash.
        target = self._targets.get(key)
        if target is None:
            target = self.cache_path(source)
            if target is None:
                return None
            self._targets[key] = target
        if target.exists():
            return target
        if key not in self._jobs:
            job = _ThumbJob(source, target, self._signals)
            self._jobs[key] = job
            self._order += 1
            self._pool.start(job, self._order)
        return None

    def pending(self) -> int:
        return len(self._jobs)

    def _on_done(self, source: str, thumb: str) -> None:
        self._jobs.pop(source, None)
        if thumb:
            self.ready.emit(source, thumb)
        else:
            # Not retried: a file ffmpeg cannot take a frame from will not
            # start working on the next repaint, and would be asked for on
            # every one.
            self._failed.add(source)

    def cancel_pending(self) -> None:
        """Drop work nobody is waiting for any more — the folder was left."""
        for job in self._jobs.values():
            job.cancelled = True
        self._jobs.clear()
        self._pool.clear()

    def shutdown(self) -> None:
        self.cancel_pending()
        self._pool.waitForDone(3000)


# -- drawn tiles ---------------------------------------------------------------


def folder_cell(size: QSize) -> QPixmap:
    """A folder, for a subfolder tile. Drawn, like the other placeholder cells,
    so it matches the theme rather than whatever icon set the desktop has."""
    canvas = QPixmap(size)
    canvas.fill(theme.BG_DARKEST)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing)
    width, height = size.width(), size.height()
    body_w, body_h = width * 0.42, height * 0.46
    left, top = (width - body_w) / 2, (height - body_h) / 2 + height * 0.04

    tab = QPainterPath()
    tab.addRoundedRect(left, top - height * 0.10, body_w * 0.46, height * 0.2, 3, 3)
    painter.fillPath(tab, theme.TEXT_FAINT)
    body = QPainterPath()
    body.addRoundedRect(left, top, body_w, body_h, 4, 4)
    painter.fillPath(body, theme.TEXT_DIM)
    painter.end()
    return canvas


def badge_in_project(pixmap: QPixmap) -> QPixmap:
    """Mark a tile whose file is already in the project, so the same shot is
    not hunted for twice."""
    marked = QPixmap(pixmap)
    painter = QPainter(marked)
    painter.setRenderHint(QPainter.Antialiasing)
    radius = 8.0
    centre_x, centre_y = marked.width() - radius - 5, radius + 5
    painter.setPen(QPen(QColor(0, 0, 0, 160), 1))
    painter.setBrush(theme.ACCENT)
    painter.drawEllipse(int(centre_x - radius), int(centre_y - radius),
                        int(radius * 2), int(radius * 2))
    tick = QPen(theme.BG_DARKEST, 2)
    tick.setCapStyle(Qt.RoundCap)
    painter.setPen(tick)
    painter.drawLine(int(centre_x - 3), int(centre_y), int(centre_x - 1), int(centre_y + 3))
    painter.drawLine(int(centre_x - 1), int(centre_y + 3), int(centre_x + 4), int(centre_y - 3))
    painter.end()
    return marked


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB"):
        if value < 1024:
            return f"{value:.0f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


# -- the model -----------------------------------------------------------------


class FolderModel(QAbstractListModel):
    """The contents of one folder, as tiles."""

    folder_changed = Signal(str)

    def __init__(self, thumbnailer: FolderThumbnailer, parent=None) -> None:
        super().__init__(parent)
        self._thumbnailer = thumbnailer
        self._folder: Path | None = None
        self._entries: list[Entry] = []
        self._row_of: dict[str, int] = {}
        self._icons: dict[str, QIcon] = {}
        # Paths of files already imported, supplied by whoever owns the pool.
        self._in_project: set[str] = set()
        thumbnailer.ready.connect(self._on_thumb)

    # -- what is shown ---------------------------------------------------------

    @property
    def folder(self) -> Path | None:
        return self._folder

    def set_folder(self, folder: str | Path | None) -> None:
        # Thumbnails still queued for the folder being left are for tiles
        # nobody can see; the new folder's go to the front by starting clean.
        self._thumbnailer.cancel_pending()
        self.beginResetModel()
        self._folder = Path(folder) if folder else None
        self._entries = list_folder(self._folder) if self._folder else []
        self._row_of = {str(entry.path): row for row, entry in enumerate(self._entries)}
        self._icons.clear()
        self.endResetModel()
        self.folder_changed.emit(str(self._folder) if self._folder else "")

    def refresh(self) -> None:
        self.set_folder(self._folder)

    def set_in_project(self, paths: set[str]) -> None:
        if paths == self._in_project:
            return
        changed = paths ^ self._in_project
        self._in_project = set(paths)
        for path in changed:
            self._icons.pop(path, None)
            row = self._row_of.get(path)
            if row is not None:
                index = self.index(row)
                self.dataChanged.emit(index, index, [Qt.DecorationRole])

    def entry_at(self, row: int) -> Entry | None:
        return self._entries[row] if 0 <= row < len(self._entries) else None

    def counts(self) -> tuple[int, int]:
        """(subfolders, files) in the folder shown."""
        folders = sum(1 for entry in self._entries if entry.is_dir)
        return folders, len(self._entries) - folders

    # -- Qt model --------------------------------------------------------------

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._entries)

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        entry = self._entries[index.row()]
        if role == Qt.DisplayRole:
            return entry.name
        if role == Qt.DecorationRole:
            return self._icon_for(entry)
        if role == Qt.ToolTipRole:
            if entry.is_dir:
                return f"{entry.path}\nDouble-click to open"
            note = "\nAlready in this project" if str(entry.path) in self._in_project else ""
            return (
                f"{entry.path}\n{_human_size(entry.size)}{note}\n"
                "Drag onto the timeline to use it"
            )
        if role == PATH_ROLE:
            return str(entry.path)
        if role == IS_DIR_ROLE:
            return entry.is_dir
        return None

    def flags(self, index: QModelIndex):
        base = super().flags(index)
        if index.isValid() and not self._entries[index.row()].is_dir:
            return base | Qt.ItemIsDragEnabled
        return base

    def _icon_for(self, entry: Entry) -> QIcon:
        """The tile's picture. Asking is what starts a thumbnail being made, and
        a view only asks for the tiles it is painting — that is the laziness."""
        key = str(entry.path)
        icon = self._icons.get(key)
        if icon is not None:
            return icon

        if entry.is_dir:
            pixmap = folder_cell(TILE)
            keep = True
        elif entry.is_audio:
            pixmap = thumbs.audio_cell(TILE)
            keep = True
        else:
            thumb = self._thumbnailer.request(entry.path)
            pixmap = thumbs.thumbnail(thumb, has_video=True, size=TILE)
            # The placeholder is not kept: the next paint has to ask again, or
            # a tile scrolled away before its thumbnail landed would stay blank.
            keep = thumb is not None
        if key in self._in_project:
            pixmap = badge_in_project(pixmap)
        icon = QIcon(pixmap)
        if keep:
            self._icons[key] = icon
        return icon

    def _on_thumb(self, source: str, _thumb: str) -> None:
        row = self._row_of.get(source)
        if row is None:
            return
        self._icons.pop(source, None)
        index = self.index(row)
        self.dataChanged.emit(index, index, [Qt.DecorationRole])

    # -- dragging out ----------------------------------------------------------

    def mimeTypes(self) -> list[str]:
        return ["text/uri-list"]

    def mimeData(self, indexes) -> QMimeData:
        """Plain file URLs — the same thing a file manager drags.

        The timeline and the pool already import whatever files are dropped on
        them, so a tile dragged out of here needs no path of its own: dropping
        it *is* the import, and that is the moment the file gets processed.
        """
        urls = []
        for index in indexes:
            entry = self.entry_at(index.row()) if index.isValid() else None
            if entry is not None and not entry.is_dir:
                urls.append(QUrl.fromLocalFile(str(entry.path)))
        data = QMimeData()
        data.setUrls(urls)
        return data
