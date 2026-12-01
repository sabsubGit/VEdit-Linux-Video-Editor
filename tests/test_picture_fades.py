"""Fading a shot up from black and down to it.

The claim worth testing is that the viewer and the export darken the same frame
by the same amount, so the heart of this file renders a white clip and reads the
brightness of every frame back out of the real output.
"""

from __future__ import annotations

import subprocess

import pytest

from vedit.core.timebase import TimeBase
from vedit.media.probe import probe
from vedit.render.graph import _picture_fade, Piece, build_command
from vedit.render.presets import preset_by_key
from vedit.timeline import ops
from vedit.timeline.model import Clip, Timeline
from vedit.timeline.titles import Title


class Pool:
    def __init__(self, infos):
        self._by_id = {info.media_id: info for info in infos}

    def info_for(self, media_id):
        return self._by_id.get(media_id)


def clip(length=60, **extra) -> Clip:
    return Clip(media_id="m", src_in=0, src_out=length, tl_start=0, src_length=length,
                kind="video", **extra)


class TestTheLevel:
    def test_it_rises_over_the_fade_in_and_falls_over_the_fade_out(self):
        shot = clip(60, fade_in=10, fade_out=20)
        assert shot.fade_level_at(0) == 0.0
        assert shot.fade_level_at(5) == 0.5
        assert shot.fade_level_at(10) == 1.0
        assert shot.fade_level_at(39) == 1.0
        assert shot.fade_level_at(50) == 0.5
        assert shot.fade_level_at(59) == pytest.approx(1 / 20)

    def test_a_clip_without_fades_is_never_darkened(self):
        shot = clip(60)
        assert {shot.fade_level_at(f) for f in range(60)} == {1.0}

    def test_it_follows_the_clip_along_the_timeline(self):
        shot = clip(60, fade_in=10)
        shot.tl_start = 300
        assert shot.fade_level_at(305) == 0.5

    def test_a_title_has_no_fade(self):
        timeline = Timeline.default(TimeBase(30))
        title = Clip(media_id="", src_in=0, src_out=60, tl_start=0, src_length=60,
                     kind="video", title=Title())
        timeline.video_tracks[1].insert(title)
        assert ops.set_clip_fade(timeline, title, "in", 10) == 0
        assert not title.fades_picture


class TestTheFilterClause:
    def piece(self, offset, frames, **fades) -> Piece:
        return Piece(0, 0.0, frames / 30, frames / 30, clip_offset=offset,
                     clip_frames=60, **fades)

    def test_no_fade_adds_nothing(self):
        assert _picture_fade(self.piece(0, 60), 30) == ""

    def test_a_whole_clip_fades_at_its_two_ends(self):
        assert _picture_fade(self.piece(0, 60, vfade_in=10, vfade_out=20), 30) == (
            "fade=t=in:s=0:n=10,fade=t=out:s=40:n=20,"
        )

    def test_a_piece_clear_of_both_fades_is_left_alone(self):
        assert _picture_fade(self.piece(15, 20, vfade_in=10, vfade_out=20), 30) == ""

    def test_a_piece_starting_inside_a_fade_is_padded_faded_and_trimmed(self):
        """ffmpeg's fade cannot begin partway through; see `_picture_fade`."""
        assert _picture_fade(self.piece(4, 56, vfade_in=10), 30) == (
            "tpad=start=4,fade=t=in:s=0:n=10,trim=start_frame=4,setpts=PTS-STARTPTS,"
        )
        assert _picture_fade(self.piece(50, 10, vfade_out=20), 30) == (
            "tpad=start=10,fade=t=out:s=0:n=20,trim=start_frame=10,setpts=PTS-STARTPTS,"
        )


@pytest.fixture(scope="module")
def white(tmp_path_factory):
    path = tmp_path_factory.mktemp("fades") / "white.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=320x180:d=3:r=30",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)],
        check=True, capture_output=True,
    )
    return probe(path)


def brightness(path) -> list[float]:
    """Mean luma of every frame, scaled so black is 0 and white is 1."""
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf",
         "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    values = [float(line.split("=")[1]) for line in result.stdout.splitlines() if "YAVG" in line]
    # Limited-range video: black is 16 and white is 235.
    return [max(0.0, min(1.0, (value - 16) / (235 - 16))) for value in values]


