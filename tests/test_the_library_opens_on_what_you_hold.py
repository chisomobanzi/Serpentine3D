"""Ctrl+Shift+P opens the Library: a sheet of every tool, opening on what
can take what you hold. Typing searches, the arrows move, Enter runs,
Ctrl+D pins, Esc closes; the footer says the word to type next time."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication

from serpentine3d.core import geometry as g


@pytest.fixture
def windows(tmp_path, monkeypatch, _qapp):
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    monkeypatch.setenv("SERP3D_AUTOSAVE_DIR", str(tmp_path / "autosave"))
    opened = []

    def open_window():
        from serpentine3d.app import MainWindow
        window = MainWindow()
        opened.append(window)
        window.resize(1400, 900)
        window.show()
        _qapp.processEvents()
        return window

    yield open_window
    for window in opened:
        library = getattr(window, "_library", None)
        if library is not None:
            library.close()
            library.deleteLater()
        window.processor.cancel()
        window.mark_saved()
        window.close()


def _open(window):
    window._shortcut_actions["commandpalette"].trigger()
    QApplication.processEvents()
    return window._library


def _tiles(library):
    return [library.entry_at(i).label for i in range(library.tiles.count())]


def _nav(library):
    return [library.nav.item(i).text() for i in range(library.nav.count())]


def _key(library, key, modifier=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(library.search, key, modifier)
    QApplication.processEvents()


def _two_curves(window):
    a = window.scene.add(g.make_line((0, 0, 0), (10, 0, 0)))
    b = window.scene.add(g.make_line((0, 5, 0), (10, 5, 0)))
    window.selection.set([a.id, b.id])


def test_it_opens_on_what_you_hold(windows):
    window = windows()
    _two_curves(window)
    library = _open(window)
    assert library.isVisible()
    assert library.heading.text() == "For 2 curves"
    assert "take what you hold" in library.note.text()
    tiles = _tiles(library)
    assert tiles[:3] == ["Extrude", "Loft", "Sweep 1 rail"]
    first, second = (library.tiles.visualItemRect(library.tiles.item(i))
                     for i in (0, 1))
    assert first.y() == second.y() and second.x() >= first.right(), (
        "two tiles to a row on a sheet this wide")
    assert _nav(library)[:3] == ["For 2 curves", "Recent", "Pinned"]
    assert "Curve" in _nav(library) and "File" in _nav(library)
    assert "Ctrl+Shift+P" in [a.shortcut().toString()
                              for a in [window._shortcut_actions[
                                  "commandpalette"]]]


def test_enter_runs_the_highlighted_tool_and_closes(windows):
    window = windows()
    _two_curves(window)
    library = _open(window)
    _key(library, Qt.Key.Key_Right)
    assert library.current_entry().command == "loft"
    assert "loft" in library.word.text()
    _key(library, Qt.Key.Key_Return)
    assert not library.isVisible()
    assert window.command_line.recent_commands()[0] == "loft"
    assert any(o.kind == "surface" for o in window.scene.objects.values()), (
        "the held curves lofted")


def test_typing_searches_by_word_name_or_what_it_does(windows):
    window = windows()
    library = _open(window)
    QTest.keyClicks(library.search, "bu")
    QApplication.processEvents()
    assert _tiles(library)[0] == "Boolean union"
    assert library.heading.text() == "Results"
    assert library.nav.currentRow() == -1
    assert ">bu<" in library.word.text().replace(" ", "")
    library.search.setText("round corner")
    QApplication.processEvents()
    found = [library.entry_at(i).command
             for i in range(min(5, library.tiles.count()))]
    assert "fillet" in found, found


def test_nothing_found_says_what_to_try(windows):
    window = windows()
    library = _open(window)
    library.search.setText("qqqqzzzz")
    QApplication.processEvents()
    assert library.tiles.count() == 0
    assert "Nothing matches" in library.note.text()
    assert library.word.text() == ""
    _key(library, Qt.Key.Key_Return)          # Enter on nothing is nothing
    assert not window.processor.busy


def test_esc_clears_a_search_and_then_closes(windows):
    window = windows()
    library = _open(window)
    library.search.setText("loft")
    _key(library, Qt.Key.Key_Escape)
    assert library.search.text() == "" and library.isVisible()
    _key(library, Qt.Key.Key_Escape)
    assert not library.isVisible()


def test_ctrl_d_pins_and_the_pins_are_kept(windows):
    window = windows()
    library = _open(window)
    library.search.setText("loft")
    QApplication.processEvents()
    _key(library, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert library.current_entry().command == "loft"
    library.show_section("pinned")
    assert _tiles(library) == ["Loft"]
    library.close()
    again = _open(windows())
    again.show_section("pinned")
    assert _tiles(again) == ["Loft"], "pins outlast the window"
    _key(again, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert again.tiles.count() == 0


def test_a_family_shows_its_tools_and_tab_moves_on(windows):
    window = windows()
    library = _open(window)
    library.nav_to("Solid")
    assert library.heading.text() == "Solid"
    assert "Box" in _tiles(library)
    _key(library, Qt.Key.Key_Tab)
    assert library.heading.text() == "Transform"
    _key(library, Qt.Key.Key_Backtab)
    assert library.heading.text() == "Solid"


def test_with_nothing_held_it_opens_on_recent_or_else_curves(windows):
    window = windows()
    library = _open(window)
    assert library.heading.text() == "Curve", "nothing run yet"
    library.close()
    window.command_line.run_command("box")
    window.processor.cancel()
    library = _open(window)
    assert library.heading.text() == "Recent"
    assert _tiles(library)[0] == "Box"


def test_clicking_a_tile_runs_it(windows):
    window = windows()
    library = _open(window)
    library.nav_to("Solid")
    row = [library.entry_at(i).command
           for i in range(library.tiles.count())].index("sphere")
    rect = library.tiles.visualItemRect(library.tiles.item(row))
    QTest.mouseClick(library.tiles.viewport(), Qt.MouseButton.LeftButton,
                     pos=rect.center())
    QApplication.processEvents()
    assert window.processor.active.name == "sphere"
    assert not library.isVisible()


def test_the_capsule_opens_it_on_what_you_hold(windows):
    window = windows()
    _two_curves(window)
    window.capsule.refresh_now()
    menu = window.capsule._more_menu(window.capsule._held)
    entry = [a for a in menu.actions() if a.text() == "Library…"]
    assert entry, [a.text() for a in menu.actions()]
    entry[0].trigger()
    QApplication.processEvents()
    assert window._library.isVisible()
    assert window._library.heading.text() == "For 2 curves"


def _plus(window):
    window.capsule.refresh_now()
    plus = [b for b in window.capsule.widget.findChildren(QAbstractButton)
            if b.objectName() == "capsulePlus"]
    assert len(plus) == 1
    return plus[0]


def test_plus_on_the_capsule_opens_it(windows):
    """+ is every tool: the Library itself, not a menu with the Library at
    its foot. Holding nothing it opens on the first family; holding
    something, on what can take it."""
    window = windows()
    plus = _plus(window)
    assert plus.accessibleName() == "Library"
    assert "Ctrl+Shift+P" in plus.toolTip()
    plus.click()
    QApplication.processEvents()
    assert window._library.isVisible()
    assert window._library.heading.text() == "Curve"
    window._library.close()
    _two_curves(window)
    _plus(window).click()
    QApplication.processEvents()
    assert window._library.isVisible()
    assert window._library.heading.text() == "For 2 curves"
