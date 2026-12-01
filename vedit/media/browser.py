"""The Media page's browser: what is in the project, and folders to look through.

A list of places down the left — the project's own media first, then any folders
that have been added — and whichever one is picked shown on the right. A folder
is a grid of thumbnails you drag from; nothing in it is imported until you do.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from vedit.media import folders
from vedit.media.folders import IS_DIR_ROLE, PATH_ROLE, FolderModel, FolderThumbnailer
from vedit.media.pool import MediaPool
from vedit.media.pool_view import MediaPoolPanel

PROJECT_SOURCE = "Project media"


class FolderGrid(QListView):
    """Thumbnail tiles for one folder. Drags files out; never takes drops."""

    def __init__(self, model: FolderModel, parent=None) -> None:
        super().__init__(parent)
        self.setModel(model)
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        self.setIconSize(folders.TILE)
        self.setGridSize(QSize(folders.TILE.width() + 20, folders.TILE.height() + 44))
        self.setSpacing(4)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)


class FolderPanel(QWidget):
    """One folder: where you are, a way back up, and the tiles."""

    file_activated = Signal(str)        # double-clicked a file
    file_selected = Signal(object)      # str path, or None
    import_requested = Signal(list)     # paths, from the context menu

    def __init__(self, thumbnailer: FolderThumbnailer, parent=None) -> None:
        super().__init__(parent)
        self.model = FolderModel(thumbnailer, self)
        self.grid = FolderGrid(self.model, self)
        self._root: Path | None = None

        self.up_button = QPushButton("↑ Up")
        self.up_button.setToolTip("Go to the folder above")
        self.up_button.clicked.connect(self.go_up)
        self.path_label = QLabel("")
        self.path_label.setStyleSheet("font-weight: 600;")
        self.path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.count_label = QLabel("")
        self.count_label.setObjectName("PlaceholderLabel")
        refresh = QPushButton("Refresh")
        refresh.setToolTip("Look at the folder again, for files added since")
        refresh.clicked.connect(self.model.refresh)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.up_button)
        bar.addWidget(self.path_label, 1)
        bar.addWidget(self.count_label)
        bar.addWidget(refresh)

        self.hint = QLabel(
            "Drag a clip onto the timeline to use it — it is only prepared "
            "for editing when you do. Double-click to add it to the end."
        )
        self.hint.setObjectName("PlaceholderLabel")
        self.hint.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addLayout(bar)
        layout.addWidget(self.grid, 1)
        layout.addWidget(self.hint)

        self.grid.doubleClicked.connect(self._on_activated)
        self.grid.selectionModel().selectionChanged.connect(self._on_selection)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._context_menu)
        self.model.folder_changed.connect(self._on_folder_changed)

    # -- navigation ------------------------------------------------------------

    def show_root(self, folder: str | Path) -> None:
        """Open an added folder. `Up` stops here: the list on the left is how
        you leave a folder, and wandering above it would lose track of which
        entry you are in."""
        self._root = Path(folder)
        self.model.set_folder(self._root)

    def go_up(self) -> None:
        current = self.model.folder
        if current is None or self._root is None or current == self._root:
            return
        self.model.set_folder(current.parent)

    def _on_folder_changed(self, folder: str) -> None:
        current = Path(folder) if folder else None
        at_root = current is None or current == self._root
        self.up_button.setEnabled(not at_root)
        if current is None or self._root is None:
            self.path_label.setText("")
        elif at_root:
            self.path_label.setText(self._root.name or str(self._root))
        else:
            inside = current.relative_to(self._root)
            self.path_label.setText(f"{self._root.name} / " + " / ".join(inside.parts))
        self.path_label.setToolTip(folder)

        subfolders, files = self.model.counts()
        if not current or not current.is_dir():
            self.count_label.setText("Folder not found" if current else "")
        elif not subfolders and not files:
            self.count_label.setText("No media here")
        else:
            parts = []
            if files:
                parts.append(f"{files} file{'s' if files != 1 else ''}")
            if subfolders:
                parts.append(f"{subfolders} folder{'s' if subfolders != 1 else ''}")
            self.count_label.setText(", ".join(parts))
        self.file_selected.emit(None)

    # -- acting on tiles -------------------------------------------------------

    def selected_files(self) -> list[str]:
        return [
            index.data(PATH_ROLE)
            for index in self.grid.selectionModel().selectedIndexes()
            if not index.data(IS_DIR_ROLE)
        ]

    def _on_activated(self, index) -> None:
        path = index.data(PATH_ROLE)
        if index.data(IS_DIR_ROLE):
            self.model.set_folder(path)
        elif path:
            self.file_activated.emit(path)

    def _on_selection(self, *_) -> None:
        files = self.selected_files()
        self.file_selected.emit(files[0] if files else None)

    def _context_menu(self, point) -> None:
        files = self.selected_files()
        if not files:
            return
        menu = QMenu(self)
        label = "Add to Project" if len(files) == 1 else f"Add {len(files)} to Project"
        menu.addAction(label, lambda: self.import_requested.emit(files))
        menu.exec(self.grid.viewport().mapToGlobal(point))


class MediaBrowser(QWidget):
    """The source list and whichever source is showing."""

    folder_file_activated = Signal(str)
    folder_file_selected = Signal(object)
    import_requested = Signal(list)
    status_message = Signal(str)

    def __init__(self, pool: MediaPool, parent=None) -> None:
        super().__init__(parent)
        self.pool = pool
        self.thumbnailer = FolderThumbnailer(self)
        self.pool_panel = MediaPoolPanel(pool, self)
        self.folder_panel = FolderPanel(self.thumbnailer, self)

        self.sources = QListWidget(self)
        self.sources.setMinimumWidth(150)
        self.sources.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sources.customContextMenuRequested.connect(self._source_menu)
        add_folder = QPushButton("Add Folder…")
        add_folder.setToolTip(
            "Look through a folder without importing it. "
            "Files are only prepared for editing when you use them."
        )
        add_folder.clicked.connect(self.choose_folder)

        side = QWidget(self)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(10, 10, 0, 10)
        side_layout.setSpacing(8)
        side_layout.addWidget(self.sources, 1)
        side_layout.addWidget(add_folder)

        self.stack = QStackedWidget(self)
        self.stack.addWidget(self.pool_panel)
        self.stack.addWidget(self.folder_panel)

        splitter = QSplitter(Qt.Horizontal, self)
        splitter.addWidget(side)
        splitter.addWidget(self.stack)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([190, 860])
        splitter.setCollapsible(1, False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)

        self.folder_panel.file_activated.connect(self.folder_file_activated)
        self.folder_panel.file_selected.connect(self.folder_file_selected)
        self.folder_panel.import_requested.connect(self.import_requested)

        project_item = QListWidgetItem(PROJECT_SOURCE)
        project_item.setToolTip("Everything imported into this project")
        self.sources.addItem(project_item)
        for folder in folders.saved_folders():
            self._add_item(folder)
        self.sources.setCurrentRow(0)
        self.sources.currentRowChanged.connect(self._on_source_changed)

        # The tick on a tile follows the pool: importing a file, by any route,
        # marks it; removing it from the pool unmarks it.
        for signal in (pool.rowsInserted, pool.rowsRemoved, pool.modelReset):
            signal.connect(self._sync_in_project)
        self._sync_in_project()

    # -- sources ---------------------------------------------------------------

    def folders(self) -> list[str]:
        return [
            self.sources.item(row).data(Qt.UserRole)
            for row in range(1, self.sources.count())
        ]

    def _add_item(self, folder: str) -> QListWidgetItem:
        path = Path(folder)
        item = QListWidgetItem(path.name or str(path))
        item.setData(Qt.UserRole, str(path))
        item.setToolTip(str(path))
        self.sources.addItem(item)
        return item

    def add_folder(self, folder: str | Path, *, show: bool = True) -> None:
        """Add a folder to the list and, by default, open it. Adding one that is
        already there just opens it."""
        folder = str(Path(folder).expanduser())
        existing = self.folders()
        if folder in existing:
            row = existing.index(folder) + 1
        else:
            self._add_item(folder)
            row = self.sources.count() - 1
            folders.save_folders(self.folders())
        if show:
            self.sources.setCurrentRow(row)

    def remove_folder(self, row: int) -> None:
        if row < 1:
            return
        self.sources.takeItem(row)
        folders.save_folders(self.folders())

    def choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add a folder to look through")
        if folder:
            self.add_folder(folder)

    def show_project_media(self) -> None:
        self.sources.setCurrentRow(0)

    def _on_source_changed(self, row: int) -> None:
        if row <= 0:
            self.stack.setCurrentWidget(self.pool_panel)
            self.thumbnailer.cancel_pending()
            self.folder_file_selected.emit(None)
            return
        self.folder_panel.show_root(self.sources.item(row).data(Qt.UserRole))
        self.stack.setCurrentWidget(self.folder_panel)

    def _source_menu(self, point) -> None:
        row = self.sources.row(self.sources.itemAt(point)) if self.sources.itemAt(point) else -1
        if row < 1:
            return
        menu = QMenu(self)
        # Says what it does not do, because "remove" next to a list of your
        # footage folders is an alarming word.
        menu.addAction(
            "Remove from This List (files are not touched)",
            lambda: self.remove_folder(row),
        )
        menu.exec(self.sources.viewport().mapToGlobal(point))

    def _sync_in_project(self, *_) -> None:
        self.folder_panel.model.set_in_project(
            {str(info.path) for info in self.pool.all_media()}
        )

    def shutdown(self) -> None:
        self.thumbnailer.shutdown()
