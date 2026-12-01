"""Looking through a folder without importing it.

The point of the feature is a negative: adding a folder must *not* do the
expensive work. So the tests that matter count what was not made.
"""

from __future__ import annotations

import subprocess
import time

import pytest
from PySide6.QtCore import Qt

from vedit.core.project import Project
from vedit.media import folders
from vedit.media.folders import FolderModel, FolderThumbnailer, list_folder


def make(path, *, size="640x360", seconds=2, video=True):
    args = ["ffmpeg", "-y", "-v", "error"]
    if video:
        args += ["-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30"]
    args += ["-f", "lavfi", "-i", "sine=frequency=440", "-t", str(seconds)]
    if video:
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    subprocess.run(args + [str(path)], check=True, capture_output=True)
    return path


@pytest.fixture(scope="module")
def shoot(tmp_path_factory):
    root = tmp_path_factory.mktemp("shoot")
    for name in ("b.mp4", "A.mp4", "c.mp4"):
        make(root / name)
    make(root / "music.wav", video=False)
    (root / "notes.txt").write_text("not media")
    (root / ".hidden.mp4").write_bytes(b"")
    (root / "broken.mp4").write_bytes(b"this is not a video")
    (root / "takes").mkdir()
    make(root / "takes" / "take1.mp4")
    return root


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path / "cache" / "vedit"


