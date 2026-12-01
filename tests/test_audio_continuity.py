"""What the preview's sound does at a cut, at a speed change, and between clips.

Every test here reads a pure tone through the real lane reader and looks at the
samples. A sine has a small, known second difference everywhere; a splice, a
dropped sample or a stretch of silence does not, and shows up as a spike.
"""

from __future__ import annotations

import subprocess
import threading
from fractions import Fraction

import numpy as np
import pytest

from vedit.core.timebase import TimeBase
from vedit.player.audio import CHANNELS, SAMPLE_RATE, _LaneReader, _Retimer
from vedit.player.segments import Playlist, Segment

TONE = 440.0


@pytest.fixture(scope="module")
def tone(tmp_path_factory):
    """Ten seconds of 440 Hz at 44.1 kHz — a rate that has to be resampled."""
    path = tmp_path_factory.mktemp("tone") / "tone.m4a"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=f={TONE}:r=44100",
         "-t", "10", "-c:a", "aac", "-ac", "2", str(path)],
        check=True, capture_output=True,
    )
    return path


def read_all(segments, duration, fps=60, start=0):
    reader = _LaneReader(Playlist(list(segments), duration), TimeBase(fps), start)
    stop = threading.Event()
    blocks = []
    while not reader.finished:
        blocks.append(reader.read(2400, stop))
    reader.close()
    return np.concatenate(blocks).reshape(-1, CHANNELS)[:, 0].astype(np.float64)


def splices(pcm, frequency=TONE, skip=2400):
    """Sample positions where the waveform jumps in a way a sine cannot."""
    body = pcm[skip:-skip]
    amplitude = np.percentile(np.abs(body), 99)
    limit = amplitude * (2 * np.pi * frequency / SAMPLE_RATE) ** 2 * 6 + 2e-3
    bad = np.where(np.abs(np.diff(body, 2)) > limit)[0]
    found = []
    for index in bad:
        if not found or index - found[-1] > 200:
            found.append(int(index))
    return [index + skip for index in found]


def loudness(pcm):
    return float(np.sqrt(np.mean(pcm * pcm))) if len(pcm) else 0.0


class TestWhichFrameTheReaderIsOn:
    """`position` turns a sample count back into a frame. Flooring that in
    floating point said N-1 for "exactly frame N" at some frames, which sent the
    reader back to a clip it had finished — and the next clip never sounded."""

    @pytest.mark.parametrize("fps", [24, 25, 30, 50, 60, Fraction(30000, 1001),
                                     Fraction(60000, 1001), Fraction(24000, 1001)])
    def test_it_is_the_frame_whose_samples_it_has_reached(self, fps):
        reader = _LaneReader(Playlist([], 0), TimeBase(fps), 0)
        for frame in list(range(1, 3000)) + [123, 245, 9999, 123457]:
            reader._sample_pos = reader.samples_at(frame)
            assert reader.position == frame, f"{fps} fps, frame {frame}"
            reader._sample_pos -= 1
            assert reader.position == frame - 1


