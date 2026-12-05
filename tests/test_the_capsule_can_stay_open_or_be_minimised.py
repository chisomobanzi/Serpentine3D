"""How present the capsule is, your choice: always open, shrinking while
the view moves (the default), minimised to a sliver you click to open, or
off. The tool strip stays an option beside it, whichever you choose."""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QMenu

MODES = ["Always open", "Shrinks while you orbit", "Minimised", "Off"]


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
        window.viewport.resize(1000, 640)
        _qapp.processEvents()
        _settle(window)
        return window

    yield open_window
    for window in opened:
        window.processor.cancel()
        window.mark_saved()
        window.close()


def _settle(window):
    QApplication.processEvents()
    window.capsule.refresh_now()
    window.capsule.finish_animation()


def _view_menu(window) -> QMenu:
    return next(a.menu() for a in window.menuBar().actions()
                if a.text().replace("&", "") == "View")


def _capsule_menu(window) -> QMenu:
    # Not through QAction.menu(): PySide deletes a submenu when the
    # wrapper that call returns is collected.
    menu = window._capsule_menu
    assert menu.title() == "Capsule"
    assert menu.menuAction() in _view_menu(window).actions()
    return menu


def _choose(window, label):
    action, = [a for a in _capsule_menu(window).actions()
               if a.text() == label]
    action.trigger()
    _settle(window)


def _full_height(window):
    return window.capsule._size.height()


def test_the_view_menu_offers_four_ways_and_the_strip(windows):
    window = windows()
    actions = [a for a in _capsule_menu(window).actions()
               if not a.isSeparator()]
    assert [a.text() for a in actions] == MODES + ["Position"]
    actions = actions[:4]
    assert all(a.isCheckable() for a in actions)
    assert [a.text() for a in actions if a.isChecked()] == [
        "Shrinks while you orbit"]
    strip, = [a for a in _view_menu(window).actions()
              if a.text() == "Tools Toolbar"]
    assert strip.isChecked() and window._tools_toolbar.isVisible(), (
        "the strip stays, beside the capsule")
    assert window.capsule.widget.isVisible()


def test_always_open_does_not_shrink_while_the_view_moves(windows):
    window = windows()
    _choose(window, "Always open")
    full = window.capsule.widget.height()
    window.active_viewport.cameraMoved.emit()
    window.capsule.finish_animation()
    assert window.capsule.widget.height() == full
    assert windows().capsule.mode == "open", "the choice is kept"


def test_minimised_is_a_sliver_a_click_opens(windows):
    window = windows()
    _choose(window, "Minimised")
    capsule = window.capsule
    assert capsule.widget.isVisible()
    assert capsule.openness == 0.0
    assert capsule.pill.height() < _full_height(window) / 4, "a sliver"
    assert capsule.widget.width() >= 90 and capsule.widget.height() >= 20, (
        "with room round it to hit")
    QTest.mouseClick(capsule.widget, Qt.MouseButton.LeftButton,
                     pos=capsule.widget.rect().center())
    capsule.finish_animation()
    assert capsule.openness == 1.0
    assert capsule.widget.height() >= _full_height(window)
    capsule.tuck()
    capsule.finish_animation()
    assert capsule.openness == 0.0
    assert windows().capsule.mode == "minimised", "the choice is kept"


def test_minimised_stays_down_while_a_command_runs(windows):
    window = windows()
    _choose(window, "Minimised")
    window.command_line.run_command("circle")
    _settle(window)
    capsule = window.capsule
    assert capsule.openness == 0.0, "it waits to be asked"
    assert capsule.busy_tint, "but says a command is waiting"
    capsule.peek()
    _settle(window)
    titles = [w.text() for w in capsule.widget.findChildren(QLabel)
              if w.objectName() == "capsuleTitle" and w.isVisible()]
    assert titles == ["Circle"]


