"""Still images laid over the picture: their size, their place, their transparency.

The preview draws them with QPainter and the export places them with ffmpeg's
`overlay`. Both read one rectangle from `timeline/placement.py`, and the tests
that matter render a real file and look at where the image landed.
"""

from __future__ import annotations

import subprocess

import pytest

from vedit.core.project import Project
from vedit.core.timebase import TimeBase
from vedit.media.probe import probe
from vedit.timeline import ops
from vedit.timeline.model import Timeline, TimelineError
from vedit.timeline.placement import (
    CENTRED, MAX_SCALE, MIN_SCALE, Placement, PlacementError, fill_scale, placed_rect,
)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    root = tmp_path_factory.mktemp("overlay")
    # White video; a 400x400 PNG that is a solid red disc on a transparent ground.
    ffmpeg("-f", "lavfi", "-i", "color=c=white:s=640x360:r=30", "-f", "lavfi", "-i", "sine=f=440",
           "-t", "4", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
           "-c:a", "aac", str(root / "white.mp4"))
    ffmpeg("-f", "lavfi", "-i",
           "color=c=red:s=400x400,format=rgba,"
           "geq=r='255':g='0':b='0':a='if(lt(hypot(X-200,Y-200),190),255,0)'",
           "-frames:v", "1", str(root / "disc.png"))
    ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=800x400", "-frames:v", "1", str(root / "wide.jpg"))
    return root


class Pool:
    def __init__(self, infos):
        self._by_id = {info.media_id: info for info in infos}

    def info_for(self, media_id):
        return self._by_id.get(media_id)


class TestWhereItLands:
    def test_at_full_size_the_whole_image_just_fits(self):
        rect = placed_rect(CENTRED, (800, 400), (1920, 1080))
        assert (rect.x, rect.width) == (0, 1920)
        assert rect.height == 960 and rect.y == 60, "letterboxed, like a shot"

    def test_scale_shrinks_it_about_its_centre(self):
        rect = placed_rect(Placement(scale=0.5), (400, 400), (1920, 1080))
        assert (rect.width, rect.height) == (540, 540)
        assert rect.x + rect.width / 2 == 960 and rect.y + rect.height / 2 == 540

    def test_position_is_a_fraction_of_the_frame(self):
        rect = placed_rect(Placement(scale=0.5, x=0.25, y=-0.25), (400, 400), (1920, 1080))
        assert rect.x + rect.width / 2 == 960 + 480
        assert rect.y + rect.height / 2 == 540 - 270

    def test_it_is_the_same_in_proportion_at_any_output_size(self):
        place = Placement(scale=0.3, x=0.35, y=-0.3)
        big = placed_rect(place, (400, 400), (3840, 2160))
        small = placed_rect(place, (400, 400), (640, 360))
        assert big.x / 3840 == pytest.approx(small.x / 640)
        assert big.width / 3840 == pytest.approx(small.width / 640)

    def test_fill_is_the_size_that_leaves_no_bars(self):
        scale = fill_scale((400, 400), (1920, 1080))
        rect = placed_rect(Placement(scale=scale), (400, 400), (1920, 1080))
        assert rect.width == pytest.approx(1920) and rect.height >= 1080

    def test_values_out_of_range_are_refused_and_drags_are_clamped(self):
        with pytest.raises(PlacementError):
            Placement(scale=0.0)
        with pytest.raises(PlacementError):
            Placement(x=4.0)
        assert CENTRED.moved(scale=99).scale == MAX_SCALE
        assert CENTRED.moved(scale=0).scale == MIN_SCALE
        assert CENTRED.moved(dx=9).x == 1.5


