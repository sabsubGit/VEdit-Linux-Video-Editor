"""A brief message over the window, for things that must not be missed.

The status bar is a single line of small grey text in the bottom corner, shared
with every hint and tool tip the program has. That is the right place for "Fade
in 0.93s" and the wrong one for "your work is saved": you press Ctrl+S looking
at the timeline, and nothing in front of you moves. This puts the answer where
the eyes already are, for a second and a half, and takes it away again.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QWidget

from vedit import theme

SHOW_MS = 1700
FADE_MS = 350
TOP_MARGIN = 58     # clear of the menu bar and the page tabs


class Toast(QLabel):
    """One pill of text, top centre of its parent, that fades away by itself."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        # It is an announcement, not a control: clicks go to whatever is under it.
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self._style(theme.ACCENT)

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(FADE_MS)
        self._fade.setEasingCurve(QEasingCurve.InQuad)
        self._fade.finished.connect(self.hide)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._begin_fade)
        self.hide()

    def _style(self, colour) -> None:
        self.setStyleSheet(
            f"QLabel {{ background: {theme.BG_RAISED.name()}; color: {theme.TEXT.name()};"
            f" border: 1px solid {colour.name()}; border-radius: 8px;"
            f" padding: 9px 20px; font-size: 14px; font-weight: 600; }}"
        )

    def announce(self, text: str, *, warning: bool = False) -> None:
        """Show `text` now, replacing whatever was showing."""
        self._timer.stop()
        self._fade.stop()
        self._style(theme.WARN if warning else theme.ACCENT)
        self.setText(text)
        self.adjustSize()
        self.reposition()
        self._effect.setOpacity(1.0)
        self.show()
        self.raise_()
        self._timer.start(SHOW_MS)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.move(max(0, (parent.width() - self.width()) // 2), TOP_MARGIN)

    def _begin_fade(self) -> None:
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.start()
