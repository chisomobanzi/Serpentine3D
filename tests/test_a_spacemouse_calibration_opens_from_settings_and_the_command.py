"""The ways into calibrating, and back out of it: the `spacemouse` command
and Settings > Mouse both open it, and both can reset to the defaults."""

import json

import pytest
from PySide6.QtWidgets import QApplication

from serpentine3d.ui.spacemouse import DEFAULT_AXIS_MAP

SWAPPED = {"pan_x": [1, -1], "pan_y": [0, 1], "zoom": [2, 1],
           "orbit_x": [4, 1], "orbit_y": [3, -1]}


@pytest.fixture
def win(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"spacemouse": {"invert_orbit": True}}))
    monkeypatch.setenv("SERP3D_CONFIG", str(cfg))
    monkeypatch.setenv("SERP3D_AUTOSAVE_DIR", str(tmp_path / "as"))
    monkeypatch.setenv("SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    import serpentine3d.ui.spacemouse as sm_mod
    monkeypatch.setattr(sm_mod, "SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_evdev", lambda self: None)
    from serpentine3d.app import MainWindow
    w = MainWindow()
    yield w
    from serpentine3d.ui.spacemouse_calibrate import SpaceMouseCalibrationDialog
    for d in QApplication.instance().topLevelWidgets():
        if isinstance(d, SpaceMouseCalibrationDialog):
            d.reject()
            d.deleteLater()
    w._saved_revision = w.scene.revision
    w.close()


def _calibrators(w):
    from serpentine3d.ui.spacemouse_calibrate import SpaceMouseCalibrationDialog
    return [d for d in QApplication.instance().topLevelWidgets()
            if isinstance(d, SpaceMouseCalibrationDialog) and d.isVisible()]


def test_the_command_opens_the_calibration(win):
    win.processor.run("spacemouse calibrate")
    found = _calibrators(win)
    assert len(found) == 1
    assert win.spacemouse.capture is not None
    found[0].reject()
    assert win.spacemouse.capture is None


def test_the_command_resets_to_the_defaults(win):
    win.cfg.set("spacemouse", "axis_map", SWAPPED)
    win.processor.run("spacemouse reset")
    assert win.spacemouse._axis_map() == DEFAULT_AXIS_MAP


def test_settings_opens_it_over_itself_and_shows_what_it_saved(win):
    from serpentine3d.ui.settings_dialog import SettingsDialog
    s = SettingsDialog(win)
    try:
        assert s.cb_sm_orbit.isChecked()
        s.sm_calibrate_button.click()
        cal = s.sm_calibration
        assert cal.parent() is s, "a calibrator under a modal Settings must belong to it"
        # a puck whose sideways movement is on axis 1, saved in camera mode
        cal.frame = {"right": (1, 1), "up": (0, 1), "away": (2, 1),
                     "tilt_away": (3, -1), "twist_cw": (4, 1)}
        cal._save()
        assert not s.cb_sm_orbit.isChecked(), "Settings must show the inverts were cleared"
        s._mouse_changed()                  # any later change on the page
        assert win.cfg.get("spacemouse", "invert_orbit") is False
        assert win.spacemouse._axis_map()["pan_x"] == (1, -1)
    finally:
        s.reject()
        s.deleteLater()


def test_settings_resets_the_mapping(win):
    from serpentine3d.ui.settings_dialog import SettingsDialog
    win.cfg.set("spacemouse", "axis_map", SWAPPED)
    s = SettingsDialog(win)
    try:
        s.sm_reset_button.click()
        assert win.spacemouse._axis_map() == DEFAULT_AXIS_MAP
    finally:
        s.reject()
        s.deleteLater()