class TestAnImageIsNotAShot:
    @pytest.fixture
    def timeline(self, files):
        made = Timeline.default(TimeBase(30))
        ops.append_media(made, probe(files / "white.mp4"))
        ops.place_media(made, probe(files / "disc.png"), 30, track=made.video_tracks[1])
        return made

    def test_it_is_marked_when_it_is_placed(self, timeline):
        (image,) = [c for c in timeline.all_clips() if c.still]
        assert image.is_overlay and image.place == CENTRED

    def test_the_shot_under_it_is_still_the_picture(self, timeline):
        assert timeline.video_clip_at(60).name == "white.mp4"
        assert [c.name for c in timeline.stills_at(60)] == ["disc.png"]
        assert timeline.stills_at(10) == []

    def test_it_takes_a_placement_and_a_shot_does_not(self, timeline):
        image = next(c for c in timeline.all_clips() if c.still)
        shot = timeline.video_clip_at(60)
        place = Placement(scale=0.25, x=0.3)
        assert ops.set_placement(timeline, [image, shot], place) == [image]
        assert image.place == place and shot.place == CENTRED

    def test_it_fades_but_only_in_a_straight_line(self, timeline):
        image = next(c for c in timeline.all_clips() if c.still)
        assert ops.set_clip_fade(timeline, image, "in", 15) == 15
        assert image.fade_level_at(image.tl_start + 5) == pytest.approx(1 / 3)
        assert ops.set_clip_fade_shape(timeline, image, "in", 2) == 0
        assert image.fade_in_shape == 0

    def test_it_cannot_be_dissolved_into(self, timeline):
        image = next(c for c in timeline.all_clips() if c.still)
        with pytest.raises(TimelineError, match="fade it in"):
            ops.set_dissolve(timeline, image, 10)

    def test_its_size_and_place_survive_a_save(self, timeline, files, tmp_path):
        import json

        from vedit.core.projectfile import load_project, save_project

        image = next(c for c in timeline.all_clips() if c.still)
        ops.set_placement(timeline, [image], Placement(scale=0.3, x=0.35, y=-0.3))
        path = save_project(tmp_path / "p.vedit", timeline,
                            [probe(files / "white.mp4"), probe(files / "disc.png")])
        loaded = next(c for c in load_project(path).timeline.all_clips() if c.still)
        assert loaded.place == Placement(scale=0.3, x=0.35, y=-0.3)

        # A project saved before images were overlays carries no flag at all.
        payload = json.loads(path.read_text())
        for track in payload["tracks"]:
            for stored in track["clips"]:
                stored.pop("still", None)
                stored.pop("place", None)
        path.write_text(json.dumps(payload))
        old = [c for c in load_project(path).timeline.all_clips() if c.still]
        assert len(old) == 1 and old[0].place == CENTRED


def colour_at(output, seconds, x, y, size=(640, 360)):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(output), "-frames:v", "1",
         "-vf", f"scale={size[0]}:{size[1]}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True).stdout
    offset = (y * size[0] + x) * 3
    return tuple(raw[offset:offset + 3])


@pytest.mark.slow
class TestTheExport:
    def render(self, files, tmp_path, place, *, fade=0, size=(640, 360)):
        from vedit.render.graph import build_command
        from vedit.render.presets import preset_by_key

        white, disc = probe(files / "white.mp4"), probe(files / "disc.png")
        timeline = Timeline.default(TimeBase(30))
        ops.append_media(timeline, white)
        (image,) = ops.place_media(timeline, disc, 30, track=timeline.video_tracks[1])
        ops.set_placement(timeline, [image], place)
        if fade:
            ops.set_clip_fade(timeline, image, "in", fade)
        output = tmp_path / "out.mp4"
        args = build_command(timeline, Pool([white, disc]),
                             preset_by_key("h264_mp4").with_quality(10).with_size(*size),
                             output, progress_to_stdout=False)
        subprocess.run(args, check=True, capture_output=True)
        return output

    def test_the_image_is_where_its_placement_says_and_see_through_elsewhere(
        self, files, tmp_path
    ):
        place = Placement(scale=0.5, x=0.25, y=-0.1)
        output = self.render(files, tmp_path, place)
        rect = placed_rect(place, (400, 400), (640, 360))
        centre = (round(rect.x + rect.width / 2), round(rect.y + rect.height / 2))

        r, g, b = colour_at(output, 2.0, *centre)
        assert r > 200 and g < 60 and b < 60, "the disc, in the middle of its rectangle"
        # The PNG's corner is transparent: inside the image's rectangle, but
        # the white video has to show through it.
        corner = (round(rect.x + 4), round(rect.y + 4))
        assert min(colour_at(output, 2.0, *corner)) > 200, "transparent corner shows the video"
        assert min(colour_at(output, 2.0, 40, 300)) > 200, "nothing anywhere else"
        assert min(colour_at(output, 0.5, *centre)) > 200, "and not before the image starts"

    def test_it_fades_in_on_its_transparency(self, files, tmp_path):
        place = Placement(scale=0.5)
        output = self.render(files, tmp_path, place, fade=30)
        # Half way through a one-second fade: half red over white.
        r, g, b = colour_at(output, 1.5, 320, 180)
        assert r > 200 and 90 < g < 170 and 90 < b < 170
        r, g, b = colour_at(output, 2.5, 320, 180)
        assert g < 60 and b < 60, "fully in"

    def test_a_timeline_without_images_builds_the_command_it_always_did(self, files, tmp_path):
        from vedit.render.graph import build_command
        from vedit.render.presets import preset_by_key

        white = probe(files / "white.mp4")
        timeline = Timeline.default(TimeBase(30))
        ops.append_media(timeline, white)
        args = build_command(timeline, Pool([white]), preset_by_key("h264_mp4"),
                             tmp_path / "x.mp4", progress_to_stdout=False)
        graph = args[args.index("-filter_complex") + 1]
        assert "overlay=" not in graph and "format=rgba" not in graph