def render(timeline, info, path):
    preset = preset_by_key("h264_mp4").with_quality(12).with_size(320, 180)
    args = build_command(timeline, Pool([info]), preset, path, progress_to_stdout=False)
    subprocess.run(args, check=True, capture_output=True)
    return brightness(path)


@pytest.mark.slow
class TestARealRender:
    def test_every_frame_is_as_dark_as_the_model_says(self, white, tmp_path):
        timeline = Timeline.default(TimeBase(30))
        (shot,) = [c for c in ops.append_media(timeline, white) if c.kind == "video"]
        ops.set_clip_fade(timeline, shot, "in", 20)
        ops.set_clip_fade(timeline, shot, "out", 30)

        seen = render(timeline, white, tmp_path / "out.mp4")
        assert len(seen) == shot.duration
        for frame, level in enumerate(seen):
            assert level == pytest.approx(shot.fade_level_at(frame), abs=0.03), frame
        assert seen[0] < 0.03 and seen[45] > 0.97

    def test_a_clip_cut_in_two_by_a_lane_above_does_not_restart_its_fade(
        self, white, tmp_path
    ):
        """The upper clip hides frames 0-7, so the lower one is first seen eight
        frames into its fade in — and must already be that bright."""
        timeline = Timeline.default(TimeBase(30))
        (shot,) = [c for c in ops.append_media(timeline, white) if c.kind == "video"]
        ops.set_clip_fade(timeline, shot, "in", 20)
        ops.set_clip_fade(timeline, shot, "out", 30)

        cover = shot.with_new_id()
        cover.link_id = None
        cover.src_in, cover.src_out, cover.tl_start = 0, 8, 0
        cover.fade_in = cover.fade_out = 0
        timeline.video_tracks[1].insert(cover)
        tail = cover.with_new_id()
        tail.tl_start = shot.duration - 8
        timeline.video_tracks[1].insert(tail)

        seen = render(timeline, white, tmp_path / "cut.mp4")
        assert len(seen) == shot.duration
        for frame in range(8):
            assert seen[frame] > 0.97, "the covering clip is not faded"
        for frame in range(8, shot.duration - 8):
            assert seen[frame] == pytest.approx(shot.fade_level_at(frame), abs=0.03), frame
        assert seen[8] == pytest.approx(8 / 20, abs=0.03)


class TestTheViewer:
    def test_the_engine_hands_the_surface_the_level_for_the_frame(self, qt_app, tmp_path,
                                                                 monkeypatch, white):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        from vedit.core.project import Project
        from vedit.player.engine import PlaybackEngine
        from vedit.player.surface import VideoSurface

        project = Project()
        info = project.import_paths([white.path])[0]
        project.edit("Add", lambda t: ops.append_media(t, info))
        shot = next(c for c in project.timeline.all_clips() if c.kind == "video")
        project.edit("Fade", lambda t: ops.set_clip_fade(t, shot, "in", 20))
        surface = VideoSurface()
        engine = PlaybackEngine(project, surface)
        try:
            shot = next(c for c in project.timeline.all_clips() if c.kind == "video")
            for frame in (0, 5, 10, 20, 40):
                engine._apply_picture(frame)
                assert surface._fade == pytest.approx(shot.fade_level_at(frame))
            engine._apply_picture(shot.duration + 50)
            assert surface._fade == 1.0, "a gap is not a faded clip"
        finally:
            engine.stop()
            project.undo.mark_clean()
            project.shutdown()

    def test_a_faded_frame_is_painted_darker(self, qt_app):
        from PySide6.QtGui import QColor, QImage

        from vedit.player.surface import VideoSurface

        surface = VideoSurface()
        surface.resize(320, 180)
        surface.set_frame_size(320, 180)
        image = QImage(320, 180, QImage.Format_RGB32)
        image.fill(QColor("white"))
        surface.set_image(image)

        def centre():
            return surface.grab().toImage().pixelColor(160, 90).red()

        assert centre() == 255
        surface.set_fade(0.5)
        assert centre() == pytest.approx(128, abs=2)
        surface.set_fade(0.0)
        assert centre() == 0


