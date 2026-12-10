"""While the calibrator listens, SpaceMouse motion goes to it and nowhere
else: the view stays where it is and the puck's buttons run nothing."""

import json
import socket
import struct
import time

import pytest


def _motion(x=0, y=0, z=0, rx=0, ry=0, rz=0, period=16):
    return struct.pack("iiiiiiii", 0, x, y, z, rx, ry, rz, period)


def _button(num, pressed=True):
    return struct.pack("iiiiiiii", 1 if pressed else 2, num, 0, 0, 0, 0, 0, 0)


def _pump_until(app, done, ms=3000):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if done():
            return True
    return False


@pytest.fixture
def win_sm(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({}))
    monkeypatch.setenv("SERP3D_CONFIG", str(cfg))
    monkeypatch.setenv("SERP3D_AUTOSAVE_DIR", str(tmp_path / "as"))
    monkeypatch.setenv("SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    import serpentine3d.ui.spacemouse as sm_mod
    monkeypatch.setattr(sm_mod, "SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_evdev", lambda self: None)
    from PySide6.QtWidgets import QApplication

    from serpentine3d.app import MainWindow
    w = MainWindow()
    a, b = socket.socketpair()
    w.spacemouse.attach_socket(b)
    yield w, w.spacemouse, a, QApplication.instance()
    a.close()
    w._saved_revision = w.scene.revision
    w.close()


def test_captured_motion_reaches_the_calibrator_and_not_the_view(win_sm):
    w, sm, feed, app = win_sm
    cam = w.viewport.camera
    before = cam.state()
    got = []
    sm.capture = got.append
    feed.sendall(_motion(ry=300, z=-40))
    assert _pump_until(app, lambda: got), "the motion never reached the calibrator"
    assert got[0] == [0, 0, -40, 0, 300, 0]
    assert cam.state() == before


def test_capture_works_with_navigation_switched_off(win_sm):
    w, sm, feed, app = win_sm
    w.cfg.set("spacemouse", "enabled", False)
    got = []
    sm.capture = got.append
    feed.sendall(_motion(x=200))
    assert _pump_until(app, lambda: got), "calibrating needs no navigation"


def test_buttons_run_nothing_while_calibrating(win_sm):
    w, sm, feed, app = win_sm
    ran = []
    w.run_command = ran.append
    got = []
    sm.capture = got.append
    feed.sendall(_button(0) + _motion(y=100))
    assert _pump_until(app, lambda: got)
    assert ran == []


def test_letting_go_of_capture_gives_the_view_back(win_sm):
    w, sm, feed, app = win_sm
    cam = w.viewport.camera
    sm.capture = lambda m: None
    sm.capture = None
    az0 = cam.azimuth
    feed.sendall(_motion(ry=350))
    assert _pump_until(app, lambda: cam.azimuth != az0), "the twist never came"