class TestTheViewer:
    @pytest.fixture
    def project(self, qt_app, tmp_path, monkeypatch, files):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        made = Project()
        white = made.import_paths([files / "white.mp4"])[0]
        disc = made.import_paths([files / "disc.png"])[0]
        made.edit("Add", lambda t: ops.append_media(t, white))
        made.edit("Add", lambda t: ops.place_media(t, disc, 0, track=t.video_tracks[1]))
        yield made
        made.undo.mark_clean()
        made.shutdown()

    def surface_for(self, project):
        from PySide6.QtGui import QColor, QImage

        from vedit.player.engine import PlaybackEngine
        from vedit.player.surface import VideoSurface

        surface = VideoSurface()
        surface.resize(640, 360)
        engine = PlaybackEngine(project, surface)
        white = QImage(640, 360, QImage.Format_RGB32)
        white.fill(QColor("white"))
        surface.set_image(white)
        return surface, engine

    def test_it_is_drawn_where_the_export_puts_it_with_its_transparency(self, project):
        surface, engine = self.surface_for(project)
        try:
            image = next(c for c in project.timeline.all_clips() if c.still)
            place = Placement(scale=0.5, x=0.25, y=-0.1)
            project.edit("Place", lambda t: ops.set_placement(t, [image], place))
            engine._apply_picture(30)
            shot = surface.grab().toImage()
            rect = placed_rect(place, (400, 400), (640, 360))
            centre = shot.pixelColor(round(rect.x + rect.width / 2), round(rect.y + rect.height / 2))
            assert centre.red() > 240 and centre.green() < 20
            corner = shot.pixelColor(round(rect.x + 4), round(rect.y + 4))
            assert min(corner.red(), corner.green(), corner.blue()) > 240, "see-through corner"
            assert surface.still_rect((400, 400), place).width() == pytest.approx(rect.width, abs=1)
        finally:
            engine.stop()

    def test_its_fade_is_how_see_through_it_is(self, project):
        surface, engine = self.surface_for(project)
        try:
            image = next(c for c in project.timeline.all_clips() if c.still)
            project.edit("Fade", lambda t: ops.set_clip_fade(t, image, "in", 30))
            engine._apply_picture(15)
            mid = surface.grab().toImage().pixelColor(320, 180)
            assert mid.red() > 240 and 100 < mid.green() < 155, "half red over white"
        finally:
            engine.stop()

    def test_a_drag_is_shown_before_it_is_committed(self, project):
        surface, engine = self.surface_for(project)
        try:
            image = next(c for c in project.timeline.all_clips() if c.still)
            engine._apply_picture(30)
            engine.preview_still(image.clip_id, Placement(scale=0.2, x=0.4, y=0.4))
            assert surface._stills[0][1].scale == 0.2
            assert image.place == CENTRED, "the model has not been touched"
            engine.preview_still(None)
            assert surface._stills[0][1] == CENTRED
        finally:
            engine.stop()