class TestFromOneClipToTheNext:
    @pytest.mark.parametrize("boundary", [120, 123, 245, 246, 247])
    def test_the_next_clip_is_heard(self, tone, boundary):
        """123, 245, 246 and 247 are frames the old arithmetic got wrong at
        60 fps; a clip ending on one left the next silent until a seek."""
        pcm = read_all(
            [Segment(0, boundary, tone, 0), Segment(boundary, boundary + 180, tone, 0)],
            boundary + 180,
        )
        edge = boundary * SAMPLE_RATE // 60
        before = loudness(pcm[edge - 12000:edge])
        assert before > 0.03
        assert loudness(pcm[edge:edge + 12000]) == pytest.approx(before, rel=0.1)
        assert loudness(pcm[edge + 48000:edge + 96000]) == pytest.approx(before, rel=0.1)

    def test_exactly_as_many_samples_as_the_timeline_is_long(self, tone):
        pcm = read_all([Segment(0, 123, tone, 0), Segment(123, 300, tone, 50)], 300)
        assert len(pcm) >= 300 * SAMPLE_RATE // 60
        assert abs(len(pcm) - 300 * SAMPLE_RATE // 60) < 2400, "at most the last block over"


class TestACutInTheMiddleOfATake:
    def test_it_cannot_be_heard(self, tone):
        """One clip razored into eleven: the sound simply carries on, so the
        cuts must leave no mark at all. Each used to click."""
        cuts = list(range(0, 561, 51))
        segments = [Segment(a, b, tone, a) for a, b in zip(cuts, cuts[1:])]
        pcm = read_all(segments, cuts[-1])
        assert splices(pcm) == []

    def test_it_is_the_same_sound_as_the_uncut_clip(self, tone):
        whole = read_all([Segment(0, 300, tone, 0)], 300)
        cut = read_all([Segment(0, 97, tone, 0), Segment(97, 211, tone, 97),
                        Segment(211, 300, tone, 211)], 300)
        size = min(len(whole), len(cut))
        assert np.max(np.abs(whole[:size] - cut[:size])) < 1e-6

    def test_a_real_jump_is_still_a_jump(self, tone):
        """Carrying on is only for a cut that carries on. A piece taken out of
        the middle has to be heard as the edit it is."""
        reader = _LaneReader(
            Playlist([Segment(0, 60, tone, 0), Segment(60, 120, tone, 300)], 120), TimeBase(60), 0
        )
        stop = threading.Event()
        while reader.position < 60:
            reader.read(2400, stop)
        reader.read(2400, stop)
        assert reader._seek_target == pytest.approx(5.0), "reopened at the new place"
        reader.close()

    def test_a_cut_in_a_retimed_clip_is_silent_too(self, tone):
        segments = [Segment(0, 100, tone, 0, speed=1.5), Segment(100, 200, tone, 150, speed=1.5)]
        assert splices(read_all(segments, 200), frequency=TONE * 1.5) == []


class TestSpeedChanges:
    @pytest.mark.parametrize("speed", [0.5, 0.75, 1.25, 1.5, 2.0, 3.0])
    def test_no_speed_rattles(self, tone, speed):
        """Each block used to be resampled from its own first sample, so any
        speed that is not a whole number jumped at every block edge."""
        frames = int(360 / speed)
        pcm = read_all([Segment(0, frames, tone, 0, speed=speed)], frames)
        assert splices(pcm, frequency=TONE * speed) == []

    @pytest.mark.parametrize("speed", [0.5, 1.5, 2.0])
    def test_the_pitch_moves_with_the_speed(self, tone, speed):
        frames = int(360 / speed)
        pcm = read_all([Segment(0, frames, tone, 0, speed=speed)], frames)[4800:-4800]
        crossings = np.sum((pcm[:-1] < 0) & (pcm[1:] >= 0))
        heard = crossings / (len(pcm) / SAMPLE_RATE)
        assert heard == pytest.approx(TONE * speed, rel=0.02)

    def test_blocks_of_any_size_join_up(self):
        """The retimer alone: one long ramp fed in ragged pieces comes out as
        the same ramp it would have been in one piece."""
        ramp = np.repeat(np.arange(5000, dtype=np.float32), CHANNELS)
        whole = _Retimer(1.5).process(ramp)
        pieces = _Retimer(1.5)
        out = [pieces.process(ramp[a * CHANNELS:b * CHANNELS])
               for a, b in ((0, 1), (1, 2), (2, 700), (700, 701), (701, 3333), (3333, 5000))]
        joined = np.concatenate(out)
        assert len(joined) == len(whole)
        assert np.allclose(joined, whole, atol=1e-3)
        assert np.allclose(np.diff(joined.reshape(-1, CHANNELS)[:, 0]), 1.5, atol=1e-3)


class TestReversed:
    def test_the_joins_between_spans_are_all_but_gone(self, tone):
        """Read backwards half a second at a time. Each span used to start the
        decoder cold and tick; twelve ticks in seven seconds."""
        pcm = read_all([Segment(0, 420, tone, 420, reversed=True)], 420)
        assert loudness(pcm) > 0.03
        assert len(splices(pcm)) <= 1
