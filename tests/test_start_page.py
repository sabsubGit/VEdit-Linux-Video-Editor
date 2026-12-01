"""The start page and the list of recent projects behind it."""

from __future__ import annotations

import os
import time

import pytest

from vedit.core import recent
from vedit.core.project import Project


@pytest.fixture(autouse=True)
def empty_list():
    recent.clear()
    yield
    recent.clear()


@pytest.fixture
def window(qt_app, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    from vedit.app import MainWindow

    win = MainWindow(Project())
    win.resize(1400, 850)
    win.show()
    qt_app.processEvents()
    yield win
    win.project.undo.mark_clean()
    win.engine.stop()
    win.close()


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    return path


class TestTheList:
    def test_newest_first_and_no_duplicates(self, tmp_path):
        a, b = touch(tmp_path / "a.vedit"), touch(tmp_path / "b.vedit")
        recent.add(a)
        recent.add(b)
        recent.add(a)
        assert [p.name for p in recent.projects()] == ["a", "b"]

    def test_it_is_capped(self, tmp_path):
        for index in range(recent.LIMIT + 5):
            recent.add(tmp_path / f"p{index}.vedit")
        found = recent.projects()
        assert len(found) == recent.LIMIT
        assert found[0].name == f"p{recent.LIMIT + 4}"

    def test_a_single_entry_survives_the_round_trip(self, tmp_path):
        """QSettings hands a one-item list back as a bare string."""
        recent.add(touch(tmp_path / "only.vedit"))
        assert [p.name for p in recent.projects()] == ["only"]

    def test_a_missing_file_is_kept_and_says_so(self, tmp_path):
        recent.add(tmp_path / "gone.vedit")
        (found,) = recent.projects()
        assert not found.exists and found.modified == "missing"

    def test_when_it_was_saved_reads_like_a_person_said_it(self, tmp_path):
        path = touch(tmp_path / "p.vedit")
        project = recent.RecentProject(path)
        assert project.modified.startswith("today ")
        old = time.time() - 4 * 86400
        os.utime(path, (old, old))
        assert project.modified == "4 days ago"

    def test_remove_and_clear(self, tmp_path):
        a, b = touch(tmp_path / "a.vedit"), touch(tmp_path / "b.vedit")
        recent.add(a)
        recent.add(b)
        recent.remove(a)
        assert [p.name for p in recent.projects()] == ["b"]
        recent.clear()
        assert recent.projects() == []


class TestTheStartPage:
    def test_saving_and_opening_put_a_project_on_it(self, qt_app, window, tmp_path):
        from vedit.app import START_PAGE

        assert window._write(str(tmp_path / "first.vedit"))
        assert window._write(str(tmp_path / "second.vedit"))
        window.show_start()
        assert window.stack.currentIndex() == START_PAGE
        assert window.page_bar.group.checkedId() == -1, "no tab claims the start page"
        assert window.start_page.recent_list.count() == 2
        assert not window.start_page.empty.isVisible()

    def test_choosing_one_opens_it_and_goes_to_the_timeline(self, qt_app, window, tmp_path):
        first = tmp_path / "first.vedit"
        window._write(str(first))
        window._write(str(tmp_path / "second.vedit"))
        window.show_start()

        window.start_page.project_chosen.emit(str(first))
        assert window.project.display_name == "first"
        assert window.stack.currentIndex() == 1
        assert window.page_bar.group.checkedId() == 1
        assert recent.projects()[0].name == "first", "and it moves to the top"

    def test_new_project_leaves_for_the_media_page(self, qt_app, window):
        window.show_start()
        window.start_page.new_requested.emit()
        assert window.stack.currentIndex() == 0

    def test_opening_a_project_elsewhere_does_not_change_page(self, qt_app, window, tmp_path):
        """Only the start page hands you on; from the Render page, File > Open
        should leave you on the Render page."""
        path = tmp_path / "p.vedit"
        window._write(str(path))
        window.show_page(3)
        window.open_path(str(path))
        assert window.stack.currentIndex() == 3

    def test_an_empty_list_says_what_will_appear(self, qt_app, window):
        window.show_start()
        assert window.start_page.recent_list.count() == 0
        assert window.start_page.empty.isVisible()

    def test_the_open_recent_menu_matches(self, qt_app, window, tmp_path):
        window._write(str(tmp_path / "kept.vedit"))
        recent.add(tmp_path / "gone.vedit")
        window._fill_recent_menu()
        actions = [a for a in window.recent_menu.actions() if not a.isSeparator()]
        assert actions[0].text().startswith("gone") and not actions[0].isEnabled()
        assert actions[1].text().startswith("kept") and actions[1].isEnabled()
        assert actions[-1].text() == "Clear This List"

    def test_forgetting_a_row_removes_only_the_entry(self, qt_app, window, tmp_path):
        path = tmp_path / "p.vedit"
        window._write(str(path))
        window.show_start()
        window.start_page._forget(str(path))
        assert window.start_page.recent_list.count() == 0
        assert path.exists(), "the project file itself is not touched"