def test_a_peek_tucks_away_once_the_mouse_leaves(windows):
    window = windows()
    _choose(window, "Minimised")
    capsule = window.capsule
    capsule.peek()
    capsule.finish_animation()
    QTest.mouseMove(window.active_viewport, QPoint(5, 5))
    capsule._tuck_later.timeout.emit()
    capsule.finish_animation()
    assert capsule.openness == 0.0


def _mouse_leaves(window):
    """The mouse goes off into the view, and the wait for it is over."""
    capsule = window.capsule
    capsule.mouse_near(False)
    _settle(window)
    if capsule._tuck_later.isActive():
        capsule._tuck_later.stop()
        capsule._tuck_later.timeout.emit()
    capsule.finish_animation()


def _chips(window):
    return [b.text() for b in window.capsule.widget.findChildren(
        QAbstractButton) if b.objectName() in ("capsuleAnswer",
                                               "capsuleOption")
        and b.isVisible()]


def test_a_command_started_from_a_peek_keeps_it_open_until_done(windows):
    """Its options turn up while you work in the view, so the capsule
    stays open to click them, and tucks away once the command is done."""
    window = windows()
    _choose(window, "Minimised")
    capsule = window.capsule
    capsule.peek()
    capsule.mouse_near(True)
    _settle(window)
    circle, = [b for b in capsule.widget.findChildren(QAbstractButton)
               if b.accessibleName() == "Circle"]
    circle.click()
    _settle(window)
    assert window.processor.busy
    _mouse_leaves(window)
    assert capsule.openness == 1.0, "open while the command runs"
    assert "3Point" in _chips(window), "its choices there to click"

    window.active_viewport.cameraMoved.emit()
    capsule.finish_animation()
    assert capsule.openness == 0.0, "out of the way while the view turns"
    capsule.settle_now()
    capsule.finish_animation()
    assert capsule.openness == 1.0, "and back for the rest of the command"

    window.processor.provide_text("0,0,0")
    window.processor.provide_text("5")
    _settle(window)
    assert not window.processor.busy
    # the mouse has been out in the view all along: nothing else moves
    assert capsule._tuck_later.isActive(), "done, it waits a moment"
    capsule._tuck_later.stop()
    capsule._tuck_later.timeout.emit()
    capsule.finish_animation()
    assert capsule.openness == 0.0, "then tucks away"


def test_the_gold_sliver_clicked_mid_command_stays_open_for_it(windows):
    window = windows()
    _choose(window, "Minimised")
    window.command_line.run_command("circle")
    _settle(window)
    capsule = window.capsule
    assert capsule.openness == 0.0
    capsule.peek()
    _mouse_leaves(window)
    assert capsule.openness == 1.0
    window.processor.cancel()
    _settle(window)
    _mouse_leaves(window)
    assert capsule.openness == 0.0


def test_off_hides_it_even_while_a_command_runs(windows):
    window = windows()
    _choose(window, "Off")
    capsule = window.capsule.widget
    assert capsule is None or not capsule.isVisible()
    window.command_line.run_command("circle")
    _settle(window)
    capsule = window.capsule.widget
    assert capsule is None or not capsule.isVisible()
    assert windows().capsule.mode == "off", "the choice is kept"


def test_right_click_offers_the_same_choices_and_the_strip(windows):
    window = windows()
    menu = window.capsule._context_menu()
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts[:4] == MODES
    assert "Tools Toolbar" in texts
    assert "Position" in texts
    strip, = [a for a in menu.actions() if a.text() == "Tools Toolbar"]
    strip.trigger()
    QApplication.processEvents()
    assert not window._tools_toolbar.isVisible()
    assert window.capsule.widget.isVisible(), "the capsule is not the strip"
    mode, = [a for a in menu.actions() if a.text() == "Minimised"]
    mode.trigger()
    _settle(window)
    assert window.capsule.mode == "minimised"
    checked = [a.text() for a in _capsule_menu(window).actions()
               if a.isChecked()]
    assert checked == ["Minimised"], "both menus say the same"
