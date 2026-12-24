"""Smart guides have a button on the bar under the command line, beside
Gumball, where Rhino keeps SmartTrack.

It is the same switch as Toggle Smart Guides and `smarttrack`: it is saved,
it drops the tracked points when it goes off, and whichever of them is used,
the others follow.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    from serpentine3d.app import MainWindow
    w = MainWindow()
    try:
        yield w
    finally:
        w.processor.cancel()
        w.mark_saved()
        w.close()
        QApplication.processEvents()


def _order(bar):
    lay = bar.layout()
    items = (lay.itemAt(i).widget() for i in range(lay.count()))
    return [w.text() for w in items if w is not None and hasattr(w, "text")]


def test_the_bar_has_a_guides_button_that_starts_on(window):
    button = window.osnap_bar._guides
    assert button.text() == "Guides"
    assert button.isCheckable()
    assert button.isChecked() and window.viewport.snaps.guides.enabled


def test_it_sits_between_ortho_and_gumball(window):
    order = _order(window.osnap_bar)
    at = order.index("Guides")
    assert order[at - 1:at + 2] == ["Ortho", "Guides", "Gumball"]


def test_the_button_switches_them_off_and_on_and_is_remembered(window):
    sg = window.viewport.snaps.guides
    button = window.osnap_bar._guides
    button.setChecked(False)
    assert not sg.enabled
    assert window.cfg.get("smart_guides", "enabled") is False
    button.setChecked(True)
    assert sg.enabled
    assert window.cfg.get("smart_guides", "enabled") is True


def test_switching_off_mid_pick_keeps_the_pick_and_drops_the_points(window):
    sg = window.viewport.snaps.guides
    window.run_command("polyline")
    sg.track((1.0, 2.0, 0.0))
    repaints = []
    window.viewport.guidesChanged.connect(lambda: repaints.append(1))
    window.osnap_bar._guides.setChecked(False)
    assert window.processor.busy and window.processor.active.name == "polyline"
    assert sg.tracked == []
    assert repaints, "the tracked point's cross would stay drawn"


def test_the_command_moves_the_button(window):
    button = window.osnap_bar._guides
    window.run_command("smarttrack")
    assert not button.isChecked()
    window.run_command("smarttrack")
    assert button.isChecked()


def test_the_command_mid_pick_moves_the_button(window):
    button = window.osnap_bar._guides
    window.run_command("line")
    window.run_command("smarttrack")
    assert window.processor.busy
    assert not button.isChecked()


def test_settings_move_the_button(window):
    from serpentine3d.ui.settings_dialog import SettingsDialog
    dialog = SettingsDialog(window)
    try:
        dialog.sg_master.setChecked(False)
        assert not window.osnap_bar._guides.isChecked()
        dialog.sg_master.setChecked(True)
        assert window.osnap_bar._guides.isChecked()
    finally:
        dialog.deleteLater()


def test_on_a_mac_the_tip_names_the_keys_a_mac_has(monkeypatch):
    """Qt's Ctrl is ⌘ on macOS and its Alt is ⌥: told to tap Ctrl, a Mac
    user taps Control, which Qt calls Meta, and nothing happens."""
    from serpentine3d.ui import ctrl_tap
    monkeypatch.setattr(ctrl_tap.sys, "platform", "darwin")
    assert ctrl_tap.key_names() == ("⌘", "⌥")
    monkeypatch.setattr(ctrl_tap.sys, "platform", "win32")
    assert ctrl_tap.key_names() == ("Ctrl", "Alt")


def test_the_tip_and_the_settings_page_use_those_names(window, monkeypatch):
    from serpentine3d.ui import ctrl_tap
    from serpentine3d.ui.osnap_bar import OsnapBar
    from serpentine3d.ui.settings_dialog import SettingsDialog
    monkeypatch.setattr(ctrl_tap.sys, "platform", "darwin")
    bar = OsnapBar(window.viewport, None)
    dialog = SettingsDialog(window)
    try:
        tip = bar._guides.toolTip()
        assert "tap ⌘" in tip and "hold ⌥" in tip and "Ctrl" not in tip
        from PySide6.QtWidgets import QLabel
        said = [lab.text() for lab in dialog.findChildren(QLabel)
                if "smart" in lab.text().lower() or "track" in lab.text()]
        assert any("tap ⌘" in s and "hold ⌥" in s for s in said), said
        assert not any("Ctrl" in s for s in said), said
    finally:
        bar.deleteLater()
        dialog.deleteLater()


def test_the_button_moves_the_settings_page_next_time(window):
    from serpentine3d.ui.settings_dialog import SettingsDialog
    window.osnap_bar._guides.setChecked(False)
    dialog = SettingsDialog(window)
    try:
        assert not dialog.sg_master.isChecked()
    finally:
        dialog.deleteLater()