def wait_for(qt_app, condition, seconds=20.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        qt_app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


def made(cache, kind):
    folder = cache / kind
    return sorted(p.name for p in folder.glob("*")) if folder.is_dir() else []


class TestListing:
    def test_folders_first_then_media_by_name_ignoring_case(self, shoot):
        names = [entry.name for entry in list_folder(shoot)]
        assert names == ["takes", "A.mp4", "b.mp4", "broken.mp4", "c.mp4", "music.wav"]

    def test_it_does_not_look_inside_subfolders(self, shoot):
        assert "take1.mp4" not in [entry.name for entry in list_folder(shoot)]

    def test_a_folder_that_is_gone_is_empty_not_an_error(self, tmp_path):
        assert list_folder(tmp_path / "nowhere") == []

    def test_audio_is_known_by_its_name_alone(self, shoot):
        by_name = {entry.name: entry for entry in list_folder(shoot)}
        assert by_name["music.wav"].is_audio and not by_name["A.mp4"].is_audio


class TestThumbnails:
    def test_only_tiles_that_are_asked_for_get_one(self, qt_app, shoot, cache):
        thumbnailer = FolderThumbnailer()
        model = FolderModel(thumbnailer)
        model.set_folder(shoot)
        assert made(cache, "thumbs") == [], "listing a folder makes nothing"

        row = next(r for r in range(model.rowCount()) if model.entry_at(r).name == "A.mp4")
        model.data(model.index(row), Qt.DecorationRole)
        assert wait_for(qt_app, lambda: thumbnailer.pending() == 0)
        assert len(made(cache, "thumbs")) == 1
        thumbnailer.shutdown()

    def test_the_tile_is_told_when_its_picture_lands(self, qt_app, shoot, cache):
        thumbnailer = FolderThumbnailer()
        model = FolderModel(thumbnailer)
        model.set_folder(shoot)
        changed = []
        model.dataChanged.connect(lambda top, *_: changed.append(top.row()))
        row = next(r for r in range(model.rowCount()) if model.entry_at(r).name == "b.mp4")
        model.data(model.index(row), Qt.DecorationRole)
        assert wait_for(qt_app, lambda: row in changed)
        thumbnailer.shutdown()

    def test_it_is_the_importers_own_cache_entry(self, qt_app, shoot, cache):
        """Browsing warms the cache for importing: same id, same file."""
        from vedit.media.probe import probe
        from vedit.media.proxy import CachePaths

        thumbnailer = FolderThumbnailer()
        assert thumbnailer.request(shoot / "c.mp4") is None
        assert wait_for(qt_app, lambda: thumbnailer.pending() == 0)
        expected = CachePaths.for_id(probe(shoot / "c.mp4").media_id).thumb
        assert expected.exists()
        assert thumbnailer.request(shoot / "c.mp4") == expected
        thumbnailer.shutdown()

    def test_a_file_that_is_not_a_video_is_tried_once(self, qt_app, shoot, cache):
        thumbnailer = FolderThumbnailer()
        thumbnailer.request(shoot / "broken.mp4")
        assert wait_for(qt_app, lambda: thumbnailer.pending() == 0)
        assert made(cache, "thumbs") == []
        thumbnailer.request(shoot / "broken.mp4")
        assert thumbnailer.pending() == 0, "not queued again on the next repaint"
        thumbnailer.shutdown()

    def test_sound_and_folders_never_start_a_job(self, qt_app, shoot, cache):
        thumbnailer = FolderThumbnailer()
        model = FolderModel(thumbnailer)
        model.set_folder(shoot)
        for row in range(model.rowCount()):
            entry = model.entry_at(row)
            if entry.is_dir or entry.is_audio:
                assert not model.data(model.index(row), Qt.DecorationRole).isNull()
        assert thumbnailer.pending() == 0
        thumbnailer.shutdown()


class TestDragging:
    def test_a_tile_drags_out_as_a_plain_file(self, qt_app, shoot, cache):
        model = FolderModel(FolderThumbnailer())
        model.set_folder(shoot)
        rows = {model.entry_at(r).name: r for r in range(model.rowCount())}
        data = model.mimeData([model.index(rows["A.mp4"]), model.index(rows["takes"])])
        assert [url.toLocalFile() for url in data.urls()] == [str(shoot / "A.mp4")]
        assert model.flags(model.index(rows["A.mp4"])) & Qt.ItemIsDragEnabled
        assert not model.flags(model.index(rows["takes"])) & Qt.ItemIsDragEnabled


@pytest.fixture
def page(qt_app, cache):
    from vedit.pages.media_page import MediaPage

    folders.save_folders([])
    project = Project()
    made_page = MediaPage(project)
    made_page.resize(1300, 800)
    made_page.show()
    qt_app.processEvents()
    yield made_page
    made_page.shutdown()
    project.undo.mark_clean()
    project.shutdown()
    folders.save_folders([])


class TestTheBrowser:
    def test_adding_a_folder_imports_and_prepares_nothing(self, qt_app, page, shoot, cache):
        page.browser.add_folder(shoot)
        qt_app.processEvents()
        assert page.browser.stack.currentWidget() is page.browser.folder_panel
        assert page.browser.folder_panel.model.counts() == (1, 5)
        assert len(page.project.pool) == 0
        assert not page.project.proxies._jobs
        assert made(cache, "proxies") == [] and made(cache, "peaks") == []

    def test_dropping_a_folder_on_the_pool_adds_it_instead_of_importing(
        self, qt_app, page, shoot
    ):
        page.import_dropped([str(shoot)])
        assert page.browser.folders() == [str(shoot)]
        assert len(page.project.pool) == 0

    def test_dropping_files_still_imports_them(self, qt_app, page, shoot):
        page.import_dropped([str(shoot / "A.mp4")])
        assert [info.name for info in page.project.pool.all_media()] == ["A.mp4"]

    def test_double_clicking_a_file_imports_just_that_one(self, qt_app, page, shoot):
        page.browser.add_folder(shoot)
        activated = []
        page.media_activated.connect(activated.append)
        page.browser.folder_panel.file_activated.emit(str(shoot / "b.mp4"))
        assert [info.name for info in page.project.pool.all_media()] == ["b.mp4"]
        assert activated == [page.project.pool.all_media()[0].media_id]
        # Again: it is found, not imported a second time.
        page.browser.folder_panel.file_activated.emit(str(shoot / "b.mp4"))
        assert len(page.project.pool) == 1 and len(activated) == 2

    def test_dropping_a_tile_on_the_timeline_is_the_import(self, qt_app, page, shoot):
        """What a drag from the grid carries is what the timeline already takes."""
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QDropEvent

        page.browser.add_folder(shoot)
        model = page.browser.folder_panel.model
        row = next(r for r in range(model.rowCount()) if model.entry_at(r).name == "c.mp4")
        data = model.mimeData([model.index(row)])

        canvas = page.drop_timeline.panel.canvas
        _, top, height = canvas.track_rows()[0]
        point = QPoint(300, int(top + height / 2))
        canvas.dropEvent(
            QDropEvent(QPointF(point), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
        )
        assert [info.name for info in page.project.pool.all_media()] == ["c.mp4"]
        assert len(list(page.project.timeline.all_clips())) == 2

    def test_a_file_in_the_project_is_marked_on_its_tile(self, qt_app, page, shoot):
        page.browser.add_folder(shoot)
        model = page.browser.folder_panel.model
        assert model._in_project == set()
        page.project.import_paths([shoot / "A.mp4"])
        assert model._in_project == {str(shoot / "A.mp4")}
        page.project.pool.remove_ids([page.project.pool.all_media()[0].media_id])
        assert model._in_project == set()

    def test_selecting_a_file_shows_its_details_without_importing(
        self, qt_app, page, shoot
    ):
        page.browser.add_folder(shoot)
        page.browser.folder_panel.file_selected.emit(str(shoot / "A.mp4"))
        assert page.details.title.text() == "A.mp4"
        assert "640×360" in page.details._fields["Video"].text()
        assert page.details._fields["Proxy"].text() == "made when you use the clip"
        assert len(page.project.pool) == 0

    def test_subfolders_open_and_up_stops_at_the_added_folder(self, qt_app, page, shoot):
        page.browser.add_folder(shoot)
        panel = page.browser.folder_panel
        assert not panel.up_button.isEnabled()
        panel.model.set_folder(shoot / "takes")
        assert panel.model.counts() == (0, 1)
        assert panel.up_button.isEnabled()
        assert panel.path_label.text() == f"{shoot.name} / takes"
        panel.go_up()
        assert panel.model.folder == shoot
        panel.go_up()
        assert panel.model.folder == shoot, "never above the folder that was added"

    def test_folders_are_remembered_and_removing_one_only_forgets_it(
        self, qt_app, page, shoot
    ):
        page.browser.add_folder(shoot)
        page.browser.add_folder(shoot)
        assert folders.saved_folders() == [str(shoot)], "added once, not twice"
        page.browser.remove_folder(1)
        assert folders.saved_folders() == []
        assert shoot.is_dir() and (shoot / "A.mp4").exists()


class TestDraggingTheSameTileAgain:
    def test_a_file_already_in_the_project_can_still_be_dropped(self, qt_app, page, shoot):
        """It came back from the importer as "nothing new", and the drop was
        treated as a drop of nothing — the tile with the tick on it could not
        be put on the timeline a second time."""
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QDropEvent

        page.browser.add_folder(shoot)
        model = page.browser.folder_panel.model
        row = next(r for r in range(model.rowCount()) if model.entry_at(r).name == "c.mp4")
        canvas = page.drop_timeline.panel.canvas
        _, top, height = canvas.track_rows()[0]

        for frame in (0, 200):
            data = model.mimeData([model.index(row)])
            canvas._drop_frame = frame
            canvas.dropEvent(QDropEvent(QPointF(QPoint(300, int(top + height / 2))),
                                        Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
        assert len(page.project.pool) == 1, "imported once"
        placed = [c for c in page.project.timeline.all_clips() if c.kind == "video"]
        assert [c.tl_start for c in sorted(placed, key=lambda c: c.tl_start)] == [0, 200], (
            "placed both times"
        )
