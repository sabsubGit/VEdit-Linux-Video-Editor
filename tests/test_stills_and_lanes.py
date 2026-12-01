"""Still images, and which lane the other half of a dropped clip goes to."""

from __future__ import annotations

import subprocess
import time
from fractions import Fraction

import pytest

from vedit.core.project import Project
from vedit.core.timebase import TimeBase
from vedit.media.probe import STILL_SOURCE_SECONDS, probe
from vedit.timeline import ops
from vedit.timeline.model import Timeline, TimelineError


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    root = tmp_path_factory.mktemp("stills")
    ffmpeg("-f", "lavfi", "-i", "color=c=red:s=1200x800", "-frames:v", "1", str(root / "red.png"))
    ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=800x1000", "-frames:v", "1", str(root / "blue.jpg"))
    ffmpeg("-f", "lavfi", "-i", "color=c=white:s=640x360:r=30", "-f", "lavfi", "-i", "sine=f=440",
           "-t", "3", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
           "-c:a", "aac", str(root / "clip.mp4"))
    return root


@pytest.fixture
def project(qt_app, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    made = Project()
    yield made
    made.undo.mark_clean()
    made.shutdown()


def lanes(timeline):
    return {track.name: [clip.name for clip in track.clips] for track in timeline.tracks
            if track.clips}


class TestWhereTheOtherHalfGoes:
    def place(self, timeline, info, frame, lane):
        track = next(t for t in timeline.tracks if t.name == lane)
        return ops.place_media(timeline, info, frame, track=track)

    def test_a_shot_dropped_on_v2_over_another_puts_its_sound_on_a2(self, files):
        """It used to send the sound to A1, into the sound already there, and
        refuse the whole drop — so nothing could be put on V2 or V3 at all."""
        info = probe(files / "clip.mp4")
        timeline = Timeline.default(TimeBase(30))
        self.place(timeline, info, 0, "V1")
        self.place(timeline, info, 10, "V2")
        self.place(timeline, info, 20, "V3")
        assert lanes(timeline) == {
            "V1": ["clip.mp4"], "V2": ["clip.mp4"], "V3": ["clip.mp4"],
            "A1": ["clip.mp4"], "A2": ["clip.mp4"], "A3": ["clip.mp4"],
        }

    def test_a_pair_stays_linked_and_in_step(self, files):
        info = probe(files / "clip.mp4")
        timeline = Timeline.default(TimeBase(30))
        self.place(timeline, info, 0, "V1")
        picture, sound = self.place(timeline, info, 10, "V2")
        assert picture.link_id == sound.link_id is not None
        assert picture.tl_start == sound.tl_start == 10

    def test_if_the_matching_lane_is_taken_the_next_free_one_is_used(self, files):
        info = probe(files / "clip.mp4")
        timeline = Timeline.default(TimeBase(30))
        self.place(timeline, info, 0, "V1")      # sound on A1
        self.place(timeline, info, 0, "V2")      # sound on A2
        timeline.video_tracks[1].clips.clear()   # V2 is free again, A2 is not
        self.place(timeline, info, 10, "V2")
        assert lanes(timeline)["A3"] == ["clip.mp4"]

    def test_a_lane_is_added_when_none_has_room(self, files):
        info = probe(files / "clip.mp4")
        timeline = Timeline.default(TimeBase(30), video_tracks=2, audio_tracks=1)
        self.place(timeline, info, 0, "V1")
        self.place(timeline, info, 10, "V2")
        assert [t.name for t in timeline.audio_tracks] == ["A1", "A2"]
        assert lanes(timeline)["A2"] == ["clip.mp4"]

    def test_dropping_sound_on_a2_puts_the_picture_on_v2(self, files):
        info = probe(files / "clip.mp4")
        timeline = Timeline.default(TimeBase(30))
        self.place(timeline, info, 0, "V1")
        self.place(timeline, info, 10, "A2")
        assert lanes(timeline)["V2"] == ["clip.mp4"]

    def test_the_lane_that_was_aimed_at_is_still_refused_if_it_is_full(self, files):
        info = probe(files / "clip.mp4")
        timeline = Timeline.default(TimeBase(30))
        self.place(timeline, info, 0, "V1")
        with pytest.raises(TimelineError):
            self.place(timeline, info, 10, "V1")


class TestAStillIsRecognised:
    def test_by_its_name_with_a_long_nominal_source(self, files):
        for name in ("red.png", "blue.jpg"):
            info = probe(files / name)
            assert info.still and info.audio is None
            assert info.duration == STILL_SOURCE_SECONDS
            assert "still image" in info.describe()
        assert not probe(files / "clip.mp4").still

    def test_it_arrives_five_seconds_long_and_can_be_dragged_out(self, files):
        info = probe(files / "red.png")
        timeline = Timeline.default(TimeBase(30))
        (picture,) = ops.append_media(timeline, info)
        assert picture.kind == "video" and picture.link_id is None
        assert picture.duration == 150
        assert picture.src_length == STILL_SOURCE_SECONDS * 30
        ops.trim(timeline, picture, "out", 600)
        assert picture.duration == 600

    def test_it_does_not_set_the_project_format(self, project, files):
        info = project.import_paths([files / "red.png"])[0]
        assert project.match_format(info) is None
        assert project.format == (1920, 1080, Fraction(30))

    def test_it_survives_a_save_and_reopen(self, project, files, tmp_path):
        info = project.import_paths([files / "red.png"])[0]
        project.edit("Add", lambda t: ops.append_media(t, info))
        saved = project.save_to(tmp_path / "p.vedit")
        project.reset()
        project.load_from(saved)
        (picture,) = list(project.timeline.all_clips())
        assert picture.duration == 150
        assert project.media_for(picture.media_id).still


class TestTheViewerShowsIt:
    def test_a_still_answers_like_a_video_that_is_all_one_frame(self, qt_app, files):
        from vedit.player.decoder import _StillSource, _to_qimage

        source = _StillSource(files / "red.png", 1 / 30)
        source.seek(12.0)
        first, second = next(source.frames()), next(source.frames())
        assert source.seconds_of(first) == pytest.approx(12.0)
        assert source.seconds_of(second) == pytest.approx(12.0 + 1 / 30)
        image = _to_qimage(first)
        assert (image.width(), image.height()) == (1200, 800)
        assert image.pixelColor(600, 400).red() > 240 and image.pixelColor(600, 400).blue() < 20

    def test_a_huge_photograph_is_brought_down_once(self, qt_app, tmp_path):
        from vedit.player.decoder import STILL_MAX_EDGE, _StillSource

        path = tmp_path / "big.png"
        ffmpeg("-f", "lavfi", "-i", "color=c=green:s=6000x4000", "-frames:v", "1", str(path))
        image = next(_StillSource(path, 1 / 30).frames()).image
        assert max(image.width(), image.height()) == STILL_MAX_EDGE

    def test_the_viewer_draws_it_over_the_picture(self, qt_app, project, files):
        """An image is laid over the frame by the viewer itself rather than
        decoded like a shot; see tests/test_image_overlays.py for the rest."""
        from vedit.player.engine import PlaybackEngine
        from vedit.player.surface import VideoSurface

        info = project.import_paths([files / "blue.jpg"])[0]
        project.edit("Add", lambda t: ops.append_media(t, info))
        surface = VideoSurface()
        surface.resize(640, 360)
        engine = PlaybackEngine(project, surface)
        try:
            engine._apply_picture(60)
            pixel = surface.grab().toImage().pixelColor(320, 180)
            assert pixel.blue() > 200 and pixel.red() < 40
        finally:
            engine.stop()


class Pool:
    def __init__(self, infos):
        self._by_id = {info.media_id: info for info in infos}

    def info_for(self, media_id):
        return self._by_id.get(media_id)


@pytest.mark.slow
class TestItExports:
    def test_a_still_over_a_clip_then_alone(self, files, tmp_path):
        from vedit.render.graph import build_command
        from vedit.render.presets import preset_by_key

        clip, red = probe(files / "clip.mp4"), probe(files / "red.png")
        timeline = Timeline.default(TimeBase(30))
        ops.append_media(timeline, clip)                       # white, 0-3 s on V1
        ops.place_media(timeline, red, 30, track=timeline.video_tracks[1])   # red, 1-6 s on V2

        output = tmp_path / "out.mp4"
        args = build_command(timeline, Pool([clip, red]),
                             preset_by_key("h264_mp4").with_quality(12).with_size(320, 180),
                             output, progress_to_stdout=False)
        assert args[args.index(str(red.path)) - 1] == "-i"
        assert "-loop" in args
        started = time.monotonic()
        subprocess.run(args, check=True, capture_output=True)
        assert time.monotonic() - started < 30, "a looped still must not run on for its hour"

        length = float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
             str(output)], capture_output=True, text=True, check=True).stdout)
        assert length == pytest.approx(6.0, abs=0.1)

        def colour_at(seconds):
            raw = subprocess.run(
                ["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(output),
                 "-frames:v", "1", "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                capture_output=True, check=True).stdout
            return tuple(raw[:3])

        r, g, b = colour_at(0.5)
        assert min(r, g, b) > 200, "the white clip, before the still starts"
        r, g, b = colour_at(2.0)
        assert g < 190 and b < 190 and r > 140, "the still, over the clip"
        r, g, b = colour_at(5.0)
        assert g < 190 and b < 190 and r > 140, "the still on its own, after the clip ends"


class TestNoProxyAndASharedThumbnail:
    def test_ingest_makes_a_thumbnail_and_a_strip_but_no_proxy(self, qt_app, project, files):
        info = project.import_paths([files / "red.png"])[0]
        paths = project.proxies.paths_for(info.media_id)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and (
            project.proxies._jobs or not paths.strip_meta.exists()
        ):
            qt_app.processEvents()
            time.sleep(0.02)
        assert paths.thumb.exists() and paths.strip.exists()
        assert not paths.proxy.exists()

    def test_the_browser_and_the_importer_can_make_the_same_thumbnail_at_once(
        self, qt_app, project, files
    ):
        """They share a cache entry. Sharing a temporary file as well meant one
        renamed it away from the other, which reported the import as failed."""
        from vedit.media.folders import FolderThumbnailer

        failures = []
        project.proxies.failed.connect(lambda _id, why: failures.append(why))
        thumbnailer = FolderThumbnailer()
        for name in ("red.png", "blue.jpg"):
            thumbnailer.request(files / name)
        infos = project.import_paths([files / "red.png", files / "blue.jpg"])
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and (project.proxies._jobs or thumbnailer.pending()):
            qt_app.processEvents()
            time.sleep(0.02)
        thumbnailer.shutdown()
        assert failures == []
        for info in infos:
            assert project.proxies.paths_for(info.media_id).thumb.exists()


class TestAPhotographGetsAThumbnail:
    """A JPEG returned no frame at all when ffmpeg was told to seek in it, even
    to zero — so photographs had no thumbnail anywhere while PNGs were fine."""

    def test_in_the_folder_browser(self, qt_app, files, tmp_path, monkeypatch):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        from vedit.media.folders import FolderThumbnailer

        thumbnailer = FolderThumbnailer()
        for name in ("blue.jpg", "red.png"):
            assert thumbnailer.request(files / name) is None
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and thumbnailer.pending():
            qt_app.processEvents()
            time.sleep(0.02)
        for name in ("blue.jpg", "red.png"):
            made = thumbnailer.request(files / name)
            assert made is not None and made.exists(), name
        thumbnailer.shutdown()


class TestSaveIsAnnounced:
    def test_saving_shows_it_over_the_window(self, qt_app, tmp_path, monkeypatch):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        from vedit.app import MainWindow
        from vedit.core import recent

        window = MainWindow(Project())
        window.resize(1400, 850)
        window.show()
        qt_app.processEvents()
        try:
            assert not window.toast.isVisible()
            assert window._write(str(tmp_path / "holiday.vedit"))
            assert window.toast.isVisible()
            assert "Saved" in window.toast.text() and "holiday" in window.toast.text()
            centre = window.toast.geometry().center().x()
            assert abs(centre - window.width() // 2) <= 2, "in the middle, where it is seen"
        finally:
            window.project.undo.mark_clean()
            window.engine.stop()
            window.close()
            recent.clear()
