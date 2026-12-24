"""Backspace deletes what is selected, as Delete does.

The key marked delete on a Mac keyboard is Backspace to Qt, so only the
Delete key (fn+delete there) deleted anything and Mac users had to type
`delete`. Rhino deletes on both. Typing in the command line still only
edits the text.
"""

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from serpentine3d.core import geometry as g


@pytest.fixture
def open_window(tmp_path, monkeypatch):
    from serpentine3d.app import MainWindow
    windows = []

    def create(settings=None):
        path = tmp_path / f"settings-{len(windows)}.json"
        if settings is not None:
            path.write_text(json.dumps(settings), encoding="utf-8")
        monkeypatch.setenv("SERP3D_CONFIG", str(path))
        window = MainWindow()
        windows.append(window)
        window.set_view_layout("single")
        window.show()
        window.activateWindow()
        QApplication.processEvents()
        return window

    yield create
    for window in windows:
        window.processor.cancel()
        window.mark_saved()
        window.close()
    QApplication.processEvents()


def _picked_line(window):
    line = window.scene.add(g.make_line((0, 0, 0), (10, 0, 0)))
    window.selection.set([line.id])
    return line


def _press(widget, key):
    widget.setFocus(Qt.FocusReason.OtherFocusReason)
    QApplication.processEvents()
    QTest.keyClick(widget, key)
    QApplication.processEvents()


@pytest.mark.parametrize("key", [Qt.Key.Key_Backspace, Qt.Key.Key_Delete],
                         ids=["backspace", "delete"])
def test_the_key_deletes_the_selected_object(open_window, key):
    window = open_window()
    line = _picked_line(window)
    _press(window.viewport, key)
    assert window.scene.get(line.id) is None


def test_settings_saved_before_get_backspace_too(open_window):
    window = open_window({"shortcuts": {"Ctrl+E": "top"},
                          "shortcut_defaults_version": 1})
    line = _picked_line(window)
    _press(window.viewport, Qt.Key.Key_Backspace)
    assert window.scene.get(line.id) is None


def test_a_factory_key_removed_before_stays_removed(tmp_path):
    """The upgrade adds Backspace and nothing else: settings saved after
    the factory keys were first merged in say which ones the user took
    out, and they stay out."""
    from serpentine3d.utils.config import DEFAULT_SHORTCUTS, Config
    shortcuts = {key: command for key, command in DEFAULT_SHORTCUTS.items()
                 if key not in ("Backspace", "F10")}
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"shortcuts": shortcuts,
                                "shortcut_defaults_version": 1}),
                    encoding="utf-8")
    kept = Config(str(path)).get("shortcuts")
    assert kept["Backspace"] == "delete"
    assert "F10" not in kept


def test_every_version_names_the_factory_keys_it_added():
    from serpentine3d.utils.config import (
        DEFAULT_SHORTCUTS,
        SHORTCUT_DEFAULTS_VERSION,
        SHORTCUTS_ADDED_IN,
    )
    assert set(SHORTCUTS_ADDED_IN) == set(
        range(2, SHORTCUT_DEFAULTS_VERSION + 1))
    for keys in SHORTCUTS_ADDED_IN.values():
        assert keys and all(key in DEFAULT_SHORTCUTS for key in keys)


def test_backspace_bound_to_something_else_keeps_that(open_window,
                                                      monkeypatch):
    window = open_window({"shortcuts": {"Backspace": "zoomextents"},
                          "shortcut_defaults_version": 1})
    fired = []
    monkeypatch.setattr(window, "run_command", fired.append)
    line = _picked_line(window)
    _press(window.viewport, Qt.Key.Key_Backspace)
    assert fired == ["zoomextents"]
    assert window.scene.get(line.id) is not None


def test_backspace_in_an_empty_command_line_deletes_the_pick(open_window):
    """Typing a command leaves the keyboard in the command line, and an
    empty prompt hands Backspace to the model, as it does Delete (#97)."""
    window = open_window()
    line = _picked_line(window)
    _press(window.command_line.input, Qt.Key.Key_Backspace)
    assert window.scene.get(line.id) is None
    assert window.command_line.input.hasFocus()


def test_backspace_in_the_command_line_only_edits_the_text(open_window):
    window = open_window()
    line = _picked_line(window)
    field = window.command_line.input
    field.setFocus(Qt.FocusReason.OtherFocusReason)
    QTest.keyClicks(field, "mov")
    QTest.keyClick(field, Qt.Key.Key_Backspace)
    QApplication.processEvents()
    assert field.text().startswith("mo")
    assert window.scene.get(line.id) is not None


def test_undo_brings_it_back(open_window):
    window = open_window()
    line = _picked_line(window)
    _press(window.viewport, Qt.Key.Key_Backspace)
    window.history.undo()
    assert window.scene.get(line.id) is not None


def _dragging(window, handle):
    box = window.scene.add(g.make_box((0, 0, 0), 2, 2, 2))
    window.selection.set([box.id])
    viewport = window.viewport
    assert viewport.gumball.begin_drag(
        handle, viewport.width() / 2, viewport.height() / 2,
        Qt.KeyboardModifier.NoModifier)
    return box


def test_backspace_while_typing_a_gumball_distance_takes_back_a_digit(
        open_window):
    """The distance typed mid-drag is the gumball's, and so is the key that
    corrects it. It must not delete what is being dragged."""
    window = open_window()
    box = _dragging(window, ("move", 0))
    for key in (Qt.Key.Key_5, Qt.Key.Key_5, Qt.Key.Key_Backspace):
        _press(window.viewport, key)
    assert window.scene.get(box.id) is not None
    assert window.viewport.gumball.drag["typed"] == "5"


def test_backspace_mid_drag_never_deletes_what_is_held(open_window):
    """A plane handle takes no typing, and Backspace still leaves it be."""
    window = open_window()
    box = _dragging(window, ("pad", 2))
    _press(window.viewport, Qt.Key.Key_Backspace)
    assert window.scene.get(box.id) is not None
    assert window.viewport.gumball.drag is not None