class TestTheHandles:
    @pytest.fixture
    def canvas(self, qt_app, tmp_path, monkeypatch, white):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        from vedit.core.project import Project
        from vedit.timeline.view import TimelineCanvas

        project = Project()
        info = project.import_paths([white.path])[0]
        project.edit("Add", lambda t: ops.append_media(t, info))
        made = TimelineCanvas(project, picture_fades=True)
        made.resize(1200, 500)
        made.px_per_frame = 8.0
        yield made
        project.undo.mark_clean()
        project.shutdown()

    def rect_of(self, canvas, kind):
        for track, top, height in canvas.track_rows():
            for found in track.clips:
                if found.kind == kind:
                    return found, canvas.clip_rect(found, top, height)

    def test_a_video_clip_offers_them_at_its_top_corners(self, canvas):
        from PySide6.QtCore import QPoint

        from vedit.timeline.view import Zone

        shot, rect = self.rect_of(canvas, "video")
        top = int(rect.top()) + 5
        # Not until it is selected: an unselected clip's corner is its trim edge.
        assert canvas.hit_test(QPoint(int(rect.left()) + 5, top)).zone is Zone.IN
        canvas.project.set_selection([shot.clip_id])
        assert canvas.hit_test(QPoint(int(rect.left()) + 5, top)).zone is Zone.FADE_IN
        assert canvas.hit_test(QPoint(int(rect.right()) - 5, top)).zone is Zone.FADE_OUT
        assert canvas.hit_test(QPoint(int(rect.center().x()), top)).zone is Zone.BODY

    def test_the_handle_at_the_end_of_a_fade_can_be_picked_up(self, canvas):
        """It used to be drawn there and only grabbable back at the corner."""
        from PySide6.QtCore import QPoint

        from vedit.timeline.view import Zone

        shot, rect = self.rect_of(canvas, "video")
        canvas.project.edit("Fade", lambda t: ops.set_clip_fade(t, shot, "in", 20))
        shot, rect = self.rect_of(canvas, "video")
        canvas.project.set_selection([shot.clip_id])
        at_handle = QPoint(int(rect.left() + 20 * canvas.px_per_frame), int(rect.top()) + 5)
        assert canvas.hit_test(at_handle).zone is Zone.FADE_IN

    def test_they_are_not_offered_where_the_page_did_not_ask(self, canvas):
        from PySide6.QtCore import QPoint

        from vedit.timeline.view import Zone

        canvas.picture_fades = False
        shot, rect = self.rect_of(canvas, "video")
        canvas.project.set_selection([shot.clip_id])
        hit = canvas.hit_test(QPoint(int(rect.left()) + 5, int(rect.top()) + 5))
        assert hit.zone not in (Zone.FADE_IN, Zone.FADE_OUT)

    def test_the_dots_are_painted_only_on_the_selected_clip(self, canvas):
        from vedit import theme

        shot, rect = self.rect_of(canvas, "video")

        def dot_pixels():
            image = canvas.grab().toImage()
            return sum(
                1
                for x in range(int(rect.left()), int(rect.left()) + 14)
                for y in range(int(rect.top()), int(rect.top()) + 14)
                if image.pixelColor(x, y) == theme.FADE_CURVE
            )

        assert dot_pixels() == 0
        canvas.project.set_selection([shot.clip_id])
        assert dot_pixels() > 20
        canvas.project.set_selection([])
        assert dot_pixels() == 0

    def test_the_menu_sets_and_clears_a_fade(self, canvas):
        shot, _ = self.rect_of(canvas, "video")
        menu = canvas.build_clip_menu(shot)
        fade = next(a.menu() for a in menu.actions() if a.text() == "Fade")
        fade_in = next(a.menu() for a in fade.actions() if a.text() == "Fade In from Black")
        next(a for a in fade_in.actions() if a.text() == "1 second").trigger()
        shot, _ = self.rect_of(canvas, "video")
        assert shot.fade_in == 30

        fade = next(a.menu() for a in canvas.build_clip_menu(shot).actions() if a.text() == "Fade")
        next(a for a in fade.actions() if a.text() == "Clear Fades").trigger()
        shot, _ = self.rect_of(canvas, "video")
        assert not shot.has_fades


# -- the shape of a fade -------------------------------------------------------


