"""One gesture, one report: the Universal Receiver form must move the camera.

Many 3Dconnexion devices -- the Universal Receiver among them (VID 0x256F,
PID 0xC652, 13-byte input reports on the development machine) -- do not split
a gesture into a translation report and a rotation report. They pack all six
axes into a single report ID 1. A user holding such a puck pushes and twists
at once, so the whole gesture must reach the camera: the one-report form has
to move the view exactly as the two-report form does, same sign and same
magnitude, or half of every gesture is silently thrown away.
"""

import socket
import struct
import time

import pytest


def _hid3(report_id, a, b, c):
    """A split USB HID report: ID byte then three int16 LE raw axes.

    Report ID 1 carries raw axes 0, 1, 2; report ID 2 carries raw axes
    3, 4, 5. Full deflection is about +/-350.
    """
    return struct.pack("<Bhhh", report_id, a, b, c)


def _hid6(a, b, c, d, e, f):
    """A combined USB HID report: ID byte 1 then six int16 LE raw axes.

    Raw axes 0, 1, 2, 3, 4, 5 in order -- 1 + 6*2 = 13 bytes, as the
    3Dconnexion Universal Receiver sends them.
    """
    return struct.pack("<Bhhhhhh", 1, a, b, c, d, e, f)


@pytest.fixture
def win_sm(tmp_path, monkeypatch):
    import json
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({}))
    monkeypatch.setenv("SERP3D_CONFIG", str(cfg))
    monkeypatch.setenv("SERP3D_AUTOSAVE_DIR", str(tmp_path / "as"))
    # keep the navigator off the real daemon in tests
    monkeypatch.setenv("SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    from PySide6.QtWidgets import QApplication
    from serpentine3d.app import MainWindow
    import serpentine3d.ui.spacemouse as sm_mod
    monkeypatch.setattr(sm_mod, "SPNAV_SOCKET",
                        str(tmp_path / "nonexistent.sock"))
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_evdev",
                        lambda self: None)
    w = MainWindow()
    a, b = socket.socketpair()      # AF_UNIX on POSIX, AF_INET on Windows
    w.spacemouse.attach_socket(b)
    app = QApplication.instance()
    yield w, w.spacemouse, a, app
    a.close()
    w._saved_revision = w.scene.revision
    w.close()


def _pump_until(app, done, ms=3000):
    """Spin the event loop until the navigator has acted on what we sent."""
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if done():
            return True
    return False


def _state(cam):
    return (cam.azimuth, cam.elevation, cam.distance, cam.target.copy())


def _restore(cam, st):
    cam.azimuth, cam.elevation, cam.distance = st[0], st[1], st[2]
    cam.target = st[3].copy()


def _delta(cam, st):
    return (cam.azimuth - st[0], cam.elevation - st[1],
            cam.distance - st[2], tuple(cam.target - st[3]))


def _moved(cam, st):
    return _delta(cam, st) != (0.0, 0.0, 0.0, (0.0, 0.0, 0.0))


# slide right, push forward, pull up, tilt nose-down, roll right, twist:
# a gesture that is a translation and a rotation at the same time, so
# dropping or misplacing the rotation half cannot pass.
RAW = (350, 200, -150, 250, -100, -350)


def test_one_six_axis_report_moves_the_camera_as_the_split_pair_does(win_sm):
    w, sm, feed, app = win_sm
    cam = w.viewport.camera
    start = _state(cam)

    # the split form: translation report, then rotation report
    sm.feed_hid_report(_hid3(1, RAW[0], RAW[1], RAW[2]))
    sm.feed_hid_report(_hid3(2, RAW[3], RAW[4], RAW[5]))
    assert _pump_until(app, lambda: _moved(cam, start)), (
        "the gesture never came through as a pair of three-axis reports")
    want = _delta(cam, start)

    _restore(cam, start)

    # the same six raw values in one 13-byte report
    report = _hid6(*RAW)
    assert len(report) == 13
    sm.feed_hid_report(report)
    assert _pump_until(app, lambda: _moved(cam, start)), (
        "the gesture never came through as a single six-axis report")
    got = _delta(cam, start)

    assert got[0] == pytest.approx(want[0], abs=1e-9), "orbit azimuth differs"
    assert got[1] == pytest.approx(want[1], abs=1e-9), "orbit elevation differs"
    assert got[2] == pytest.approx(want[2], abs=1e-9), "zoom differs"
    assert got[3] == pytest.approx(want[3], abs=1e-9), "pan differs"
