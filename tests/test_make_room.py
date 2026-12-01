"""Dropping a clip where it does not fit pushes the rest of the timeline along."""

from __future__ import annotations

import pytest

from vedit.core.timebase import TimeBase
from vedit.timeline import ops
from vedit.timeline.model import Clip, Timeline, TimelineError


def clip(kind, start, length, name="", link=None) -> Clip:
    return Clip(media_id="m", src_in=0, src_out=length, tl_start=start, src_length=length,
                kind=kind, name=name, link_id=link)


def layout(timeline):
    return {
        track.name: [(c.name, c.tl_start, c.tl_end) for c in track.clips]
        for track in timeline.tracks if track.clips
    }


@pytest.fixture
def timeline():
    """A | 30-frame hole | B, each a linked pair on V1/A1, and a 100-frame
    piece waiting further along to be dragged into the hole."""
    made = Timeline.default(TimeBase(30))
    for name, start, length in (("A", 0, 100), ("B", 130, 100), ("piece", 400, 100)):
        made.video_tracks[0].insert(clip("video", start, length, name, link=name))
        made.audio_tracks[0].insert(clip("audio", start, length, name, link=name))
    return made


def named(timeline, name, kind="video"):
    return next(c for c in timeline.all_clips() if c.name == name and c.kind == kind)


class TestDraggingIntoAHoleThatIsTooSmall:
    def test_what_comes_after_moves_up_by_just_enough(self, timeline):
        piece = named(timeline, "piece")
        pushed = ops.move_clips(timeline, [piece], 100 - piece.tl_start)
        assert pushed == 70, "a 100-frame clip into a 30-frame hole"
        assert layout(timeline) == {
            "V1": [("A", 0, 100), ("piece", 100, 200), ("B", 200, 300)],
            "A1": [("A", 0, 100), ("piece", 100, 200), ("B", 200, 300)],
        }

    def test_picture_and_sound_stay_opposite_each_other(self, timeline):
        ops.move_clips(timeline, [named(timeline, "piece")], -300)
        for name in ("A", "B", "piece"):
            assert named(timeline, name).tl_start == named(timeline, name, "audio").tl_start

    def test_every_lane_moves_so_nothing_drifts_out_of_step(self, timeline):
        timeline.video_tracks[1].insert(clip("video", 150, 40, "title over B"))
        timeline.audio_tracks[1].insert(clip("audio", 0, 600, "music"))
        ops.move_clips(timeline, [named(timeline, "piece")], -300)
        assert layout(timeline)["V2"] == [("title over B", 220, 260)], "still over B"
        assert layout(timeline)["A2"] == [("music", 0, 600)], "started before the drop: stays"

    def test_a_clip_that_fits_pushes_nothing(self, timeline):
        small = clip("video", 600, 20, "small")
        timeline.video_tracks[0].insert(small)
        assert ops.move_clips(timeline, [small], 105 - 600) == 0
        assert named(timeline, "B").tl_start == 130

    def test_dropping_on_a_cut_goes_in_between(self, timeline):
        ops.move_clips(timeline, [named(timeline, "B")], -30)     # close the hole: A|B
        ops.move_clips(timeline, [named(timeline, "piece")], 100 - 400)
        assert layout(timeline)["V1"] == [("A", 0, 100), ("piece", 100, 200), ("B", 200, 300)]

    def test_a_locked_lane_is_left_exactly_as_it_was(self, timeline):
        timeline.video_tracks[2].insert(clip("video", 150, 40, "locked"))
        timeline.video_tracks[2].locked = True
        ops.move_clips(timeline, [named(timeline, "piece")], -300)
        assert layout(timeline)["V3"] == [("locked", 150, 190)]

    def test_dropping_onto_the_middle_of_a_clip_is_still_refused(self, timeline):
        before = layout(timeline)
        with pytest.raises(TimelineError, match="in the way"):
            ops.move_clips(timeline, [named(timeline, "piece")], 50 - 400)
        assert layout(timeline) == before

    def test_it_is_one_undo_step(self, qt_app, tmp_path, monkeypatch, timeline):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        from vedit.core.project import Project

        project = Project()
        project.timeline.tracks = timeline.tracks
        before = layout(project.timeline)
        piece = named(project.timeline, "piece")
        project.edit("Move clip", lambda t: ops.move_clips(t, [piece], -300))
        assert layout(project.timeline) != before
        project.undo_edit()
        assert layout(project.timeline) == before
        project.undo.mark_clean()
        project.shutdown()