class TestShapes:
    def test_bending_changes_the_middle_and_leaves_the_ends(self):
        from vedit.timeline.model import FADE_SHAPES

        middles = []
        for shape in sorted(FADE_SHAPES):
            shot = clip(60, fade_in=20, fade_in_shape=shape)
            assert shot.fade_level_at(0) == 0.0 and shot.fade_level_at(20) == 1.0
            middles.append(shot.fade_level_at(10))
        assert middles == sorted(middles, reverse=True), "each bend sits lower than the last"
        assert middles[2] == 0.5, "the middle one is the straight line"
        assert middles[3] == 0.25 and middles[4] == 0.125

    def test_an_unknown_shape_is_refused(self):
        from vedit.timeline.model import TimelineError

        with pytest.raises(TimelineError):
            clip(60, fade_in=10, fade_in_shape=7)

    def test_setting_one_clamps_to_the_shapes_there_are(self):
        timeline = Timeline.default(TimeBase(30))
        shot = clip(60, fade_in=10)
        timeline.video_tracks[0].insert(shot)
        assert ops.set_clip_fade_shape(timeline, shot, "in", 9) == 2
        assert ops.set_clip_fade_shape(timeline, shot, "out", -9) == -2
        assert (shot.fade_in_shape, shot.fade_out_shape) == (2, -2)
        ops.clear_clip_fades(timeline, [shot])
        assert (shot.fade_in_shape, shot.fade_out_shape) == (0, 0)

    def test_a_straight_fade_keeps_the_filter_it_always_used(self):
        piece = Piece(0, 0.0, 2.0, 2.0, clip_frames=60, vfade_in=10)
        assert _picture_fade(piece, 30) == "fade=t=in:s=0:n=10,"

    def test_a_bent_one_uses_eq_and_carries_the_piece_offset(self):
        piece = Piece(0, 0.0, 1.0, 1.0, clip_offset=4, clip_frames=60,
                      vfade_in=10, fade_in_shape=1)
        clause = _picture_fade(piece, 30)
        assert clause.startswith("eq=contrast='pow(clip((n+4)/10,0,1),2.000000)'")
        assert "eval=frame" in clause and "tpad" not in clause

    def test_the_audio_export_names_the_matching_curve(self):
        from vedit.render.graph import _shaping

        straight = Piece(0, 0.0, 2.0, 2.0, fade_in=0.5, fade_out=0.5)
        assert "curve" not in _shaping(straight)
        bent = Piece(0, 0.0, 2.0, 2.0, fade_in=0.5, fade_out=0.5,
                     fade_in_shape=1, fade_out_shape=-2)
        assert ":d=0.500000:curve=qua" in _shaping(bent)
        assert _shaping(bent).endswith(":curve=cbr")

    def test_the_audio_preview_follows_the_same_power(self):
        import numpy as np

        from vedit.player.audio import envelope

        curve = envelope(100, offset=0, length=1000, fade_in=100, fade_out=0,
                         gain=1.0, fade_in_power=2.0)
        assert curve[50] == pytest.approx(0.25)
        assert curve[0] == 0.0 and not np.isnan(curve).any()
        tail = envelope(100, offset=900, length=1000, fade_in=0, fade_out=100,
                        gain=1.0, fade_out_power=0.5)
        assert tail[50] == pytest.approx(0.5 ** 0.5, abs=1e-3)
        # Past the end of the clip the ramp goes negative; a root of that must
        # come out as silence, not as NaN.
        beyond = envelope(10, offset=1000, length=1000, fade_in=0, fade_out=100,
                          gain=1.0, fade_out_power=0.5)
        assert not np.isnan(beyond).any() and beyond.max() == 0.0

    def test_it_survives_a_save_and_a_straight_one_writes_nothing(self, tmp_path, white):
        import json

        from vedit.core.projectfile import load_project, save_project

        timeline = Timeline.default(TimeBase(30))
        (shot,) = [c for c in ops.append_media(timeline, white) if c.kind == "video"]
        ops.set_clip_fade(timeline, shot, "in", 20)
        ops.set_clip_fade_shape(timeline, shot, "in", 2)
        path = save_project(tmp_path / "p.vedit", timeline, [white])
        stored = json.loads(path.read_text())["tracks"][0]["clips"][0]
        assert stored["fade_in_shape"] == 2 and "fade_out_shape" not in stored
        loaded = load_project(path).timeline.video_tracks[0].clips[0]
        assert (loaded.fade_in, loaded.fade_in_shape, loaded.fade_out_shape) == (20, 2, 0)


