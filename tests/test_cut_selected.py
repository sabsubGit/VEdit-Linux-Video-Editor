"""Cutting at the playhead: the selected clip and its partner, or every lane."""

from __future__ import annotations

import pytest

from vedit.core.project import Project
from vedit.core.timebase import TimeBase
from vedit.pages.actions import cut_at_playhead
from vedit.timeline import ops
from vedit.timeline.model import Clip, Timeline


def clip(kind, start=0, length=100, **extra) -> Clip:
    return Clip(media_id="m", src_in=0, src_out=length, tl_start=start, src_length=length,
                kind=kind, **extra)


@pytest.fixture
def timeline():
    """A linked shot on V1/A1, a cutaway above it on V2 and music below on A2,
    all four under frame 40."""
    made = Timeline.default(TimeBase(30))
    made.video_tracks[0].insert(clip("video", link_id="L", name="shot"))
    made.audio_tracks[0].insert(clip("audio", link_id="L", name="shot"))
    made.video_tracks[1].insert(clip("video", name="cutaway"))
    made.audio_tracks[1].insert(clip("audio", name="music"))
    return made


def names(timeline):
    return sorted(
        (track.name, found.name, found.tl_start)
        for track in timeline.tracks for found in track.clips
    )


class TestTheOperation:
    def test_without_a_choice_every_lane_is_cut(self, timeline):
        assert len(ops.razor(timeline, 40)) == 4

    def test_a_chosen_clip_takes_its_linked_partner_and_nothing_else(self, timeline):
        shot = timeline.video_tracks[0].clips[0]
        created = ops.razor(timeline, 40, only=[shot])
        assert sorted(c.kind for c in created) == ["audio", "video"]
        assert names(timeline) == [
            ("A1", "shot", 0), ("A1", "shot", 40),
            ("A2", "music", 0),
            ("V1", "shot", 0), ("V1", "shot", 40),
            ("V2", "cutaway", 0),
        ]

    def test_choosing_the_sound_cuts_the_picture_too(self, timeline):
        sound = timeline.audio_tracks[0].clips[0]
        assert len(ops.razor(timeline, 40, only=[sound])) == 2
        assert len(timeline.video_tracks[0].clips) == 2

    def test_an_unlinked_clip_is_cut_alone(self, timeline):
        music = timeline.audio_tracks[1].clips[0]
        assert len(ops.razor(timeline, 40, only=[music])) == 1
        assert len(timeline.video_tracks[0].clips) == 1

    def test_the_two_new_halves_are_linked_to_each_other_not_to_the_old_ones(self, timeline):
        shot = timeline.video_tracks[0].clips[0]
        right = ops.razor(timeline, 40, only=[shot])
        assert right[0].link_id == right[1].link_id != "L"

    def test_a_chosen_clip_that_is_not_under_the_frame_cuts_nothing(self, timeline):
        elsewhere = clip("video", start=300, name="later")
        timeline.video_tracks[0].insert(elsewhere)
        assert ops.razor(timeline, 40, only=[elsewhere]) == []


class TestFadesAcrossACut:
    def test_each_fade_stays_with_its_own_edge(self, timeline):
        """The fade out used to stay on the left half — a fade at the cut, in
        the middle of the shot, and none at the real end of it."""
        shot = timeline.video_tracks[0].clips[0]
        shot.fade_in, shot.fade_out = 10, 20
        shot.fade_in_shape, shot.fade_out_shape = 1, -2
        (right,) = [c for c in ops.razor(timeline, 40, only=[shot]) if c.kind == "video"]
        left = timeline.video_tracks[0].clips[0]
        assert (left.fade_in, left.fade_in_shape, left.fade_out) == (10, 1, 0)
        assert (right.fade_in, right.fade_out, right.fade_out_shape) == (0, 20, -2)

    def test_a_fade_longer_than_its_half_is_shortened_to_fit(self, timeline):
        shot = timeline.video_tracks[0].clips[0]
        shot.fade_out = 50
        (right,) = [c for c in ops.razor(timeline, 80, only=[shot]) if c.kind == "video"]
        assert right.duration == 20 and right.fade_out == 20


