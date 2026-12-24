"""A first launch opens on the capsule, always open, and no tool strip: one
place to start tools from, which shows what can take what you hold. Anyone
coming from an earlier version keeps the strip they had, and the capsule
waits minimised until a command asks something. Either way the choice is
kept, and the welcome screen says where the strip went."""

import json

import pytest
from PySide6.QtWidgets import QLabel, QToolBar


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
        window.setUpdatesEnabled(False)
        window.show()
        _qapp.processEvents()
        return window

    yield open_window
    for window in opened:
        window.processor.cancel()
        window.mark_saved()
        window.close()


def _strip(window) -> QToolBar:
    bar, = window.findChildren(QToolBar, "toolPalette")
    return bar


def _stored(tmp_path) -> dict:
    return json.loads((tmp_path / "settings.json").read_text())


def _close(window):
    window.mark_saved()
    window.close()


def test_a_first_launch_has_the_capsule_open_and_no_strip(windows, tmp_path):
    window = windows()
    assert window.first_launch
    assert _strip(window).isHidden()
    assert window.capsule.mode == "open"
    assert _stored(tmp_path)["capsule"]["mode"] == "open", "kept at once"


def test_the_second_launch_keeps_the_first_ones_choice(windows):
    _close(windows())
    again = windows()
    assert not again.first_launch
    assert _strip(again).isHidden()
    assert again.capsule.mode == "open"


def test_an_earlier_version_keeps_its_strip_and_minimises_the_capsule(
        windows, tmp_path):
    """0.14 saved a window layout with the strip in it and knew nothing of
    a capsule."""
    window = windows()
    _strip(window).show()
    _close(window)
    stored = _stored(tmp_path)
    del stored["capsule"]
    (tmp_path / "settings.json").write_text(json.dumps(stored))
    upgraded = windows()
    assert not upgraded.first_launch
    assert not _strip(upgraded).isHidden(), "the strip it had"
    assert upgraded.capsule.mode == "minimised"
    assert _stored(tmp_path)["capsule"]["mode"] == "minimised"


def test_a_way_of_showing_you_chose_is_kept(windows, tmp_path):
    _close(windows())
    stored = _stored(tmp_path)
    stored["capsule"]["mode"] = "auto"
    (tmp_path / "settings.json").write_text(json.dumps(stored))
    assert windows().capsule.mode == "auto"


def _hints(dialog) -> list[str]:
    return [label.text() for label in dialog.findChildren(QLabel)
            if label.objectName() == "toolsHint"]


def test_the_welcome_screen_says_where_the_strip_went(windows):
    from serpentine3d.ui.welcome import WelcomeScreen
    window = windows()
    hint, = _hints(WelcomeScreen(window))
    assert "View" in hint and "Tools Toolbar" in hint
    assert "+" in hint, "and where every tool is"
    _strip(window).show()
    assert _hints(WelcomeScreen(window)) == [], "nothing to say with it up"