@pytest.mark.slow
class TestABentRender:
    @pytest.mark.parametrize("shape", [-2, -1, 1, 2])
    def test_the_picture_follows_the_bent_line(self, white, tmp_path, shape):
        timeline = Timeline.default(TimeBase(30))
        (shot,) = [c for c in ops.append_media(timeline, white) if c.kind == "video"]
        ops.set_clip_fade(timeline, shot, "in", 24)
        ops.set_clip_fade(timeline, shot, "out", 30)
        ops.set_clip_fade_shape(timeline, shot, "in", shape)
        ops.set_clip_fade_shape(timeline, shot, "out", -shape)

        seen = render(timeline, white, tmp_path / f"bent{shape}.mp4")
        assert len(seen) == shot.duration
        for frame, level in enumerate(seen):
            assert level == pytest.approx(shot.fade_level_at(frame), abs=0.03), frame
        # And it really is bent: halfway up the fade in is not half brightness.
        assert abs(seen[12] - 0.5) > 0.15

    def test_a_bent_fade_cut_by_a_lane_above_carries_on_where_it_was(self, white, tmp_path):
        timeline = Timeline.default(TimeBase(30))
        (shot,) = [c for c in ops.append_media(timeline, white) if c.kind == "video"]
        ops.set_clip_fade(timeline, shot, "in", 24)
        ops.set_clip_fade_shape(timeline, shot, "in", 1)
        cover = shot.with_new_id()
        cover.link_id = None
        cover.src_in, cover.src_out, cover.tl_start = 0, 8, 0
        cover.fade_in = cover.fade_in_shape = 0
        timeline.video_tracks[1].insert(cover)

        seen = render(timeline, white, tmp_path / "bentcut.mp4")
        for frame in range(8, 40):
            assert seen[frame] == pytest.approx(shot.fade_level_at(frame), abs=0.03), frame

    def test_the_sound_follows_the_same_line(self, tmp_path):
        """A constant tone, faded, read back as samples and compared with what
        the preview's own envelope would have played."""
        import struct

        import numpy as np

        from vedit.player.audio import envelope
        from vedit.timeline.model import fade_power

        source = tmp_path / "tone.wav"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.5:s=48000:d=2",
             "-f", "lavfi", "-i", "color=c=black:s=64x64:r=30:d=2", "-shortest",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             "-c:a", "pcm_s16le", str(tmp_path / "tone.mov")],
            check=True, capture_output=True,
        )
        info = probe(tmp_path / "tone.mov")
        timeline = Timeline.default(TimeBase(30))
        sound = next(c for c in ops.append_media(timeline, info) if c.kind == "audio")
        ops.set_clip_fade(timeline, sound, "in", 30)
        ops.set_clip_fade(timeline, sound, "out", 15)
        ops.set_clip_fade_shape(timeline, sound, "in", 2)
        ops.set_clip_fade_shape(timeline, sound, "out", -1)

        output = tmp_path / "out.mov"
        preset = preset_by_key("prores_mov").with_size(64, 64)
        subprocess.run(
            build_command(timeline, Pool([info]), preset, output, progress_to_stdout=False),
            check=True, capture_output=True,
        )
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(output), "-map", "0:a:0", "-ac", "1",
             "-f", "f32le", "-"], capture_output=True, check=True,
        ).stdout
        heard = np.array(struct.unpack(f"<{len(raw) // 4}f", raw), dtype=np.float32) / 0.5

        total = len(heard)
        per_frame = 48000 // 30
        expected = envelope(
            total, offset=0, length=sound.duration * per_frame,
            fade_in=30 * per_frame, fade_out=15 * per_frame, gain=1.0,
            fade_in_power=fade_power(2), fade_out_power=fade_power(-1),
        )
        for at in (0.1, 0.25, 0.5, 0.75, 0.9):
            index = int(30 * per_frame * at)
            assert heard[index] == pytest.approx(expected[index], abs=0.01), f"fade in {at}"
            index = sound.duration * per_frame - int(15 * per_frame * at) - 1
            assert heard[index] == pytest.approx(expected[index], abs=0.01), f"fade out {at}"
        assert heard[total // 2] == pytest.approx(1.0, abs=0.01)


class TestTheBendHandle:
    @pytest.fixture
    def canvas(self, qt_app, tmp_path, monkeypatch, white):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        from vedit.core.project import Project
        from vedit.timeline.view import TimelineCanvas

        project = Project()
        info = project.import_paths([white.path])[0]
        project.edit("Add", lambda t: ops.append_media(t, info))
        made = TimelineCanvas(project, picture_fades=True)
        made.resize(1200, 500)
        made.px_per_frame = 8.0
        made.show()
        qt_app.processEvents()
        yield made
        project.undo.mark_clean()
        project.shutdown()

    def shot(self, canvas):
        for track, top, height in canvas.track_rows():
            for found in track.clips:
                if found.kind == "video":
                    return found, canvas.clip_rect(found, top, height)

    def drag(self, qt_app, canvas, start, end):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent

        def send(kind, at, button, buttons):
            qt_app.sendEvent(canvas, QMouseEvent(kind, QPointF(at), QPointF(canvas.mapToGlobal(at)),
                                                 button, buttons, Qt.NoModifier))
        send(QEvent.MouseButtonPress, start, Qt.LeftButton, Qt.LeftButton)
        send(QEvent.MouseMove, end, Qt.NoButton, Qt.LeftButton)
        send(QEvent.MouseButtonRelease, end, Qt.LeftButton, Qt.NoButton)

    def test_it_appears_once_there_is_a_fade_wide_enough(self, canvas):
        found, rect = self.shot(canvas)
        canvas.project.set_selection([found.clip_id])
        assert canvas._shape_handle(found, rect, "in") is None, "no fade yet"
        canvas.project.edit("Fade", lambda t: ops.set_clip_fade(t, found, "in", 2))
        found, rect = self.shot(canvas)
        assert canvas._shape_handle(found, rect, "in") is None, "16 px is too narrow"
        canvas.project.edit("Fade", lambda t: ops.set_clip_fade(t, found, "in", 20))
        found, rect = self.shot(canvas)
        assert canvas._shape_handle(found, rect, "in") is not None

    def test_dragging_it_down_bends_the_fade_and_up_bends_it_back(self, qt_app, canvas):
        from PySide6.QtCore import QPoint

        from vedit.timeline.view import Zone

        found, _ = self.shot(canvas)
        canvas.project.edit("Fade", lambda t: ops.set_clip_fade(t, found, "in", 20))
        found, rect = self.shot(canvas)
        canvas.project.set_selection([found.clip_id])

        handle = canvas._shape_handle(found, rect, "in").toPoint()
        assert canvas.hit_test(handle).zone is Zone.FADE_IN_SHAPE

        self.drag(qt_app, canvas, handle, handle + QPoint(0, 30))
        found, rect = self.shot(canvas)
        assert found.fade_in_shape == 2, "dragged to the bottom: the strongest slow start"
        assert canvas.project.undo.undo_label == "Fade in shape"

        handle = canvas._shape_handle(found, rect, "in").toPoint()
        self.drag(qt_app, canvas, handle, handle + QPoint(0, -60))
        found, _ = self.shot(canvas)
        assert found.fade_in_shape == -2

    def test_the_length_handle_still_takes_the_corner(self, canvas):
        from PySide6.QtCore import QPoint

        from vedit.timeline.view import Zone

        found, _ = self.shot(canvas)
        canvas.project.edit("Fade", lambda t: ops.set_clip_fade(t, found, "in", 20))
        found, rect = self.shot(canvas)
        canvas.project.set_selection([found.clip_id])
        end = QPoint(int(rect.left() + 20 * canvas.px_per_frame), int(rect.top()) + 5)
        assert canvas.hit_test(end).zone is Zone.FADE_IN

    def test_the_menu_offers_the_shapes_once_there_is_a_fade(self, canvas):
        found, _ = self.shot(canvas)

        def fade_in_menu():
            current, _ = self.shot(canvas)
            fade = next(a.menu() for a in canvas.build_clip_menu(current).actions()
                        if a.text() == "Fade")
            return next(a.menu() for a in fade.actions() if a.text() == "Fade In from Black")

        assert "Slow start" not in [a.text() for a in fade_in_menu().actions()]
        canvas.project.edit("Fade", lambda t: ops.set_clip_fade(t, found, "in", 20))
        next(a for a in fade_in_menu().actions() if a.text() == "Slow start").trigger()
        assert self.shot(canvas)[0].fade_in_shape == 1
        checked = [a.text() for a in fade_in_menu().actions() if a.isChecked()]
        assert "Slow start" in checked