class TestDraggingItInTheViewer:
    @pytest.fixture
    def page(self, qt_app, tmp_path, monkeypatch, files):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        from vedit.app import MainWindow

        window = MainWindow(Project())
        window.resize(1400, 850)
        window.show()
        project = window.project
        white = project.import_paths([files / "white.mp4"])[0]
        disc = project.import_paths([files / "disc.png"])[0]
        project.edit("Add", lambda t: ops.append_media(t, white))
        project.edit("Add", lambda t: ops.place_media(t, disc, 0, track=t.video_tracks[1]))
        window.show_page(1)
        project.set_playhead(30)
        qt_app.processEvents()
        yield window
        project.undo.mark_clean()
        window.engine.stop()
        window.close()

    def drag(self, qt_app, overlay, start, end):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent

        def send(kind, at, button, buttons):
            qt_app.sendEvent(overlay, QMouseEvent(kind, QPointF(at), QPointF(overlay.mapToGlobal(at)),
                                                  button, buttons, Qt.NoModifier))
        send(QEvent.MouseButtonPress, start, Qt.LeftButton, Qt.LeftButton)
        send(QEvent.MouseMove, (start + end) / 2, Qt.NoButton, Qt.LeftButton)
        send(QEvent.MouseMove, end, Qt.NoButton, Qt.LeftButton)
        send(QEvent.MouseButtonRelease, end, Qt.LeftButton, Qt.NoButton)
        qt_app.processEvents()

    def image(self, window):
        return next(c for c in window.project.timeline.all_clips() if c.still)

    def test_a_corner_resizes_it_and_the_body_moves_it(self, qt_app, page):
        overlay = page.edit_page.reframe
        assert overlay.isVisible() and len(overlay._stills) == 1, "no tool has to be held"
        _, rect, _ = overlay._stills[0]

        inwards = rect.center() + (rect.bottomRight() - rect.center()) * 0.5
        self.drag(qt_app, overlay, rect.bottomRight(), inwards)
        assert self.image(page).place.scale == pytest.approx(0.5, abs=0.03)
        assert self.image(page).place.x == 0.0, "resized about its own centre"
        assert page.project.undo.undo_label == "Resize image"
        assert [c.name for c in page.project.selected_clips()] == ["disc.png"]

        _, rect, _ = overlay._stills[0]
        frame = page.edit_page.surface.frame_rect()
        from PySide6.QtCore import QPoint

        self.drag(qt_app, overlay, rect.center(), rect.center() + QPoint(frame.width() // 4, 0))
        assert self.image(page).place.x == pytest.approx(0.25, abs=0.01)
        assert page.project.undo.undo_label == "Move image"

    def test_a_click_that_moves_nothing_is_not_an_edit(self, qt_app, page):
        overlay = page.edit_page.reframe
        _, rect, _ = overlay._stills[0]
        before = page.project.undo.undo_label
        self.drag(qt_app, overlay, rect.center(), rect.center())
        assert page.project.undo.undo_label == before
        assert [c.name for c in page.project.selected_clips()] == ["disc.png"], "but it selects"

    def test_with_reframe_held_the_click_goes_to_the_shot(self, qt_app, page):
        from vedit.tools import Tool

        overlay = page.edit_page.reframe
        _, rect, _ = overlay._stills[0]
        page.edit_page.set_tool(Tool.REFRAME)
        qt_app.processEvents()
        assert overlay._still_at(rect.center()) is None

    def test_the_menu_sets_a_size_and_tucks_it_into_a_corner(self, qt_app, page):
        canvas = page.edit_page.timeline_panel.canvas

        def image_menu():
            menu = canvas.build_clip_menu(self.image(page))
            return next(a.menu() for a in menu.actions() if a.text() == "Image")

        texts = [a.text() for a in canvas.build_clip_menu(self.image(page)).actions()]
        assert "Image" in texts and "Picture" not in texts and "Dissolve In" not in texts

        next(a for a in image_menu().actions() if a.text() == "25%").trigger()
        assert self.image(page).place.scale == 0.25
        next(a for a in image_menu().actions() if a.text() == "Top Right").trigger()
        place = self.image(page).place
        rect = placed_rect(place, (400, 400), (1920, 1080))
        assert rect.x + rect.width == pytest.approx(1920 * (1 - 0.04), abs=1), "a margin from the edge"
        assert rect.y == pytest.approx(1920 * 0.04, abs=1)
        next(a for a in image_menu().actions() if a.text() == "Fill Frame").trigger()
        assert placed_rect(self.image(page).place, (400, 400), (1920, 1080)).width == pytest.approx(1920)
