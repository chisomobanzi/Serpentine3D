"""The Windows routes feed the same place the Linux ones do, so while a
calibration listens it gets their motion too and the view stays put."""

import json
import struct

import pytest


@pytest.fixture
def win(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({}))
    monkeypatch.setenv("SERP3D_CONFIG", str(cfg))
    monkeypatch.setenv("SERP3D_AUTOSAVE_DIR", str(tmp_path / "as"))
    import serpentine3d.ui.spacemouse as sm_mod
    monkeypatch.setattr(sm_mod, "SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_evdev", lambda self: None)
    from serpentine3d.app import MainWindow
    w = MainWindow()
    yield w
    w._saved_revision = w.scene.revision
    w.close()


def _sdk_motion(axes):
    words = [0] * 16
    words[0] = 2                      # motion
    words[5:11] = list(axes)
    return struct.pack("16i", *words)


def test_a_3dxware_motion_goes_to_the_calibration(win):
    sm, cam = win.spacemouse, win.viewport.camera
    before = cam.state()
    got = []
    sm.capture = got.append
    sm.feed_sdk_event(_sdk_motion((0, 0, 0, 0, 1500, 0)), scale=350.0 / 1500.0)
    assert len(got) == 1 and got[0][4] == pytest.approx(350.0)
    assert cam.state() == before


def test_a_raw_hid_report_goes_to_the_calibration(win):
    sm, cam = win.spacemouse, win.viewport.camera
    before = cam.state()
    got = []
    sm.capture = got.append
    sm.feed_hid_report(struct.pack("<Bhhhhhh", 1, 300, 0, 0, 0, 0, 0))
    assert len(got) == 1 and got[0][0] == 300   # raw x is spacenavd's x
    assert cam.state() == before
