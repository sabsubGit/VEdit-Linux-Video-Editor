"""A proxy that cannot be played must never be used, and never be made.

Found from a real cache: a proxy that was a well-formed MP4 with no streams in
it. The player trusts a proxy completely, so that clip had no picture and no
sound from the moment the proxy "finished".
"""

from __future__ import annotations

import subprocess
import time

import pytest

from vedit.media.probe import probe
from vedit.media.proxy import CachePaths, ProxyManager, proxy_is_usable


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    path = tmp_path_factory.mktemp("proxy") / "big.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30",
         "-f", "lavfi", "-i", "sine=f=440", "-t", "4", "-c:v", "libx264",
         "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
        check=True, capture_output=True,
    )
    return path


@pytest.fixture
def manager(qt_app, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    made = ProxyManager()
    yield made
    made.shutdown()


def wait(qt_app, condition, seconds=40.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        qt_app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


def streamless_mp4(path):
    """A file shaped like the damaged one: MP4 atoms, nothing playable inside."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ftyp = b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2avc1mp41"
    moov = (8 + 100).to_bytes(4, "big") + b"moov" + bytes(100)
    mdat = (8 + 4000).to_bytes(4, "big") + b"mdat" + bytes(4000)
    path.write_bytes(ftyp + moov + mdat)


class TestWhetherAProxyPlays:
    def test_a_real_one_does(self, source):
        assert proxy_is_usable(source)

    def test_one_with_no_streams_does_not(self, tmp_path):
        bad = tmp_path / "bad.mp4"
        streamless_mp4(bad)
        assert not proxy_is_usable(bad)

    def test_nor_does_a_truncated_one_or_a_missing_one(self, source, tmp_path):
        cut = tmp_path / "cut.mp4"
        cut.write_bytes(source.read_bytes()[:2000])
        assert not proxy_is_usable(cut)
        assert not proxy_is_usable(tmp_path / "nowhere.mp4")


class TestOneJobPerFile:
    def test_asking_again_while_it_is_running_does_not_start_a_second(
        self, qt_app, manager, source
    ):
        """The guard used to be dropped on the job's first status signal —
        "working" — so it never held, and two encoders wrote one output."""
        info = probe(source)
        started = []
        manager.status.connect(lambda _id, status: started.append(status))
        manager.request(info)
        assert wait(qt_app, lambda: "working" in started)
        first = manager._jobs.get(info.media_id)
        assert first is not None, "still known to be running after it has started"

        manager.request(info)
        manager.request(info)
        assert manager._jobs[info.media_id] is first
        assert wait(qt_app, lambda: "ready" in started)
        assert wait(qt_app, lambda: info.media_id not in manager._jobs)
        assert started.count("working") == 1

    def test_it_can_be_asked_for_again_once_it_is_done(self, qt_app, manager, source):
        info = probe(source)
        seen = []
        manager.status.connect(lambda _id, status: seen.append(status))
        manager.request(info)
        assert wait(qt_app, lambda: "ready" in seen and info.media_id not in manager._jobs)
        manager.request(info)
        assert wait(qt_app, lambda: seen.count("ready") == 2)

    def test_the_temporary_file_is_the_jobs_own(self, qt_app, manager, source, monkeypatch):
        from vedit.media import proxy as proxy_module

        names = []
        real = subprocess.Popen

        def spy(args, *a, **k):
            names.append(str(args[-1]))
            return real(args, *a, **k)

        monkeypatch.setattr(proxy_module.subprocess, "Popen", spy)
        info = probe(source)
        manager.request(info)
        assert wait(qt_app, lambda: info.media_id not in manager._jobs and names)
        written = [name for name in names if ".part-" in name]
        assert written, "every output goes through a temporary file"
        assert not any(name.endswith(".part.mp4") for name in names), "no shared name"


class TestADamagedProxyIsNotTrusted:
    def test_the_player_is_given_the_original_instead(self, qt_app, manager, source):
        info = probe(source)
        streamless_mp4(CachePaths.for_id(info.media_id).proxy)
        assert manager.playback_path(info) == source

    def test_the_next_import_replaces_it(self, qt_app, manager, source):
        info = probe(source)
        proxy = CachePaths.for_id(info.media_id).proxy
        streamless_mp4(proxy)
        seen = []
        manager.status.connect(lambda _id, status: seen.append(status))
        manager.request(info)
        assert wait(qt_app, lambda: "ready" in seen)
        assert proxy_is_usable(proxy)
        assert manager.playback_path(info) == proxy, "and the fresh one is picked up"

    def test_a_good_one_is_checked_once_not_on_every_ask(self, qt_app, manager, source,
                                                        monkeypatch):
        from vedit.media import proxy as proxy_module

        info = probe(source)
        proxy = CachePaths.for_id(info.media_id).proxy
        proxy.parent.mkdir(parents=True, exist_ok=True)
        proxy.write_bytes(source.read_bytes())
        calls = []
        real = proxy_module.proxy_is_usable
        monkeypatch.setattr(proxy_module, "proxy_is_usable",
                            lambda path: calls.append(path) or real(path))
        for _ in range(5):
            assert manager.playback_path(info) == proxy
        assert len(calls) == 1


class TestLeftovers:
    def test_old_temporary_files_are_swept_and_recent_ones_left(self, tmp_path):
        import os

        from vedit.media.proxy import _sweep_abandoned

        folder = tmp_path / "proxies"
        folder.mkdir()
        old, fresh, real = folder / "a.part.mp4", folder / "b.part-1-2.mp4", folder / "c.mp4"
        for path in (old, fresh, real):
            path.write_bytes(b"x")
        long_ago = time.time() - 3 * 86400
        os.utime(old, (long_ago, long_ago))
        os.utime(real, (long_ago, long_ago))
        _sweep_abandoned(tmp_path)
        assert not old.exists(), "abandoned by a vedit that was killed"
        assert fresh.exists(), "may belong to one that is still running"
        assert real.exists(), "a finished proxy is never touched"