class TestTheCommand:
    @pytest.fixture
    def project(self, qt_app, timeline, tmp_path, monkeypatch):
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        made = Project()
        made.timeline.tracks = timeline.tracks
        made.set_playhead(40)
        yield made
        made.undo.mark_clean()
        made.shutdown()

    def total(self, project):
        return len(list(project.timeline.all_clips()))

    def test_with_a_clip_selected_only_it_and_its_partner_are_cut(self, project):
        said = []
        shot = project.timeline.video_tracks[0].clips[0]
        project.set_selection([shot.clip_id])
        cut_at_playhead(project, said.append)
        assert self.total(project) == 6
        assert len(project.timeline.video_tracks[1].clips) == 1, "the cutaway is whole"
        assert "linked" in said[0] and "deselect" in said[0]

    def test_with_nothing_selected_every_lane_is_cut(self, project):
        cut_at_playhead(project, lambda _: None)
        assert self.total(project) == 8

    def test_a_selection_somewhere_else_does_not_get_in_the_way(self, project):
        """Something clicked a minute ago, far from the playhead, is not a
        statement about this cut."""
        later = clip("video", start=300, name="later")
        project.timeline.video_tracks[0].insert(later)
        project.set_selection([later.clip_id])
        cut_at_playhead(project, lambda _: None)
        assert self.total(project) == 9

    def test_it_is_one_undo_step(self, project):
        shot = project.timeline.video_tracks[0].clips[0]
        project.set_selection([shot.clip_id])
        cut_at_playhead(project, lambda _: None)
        project.undo_edit()
        assert self.total(project) == 4

    def test_the_right_click_menu_cuts_the_clip_it_was_raised_on(self, project):
        from vedit.timeline.view import TimelineCanvas

        canvas = TimelineCanvas(project)
        cutaway = project.timeline.video_tracks[1].clips[0]
        menu = canvas.build_clip_menu(cutaway)
        next(a for a in menu.actions() if a.text().startswith("Cut at Playhead")).trigger()
        assert len(project.timeline.video_tracks[1].clips) == 2
        assert len(project.timeline.video_tracks[0].clips) == 1, "and only that one"


class TestACutInAReopenedProject:
    """Link ids come from a counter that restarts in every run; a saved project
    keeps the ids it was saved with. Reopened, a "fresh" id could equal one
    already in use, so the half that was cut off joined another clip's group —
    and deleting it deleted that clip too."""

    @pytest.fixture
    def saved(self, tmp_path):
        import json
        import subprocess

        from vedit.core.projectfile import save_project
        from vedit.media.probe import probe

        source = tmp_path / "clip.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=30",
             "-f", "lavfi", "-i", "sine=f=440", "-t", "6", "-c:v", "libx264",
             "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source)],
            check=True, capture_output=True,
        )
        info = probe(source)
        made = Timeline.default(TimeBase(30))
        ops.append_media(made, info)
        ops.append_media(made, info)
        path = save_project(tmp_path / "p.vedit", made, [info])
        # Written the way an earlier run would have left them: low numbers,
        # exactly where a new run's counter is about to be.
        payload = json.loads(path.read_text())
        for track in payload["tracks"]:
            for index, stored in enumerate(track["clips"]):
                stored["link_id"] = f"l{30 + index}"
        path.write_text(json.dumps(payload))
        return path

    def reopen(self, path, monkeypatch):
        import itertools

        from vedit.core.projectfile import load_project
        from vedit.timeline import model

        monkeypatch.setattr(model, "_ids", itertools.count(1))   # a fresh launch
        return load_project(path).timeline

    def test_no_new_id_can_equal_one_already_in_the_project(self, saved, monkeypatch):
        from vedit.timeline.model import new_id

        timeline = self.reopen(saved, monkeypatch)
        in_use = {c.link_id for c in timeline.all_clips()}
        assert len(in_use) == 2, "two pairs, still two groups"
        assert in_use.isdisjoint({new_id("l") for _ in range(200)})

    def test_pairs_stay_paired_and_apart(self, saved, monkeypatch):
        timeline = self.reopen(saved, monkeypatch)
        first, second = timeline.video_tracks[0].clips
        assert first.link_id == timeline.audio_tracks[0].clips[0].link_id
        assert second.link_id == timeline.audio_tracks[0].clips[1].link_id
        assert first.link_id != second.link_id

    def test_the_cut_off_piece_can_be_deleted_by_itself(self, saved, monkeypatch):
        """Cut again and again, as the counter walks through every number a
        stored id might have had; the piece cut off must always go alone."""
        timeline = self.reopen(saved, monkeypatch)
        for cut in range(40):
            shot = timeline.video_tracks[0].clips[0]
            if shot.duration < 4:
                break
            before = len(list(timeline.all_clips()))
            right = ops.razor(timeline, shot.tl_start + 2, only=[shot])
            assert len(right) == 2
            group = timeline.linked_group(right[0])
            assert sorted(c.kind for c in group) == ["audio", "video"], (
                f"cut {cut}: the cut-off piece is linked to {len(group)} clips"
            )
            ops.lift(timeline, [right[0]])
            assert len(list(timeline.all_clips())) == before, "only the piece and its sound went"
