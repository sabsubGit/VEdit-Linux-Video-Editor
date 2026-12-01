"""The page vedit opens on: start something new, or go back to something.

It exists because an editor that opens on an empty timeline makes you remember
where you saved last week's project and go and find it. Most launches are a
return to work already in progress, so that is what the page leads with.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from vedit import desktop, theme
from vedit.core import recent


# Roughly eight rows before the recent list scrolls.
RECENT_MAX_HEIGHT = 440


class _Elided(QLabel):
    """A label that shortens its text in the middle instead of demanding room.

    A path is the one string on this page with no upper length, and a plain
    label would make the whole list scroll sideways to fit the longest one —
    hiding the end of every other row with it.
    """

    def __init__(self, text: str, colour, parent=None) -> None:
        super().__init__(parent)
        self._full = text
        # Held here rather than in the palette: the application stylesheet
        # overrides a label's palette, and the path came out at full brightness.
        self._colour = colour
        self.setMinimumWidth(40)

    def minimumSizeHint(self) -> QSize:
        return QSize(40, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:
        return QSize(200, self.fontMetrics().height() + 2)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(self._colour)
        painter.setFont(self.font())
        painter.drawText(
            self.rect(),
            Qt.AlignLeft | Qt.AlignVCenter,
            self.fontMetrics().elidedText(self._full, Qt.ElideMiddle, self.width()),
        )
        painter.end()


class _RecentRow(QWidget):
    """One recent project: its name and when it was saved, where it is beneath."""

    def __init__(self, project: recent.RecentProject, parent=None) -> None:
        super().__init__(parent)
        missing = not project.exists
        name = QLabel(project.name)
        name.setStyleSheet(
            f"background: transparent; font-size: 15px; font-weight: 600; "
            f"color: {(theme.TEXT_FAINT if missing else theme.TEXT).name()};"
        )
        when = QLabel("file not found" if missing else f"saved {project.modified}")
        when.setStyleSheet(
            f"background: transparent; font-size: 12px; "
            f"color: {(theme.WARN if missing else theme.TEXT_DIM).name()};"
        )
        where = _Elided(project.folder, theme.TEXT_FAINT)
        where.setStyleSheet("background: transparent; font-size: 12px;")

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(name, 1)
        top.addWidget(when)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 9, 14, 9)
        layout.setSpacing(2)
        layout.addLayout(top)
        layout.addWidget(where)
        self.setStyleSheet("background: transparent;")
        # Clicks belong to the list row underneath, not to these labels.
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)


class StartPage(QWidget):
    new_requested = Signal()
    open_requested = Signal()
    project_chosen = Signal(str)
    status_message = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)

        logo = QLabel()
        logo.setPixmap(QIcon(str(desktop.icon_file())).pixmap(QSize(72, 72)))
        title = QLabel("vedit")
        title.setStyleSheet("font-size: 30px; font-weight: 700;")
        tagline = QLabel("Import anything, cut it, export it.")
        tagline.setStyleSheet(f"color: {theme.TEXT_DIM.name()}; font-size: 14px;")
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addStretch(1)
        words.addWidget(title)
        words.addWidget(tagline)
        words.addStretch(1)
        head = QHBoxLayout()
        head.setSpacing(18)
        head.addWidget(logo)
        head.addLayout(words)
        head.addStretch(1)

        self.new_button = QPushButton("New Project")
        self.open_button = QPushButton("Open Project…")
        for button in (self.new_button, self.open_button):
            button.setMinimumHeight(38)
            button.setMinimumWidth(170)
            button.setCursor(Qt.PointingHandCursor)
        self.new_button.setDefault(True)
        self.new_button.clicked.connect(self.new_requested)
        self.open_button.clicked.connect(self.open_requested)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addWidget(self.new_button)
        buttons.addWidget(self.open_button)
        buttons.addStretch(1)

        heading = QLabel("Recent projects")
        heading.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.recent_list = QListWidget(self)
        self.recent_list.setCursor(Qt.PointingHandCursor)
        self.recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.recent_list.customContextMenuRequested.connect(self._context_menu)
        # One click opens: this is a launcher, not a file list to select in.
        self.recent_list.itemClicked.connect(self._on_chosen)
        self.recent_list.itemActivated.connect(self._on_chosen)
        self.empty = QLabel(
            "Projects you save will be listed here, newest first."
        )
        self.empty.setObjectName("PlaceholderLabel")

        column = QVBoxLayout()
        column.setSpacing(14)
        column.addLayout(head)
        column.addSpacing(6)
        column.addLayout(buttons)
        column.addSpacing(14)
        column.addWidget(heading)
        column.addWidget(self.recent_list)
        column.addWidget(self.empty)

        # One compact block of a readable width, sitting a little above the
        # middle. Nothing in it stretches: on a large monitor a stretching list
        # pushed the title to the centre and the buttons to the floor, with a
        # screen of nothing between them.
        holder = QWidget(self)
        holder.setLayout(column)
        holder.setMaximumWidth(760)
        across = QHBoxLayout()
        across.addStretch(1)
        across.addWidget(holder, 6)
        across.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 30, 40, 30)
        outer.addStretch(2)
        outer.addLayout(across)
        outer.addStretch(3)

        self.refresh()

    def refresh(self) -> None:
        """Re-read the list. Called each time the page is shown."""
        self.recent_list.clear()
        found = recent.projects()
        for project in found:
            item = QListWidgetItem(self.recent_list)
            item.setData(Qt.UserRole, str(project.path))
            item.setToolTip(str(project.path))
            row = _RecentRow(project)
            # Only the height: the row takes the list's width, whatever it is.
            item.setSizeHint(QSize(0, row.sizeHint().height()))
            self.recent_list.setItemWidget(item, row)
        self.recent_list.setVisible(bool(found))
        self.empty.setVisible(not found)
        # As tall as its rows, up to a point; past that it scrolls. A list
        # sized to the window instead leaves two projects in an acre of panel.
        rows = sum(
            self.recent_list.sizeHintForRow(row) for row in range(self.recent_list.count())
        )
        frame = self.recent_list.frameWidth() * 2
        self.recent_list.setFixedHeight(min(rows, RECENT_MAX_HEIGHT) + frame)

    def focus_default(self) -> None:
        (self.recent_list if self.recent_list.count() else self.new_button).setFocus()

    def _on_chosen(self, item: QListWidgetItem) -> None:
        self.project_chosen.emit(item.data(Qt.UserRole))

    def _context_menu(self, point) -> None:
        item = self.recent_list.itemAt(point)
        if item is None:
            return
        path = item.data(Qt.UserRole)
        menu = QMenu(self)
        menu.addAction("Open", lambda: self.project_chosen.emit(path))
        menu.addAction(
            "Remove from This List (the file is not touched)",
            lambda: self._forget(path),
        )
        menu.exec(self.recent_list.viewport().mapToGlobal(point))

    def _forget(self, path: str) -> None:
        recent.remove(path)
        self.refresh()