class TestDroppingNewMedia:
    @pytest.fixture
    def info(self, tmp_path_factory):
        import subprocess

        from vedit.media.probe import probe

        path = tmp_path_factory.mktemp("room") / "new.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=30",
             "-f", "lavfi", "-i", "sine=f=440", "-t", "2", "-c:v", "libx264",
             "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
            check=True, capture_output=True,
        )
        return probe(path)

    def test_it_makes_room_the_same_way(self, timeline, info):
        pushed = []
        ops.place_media(timeline, info, 100, track=timeline.video_tracks[0], pushed=pushed)
        assert pushed == [30], "60 frames into a 30-frame hole"
        assert layout(timeline)["V1"][:3] == [("A", 0, 100), ("new.mp4", 100, 160), ("B", 160, 260)]
        assert layout(timeline)["A1"][:3] == [("A", 0, 100), ("new.mp4", 100, 160), ("B", 160, 260)]

    def test_its_sound_goes_on_the_matching_lane_not_a_spare_one(self, timeline, info):
        ops.place_media(timeline, info, 100, track=timeline.video_tracks[0])
        assert "A2" not in layout(timeline)

    def test_dropped_into_the_middle_of_a_clip_it_is_refused(self, timeline, info):
        with pytest.raises(TimelineError, match="in the way"):
            ops.place_media(timeline, info, 50, track=timeline.video_tracks[0])


class TestClosingAGap:
    def test_everything_after_the_hole_moves_back_to_fill_it(self, timeline):
        closed = ops.close_gap(timeline, timeline.video_tracks[0], 110)
        assert closed == 30
        assert layout(timeline) == {
            "V1": [("A", 0, 100), ("B", 100, 200), ("piece", 370, 470)],
            "A1": [("A", 0, 100), ("B", 100, 200), ("piece", 370, 470)],
        }

    def test_a_clip_on_another_lane_limits_how_far(self, timeline):
        """A title over part of the hole: pulling B all the way back would put
        the title's lane-mates on top of it, so it closes as far as there is room."""
        timeline.video_tracks[1].insert(clip("video", 90, 20, "title"))     # ends at 110
        timeline.video_tracks[1].insert(clip("video", 130, 50, "over B"))
        closed = ops.close_gap(timeline, timeline.video_tracks[0], 110)
        assert closed == 20
        assert named(timeline, "B").tl_start == 110
        assert layout(timeline)["V2"] == [("title", 90, 110), ("over B", 110, 160)]
        timeline.validate()

    def test_no_gap_there_closes_nothing(self, timeline):
        before = layout(timeline)
        assert ops.close_gap(timeline, timeline.video_tracks[0], 50) == 0
        assert layout(timeline) == before

    def test_a_locked_lane_stays_where_it_is(self, timeline):
        timeline.video_tracks[2].insert(clip("video", 300, 40, "locked"))
        timeline.video_tracks[2].locked = True
        ops.close_gap(timeline, timeline.video_tracks[0], 110)
        assert layout(timeline)["V3"] == [("locked", 300, 340)]

    def test_right_clicking_the_hole_offers_it(self, qt_app, tmp_path, monkeypatch, timeline):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        from vedit.core.project import Project
        from vedit.timeline.view import TimelineCanvas

        project = Project()
        project.timeline.tracks = timeline.tracks
        canvas = TimelineCanvas(project)
        lane = project.timeline.video_tracks[0]

        in_hole = [a.text() for a in canvas.build_track_menu(lane, at_frame=110).actions()]
        assert in_hole[0] == "Close This Gap (1.00s)"
        on_clip = [a.text() for a in canvas.build_track_menu(lane, at_frame=50).actions()]
        assert not any(text.startswith("Close This Gap") for text in on_clip)

        canvas.build_track_menu(lane, at_frame=110).actions()[0].trigger()
        assert named(project.timeline, "B").tl_start == 100
        project.undo_edit()
        assert named(project.timeline, "B").tl_start == 130
        project.undo.mark_clean()
        project.shutdown()
