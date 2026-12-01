"""Keyboard actions shared by the pages that have a viewer and a timeline.

The Edit page and the Audio page want the same transport and the same edit
commands — there is no version of "cut at the playhead" that makes sense only
next to picture. Keeping the set in one place is what stops the two pages
drifting apart, which is what happens the moment twenty `addAction` calls get
copied from one file to another.

The actions install themselves on the page widget with
`Qt.WidgetWithChildrenShortcut`, so whichever page is on screen owns the keys and
the other one's copies stay dormant.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QWidget

from vedit.core.project import Project
from vedit.keymap import keymap
from vedit.player.engine import PlaybackEngine
from vedit.timeline import ops
from vedit.timeline.model import TimelineError
from vedit.timeline.view import TimelinePanel

SHUTTLE_SPEEDS = (1.0, 2.0, 4.0, 8.0)
ZOOM_STEP = 1.3


def cut_at_playhead(project: Project, say, clips=None) -> None:
    """Split at the playhead: the selected clips if any are under it, otherwise
    everything.

    A selection narrows the cut because it is a statement of intent — you
    clicked this shot, so this shot is what the next command is about — and a
    linked pair goes together, since cutting a picture and not its sound leaves
    them out of step. With nothing selected under the playhead there is no such
    statement, and the cut goes through every lane as it always has.

    Shared by the key and the right-click menu so the two cannot disagree. The
    menu passes the clips it was raised on, which need not be selected.
    """
    frame = project.playhead
    candidates = project.selected_clips() if clips is None else clips
    chosen = [clip for clip in candidates if clip.crosses(frame)]
    created = project.edit(
        "Razor", lambda t: ops.razor(t, frame, only=chosen if chosen else None)
    )
    if not created:
        say("Nothing to cut at the playhead")
    elif chosen:
        say(
            "Cut the selected clip"
            + (" and the clip linked to it" if len(created) > len(chosen) else "")
            + " — deselect to cut every lane"
        )


class DeleteActions(QObject):
    """Delete and Backspace for a widget that shows clips.

    Split out of `TimelineActions` because the Media page's drop timeline is the
    same canvas holding the same selection, but has no viewer behind it: it
    wants these two keys and none of the transport. Deleting a clip you can see
    and have selected is not an Edit-page privilege, and a Delete that silently
    does nothing is worse than no timeline there at all.
    """

    status_message = Signal(str)

    def __init__(self, widget: QWidget, project: Project) -> None:
        super().__init__(widget)
        self.widget = widget
        self.project = project

    # -- installation ----------------------------------------------------------

    def _add(self, text: str, name: str, slot) -> QAction:
        """An action bound by its keymap name, so it follows the chosen layout."""
        action = QAction(text, self.widget)
        keymap.bind(action, name)
        action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        action.triggered.connect(slot)
        self.widget.addAction(action)
        return action

    def install_delete_shortcuts(self) -> None:
        """Scoped to `self.widget`, so the Media page's pool keeps its own Delete.

        Both are `WidgetWithChildrenShortcut`: the pool table removes media from
        the pool, this removes a clip from the timeline, and which one fires is
        decided by where the focus is rather than by who installed first.
        """
        self._add("Ripple Delete", "ripple_delete", self.ripple_delete_selection)
        self._add("Lift", "lift", self.lift_selection)

    # -- deleting --------------------------------------------------------------

    def ripple_delete_selection(self) -> None:
        self._delete_with("Ripple delete", ops.ripple_delete)

    def lift_selection(self) -> None:
        self._delete_with("Delete", ops.lift)

    def _delete_with(self, label: str, operation) -> None:
        clips = self.project.selected_clips()
        if not clips:
            self.status_message.emit("Select a clip first")
            return
        try:
            self.project.edit(label, lambda t: operation(t, clips))
            self.project.set_selection([])
        except TimelineError as exc:
            self.status_message.emit(str(exc))


class TimelineActions(DeleteActions):
    """Transport, zoom and edit shortcuts for one page.

    Owns the shuttle state, which has to be per-page: J pressed twice on the
    Audio page should step up through the speeds there without the Edit page's
    copy having an opinion about it.
    """

    def __init__(
        self,
        widget: QWidget,
        project: Project,
        engine: PlaybackEngine,
        panel: TimelinePanel,
    ) -> None:
        super().__init__(widget, project)
        self.engine = engine
        self.panel = panel

        self._shuttle_index = 0
        self._shuttle_direction = 0
        # A page with modal tools sets this to get first refusal on Escape. It
        # returns True if it dealt with the key. There is exactly one Escape
        # action because two in the same scope are *ambiguous* to Qt, which
        # resolves that by firing neither — so a second one installed by the
        # page did not add a behaviour, it silently removed the one that was
        # already working.
        self.escape_hook = None

        self._install()

    # -- installation ----------------------------------------------------------

    def _install(self) -> None:
        engine, project = self.engine, self.project

        self._add("Play/Pause", "play_pause", engine.toggle)
        self._add("Razor", "split", self.razor_at_playhead)
        # Ctrl+T rather than plain T, which arms the reframe tool on the Edit
        # page. Both are page-scoped, so the Audio page simply never sees this
        # one fire — it has no video lanes to put a title on.
        self._add("Add Title", "add_title", self.add_title)
        self.install_delete_shortcuts()

        self._add("Mute Clip", "mute_clip", self.toggle_mute_selection)
        self._add("Reverse Clip", "reverse_clip", self.toggle_reverse_selection)

        self._add("Previous Frame", "prev_frame", lambda: engine.step(-1))
        self._add("Next Frame", "next_frame", lambda: engine.step(1))
        # Read each time: the project's rate can change after this is built.
        second = lambda: int(round(float(project.timebase.fps)))  # noqa: E731
        self._add("Back 1s", "back_second", lambda: engine.step(-second()))
        self._add("Forward 1s", "forward_second", lambda: engine.step(second()))
        self._add("Start", "go_start", lambda: engine.seek(0))
        self._add("End", "go_end", lambda: engine.seek(project.timeline.duration))

        # JKL shuttle, the transport every editor's hands already know.
        self._add("Shuttle Back", "shuttle_back", self.shuttle_back)
        self._add("Pause", "pause", engine.pause)
        self._add("Shuttle Forward", "shuttle_forward", self.shuttle_forward)

        self._add("Zoom In", "zoom_in", lambda: self.zoom(ZOOM_STEP))
        self._add("Zoom Out", "zoom_out", lambda: self.zoom(1 / ZOOM_STEP))
        self._add("Fit", "fit", self.panel.canvas.zoom_to_fit)
        self._add("Select All", "select_all", self.select_all)
        self._add("Deselect", "deselect", self._escape)

    def _escape(self) -> None:
        """Put the tool down first, and only then clear the selection.

        In that order because a held tool is the more surprising state to be
        left in: it has changed what clicking does, and Escape is the key people
        already press to get out of something.
        """
        if self.escape_hook is not None and self.escape_hook():
            return
        self.project.set_selection([])

    # -- zoom ------------------------------------------------------------------

    def zoom(self, factor: float) -> None:
        canvas = self.panel.canvas
        canvas.release_auto_fit()
        canvas.set_zoom(canvas.px_per_frame * factor)
        canvas.zoom_changed.emit()
        canvas.update()

    # -- edit commands ---------------------------------------------------------

    def add_title(self) -> None:
        """Open a new title at the playhead. The canvas owns the dialog because
        it is the thing that knows the project's frame size."""
        canvas = self.panel.canvas
        if not canvas.timeline.video_tracks:
            self.status_message.emit("There is no video track to put a title on")
            return
        canvas.add_title()

    def razor_at_playhead(self) -> None:
        cut_at_playhead(self.project, self.status_message.emit)

    def toggle_mute_selection(self) -> None:
        """Silence the selected audio, or the audio linked to selected picture."""
        clips = self.project.selected_clips()
        if not clips:
            self.status_message.emit("Select a clip first")
            return

        audio = [c for c in ops.expand_links(self.project.timeline, clips) if c.kind == "audio"]
        if not audio:
            self.status_message.emit("Nothing in the selection has audio")
            return

        muted = audio[0].muted
        try:
            self.project.edit(
                "Unmute clip" if muted else "Mute clip",
                lambda t: ops.set_clip_muted(t, clips, not muted),
            )
        except TimelineError as exc:
            self.status_message.emit(str(exc))

    def toggle_reverse_selection(self) -> None:
        clips = self.project.selected_clips()
        if not clips:
            self.status_message.emit("Select a clip first")
            return

        backwards = not clips[0].reversed
        try:
            self.project.edit(
                "Reverse clip" if backwards else "Play forwards",
                lambda t: ops.set_reversed(t, clips, backwards),
            )
        except TimelineError as exc:
            self.status_message.emit(str(exc))

    def select_all(self) -> None:
        self.project.set_selection(
            [clip.clip_id for clip in self.project.timeline.all_clips()]
        )

    # -- shuttle ---------------------------------------------------------------

    def shuttle_forward(self) -> None:
        """L steps up through the speeds, as it does in every other NLE."""
        self._shuttle(1)

    def shuttle_back(self) -> None:
        self._shuttle(-1)

    def _shuttle(self, direction: int) -> None:
        if self._shuttle_direction != direction:
            self._shuttle_direction, self._shuttle_index = direction, 0
        elif self._shuttle_index < len(SHUTTLE_SPEEDS) - 1:
            self._shuttle_index += 1
        self.engine.play(direction * SHUTTLE_SPEEDS[self._shuttle_index])
