"""A SpaceMouse gesture delivered the Windows way moves the camera.

Windows has no spacenavd and no /dev/input: it hands the app raw USB HID
input reports. The same physical gesture must therefore reach the camera
through either route and move it identically, so that a user who twists,
pushes or slides the puck sees the same view change on Windows as on Linux.
"""

import socket
import struct
import time

import pytest


def _motion(x=0, y=0, z=0, rx=0, ry=0, rz=0, period=16):
    """A spacenavd motion packet, as tests/test_spacemouse.py sends them."""
    return struct.pack("iiiiiiii", 0, x, y, z, rx, ry, rz, period)


def _hid(report_id, a, b, c):
    """One USB HID input report: ID byte then three int16 LE raw axes.

    Report ID 1 carries raw axes 0, 1, 2 (slide right, push forward,
    pull up); report ID 2 carries raw axes 3, 4, 5 (tilt nose-down,
    roll right, twist clockwise). Full deflection is about +/-350.
    """
    return struct.pack("<Bhhh", report_id, a, b, c)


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


@pytest.mark.parametrize("gesture,packet,reports", [
    # twist clockwise seen from above: raw 5 = +350, spacenavd ry = -raw 5
    ("twist", dict(ry=-350), [_hid(2, 0, 0, 350)]),
    # push the puck forward: raw 1 = +350, spacenavd z = -raw 1
    ("push", dict(z=-350), [_hid(1, 0, 350, 0)]),
    # slide right and pull up: raw 0 = +350, raw 2 = +200,
    # spacenavd x = raw 0, y = -raw 2
    ("slide", dict(x=350, y=-200), [_hid(1, 350, 0, 200)]),
])
def test_a_hid_gesture_moves_the_camera_as_spacenavd_does(
        win_sm, gesture, packet, reports):
    w, sm, feed, app = win_sm
    cam = w.viewport.camera
    start = _state(cam)

    feed.sendall(_motion(**packet))
    assert _pump_until(app, lambda: _moved(cam, start)), (
        f"the {gesture} never came through spacenavd")
    want = _delta(cam, start)

    _restore(cam, start)
    for report in reports:
        # the hook a Windows HID source would push each input report into
        sm.feed_hid_report(report)
    assert _pump_until(app, lambda: _moved(cam, start)), (
        f"the {gesture} never came through HID")
    got = _delta(cam, start)

    assert got[0] == pytest.approx(want[0], abs=1e-9), "orbit azimuth differs"
    assert got[1] == pytest.approx(want[1], abs=1e-9), "orbit elevation differs"
    assert got[2] == pytest.approx(want[2], abs=1e-9), "zoom differs"
    assert got[3] == pytest.approx(want[3], abs=1e-9), "pan differs"
