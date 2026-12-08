"""With 3DxWare installed, motion arrives through the SDK -- and must still fly.

When 3Dconnexion's own driver package is present on Windows it owns the
device and the raw HID path receives nothing at all; motion instead comes
back from their SDK as Windows events. A user who has installed the vendor
driver must see exactly the same view change for a gesture as a Linux user
whose spacenavd daemon reports the same six axes, otherwise the puck is dead
on the most ordinary Windows setup there is.
"""

import socket
import struct
import time

import pytest


def _motion(x=0, y=0, z=0, rx=0, ry=0, rz=0, period=16):
    """A spacenavd motion packet, as tests/test_spacemouse.py sends them."""
    return struct.pack("iiiiiiii", 0, x, y, z, rx, ry, rz, period)


def _sdk_event(event_type, axes=(0, 0, 0, 0, 0, 0), junk=0):
    """One 3Dconnexion SDK event buffer, as siappdll hands it back.

    Signed 32-bit native ints: index 0 is the event type (2 means motion),
    indices 5..10 are the six axes TX, TY, TZ, RX, RY, RZ. Every other
    index carries an unrelated field and must be ignored, so `junk` fills
    them with a nonzero value that nothing may react to.
    """
    words = [junk] * 16
    words[0] = event_type
    words[5:11] = list(axes)
    return struct.pack("16i", *words)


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


def _pump(app, ms=80):
    """Spin the event loop for a fixed spell, for when nothing should happen."""
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()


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


MOTION = 2           # SDK event type for a motion event

# Slide right and lift up while twisting clockwise and tilting: a gesture
# that is a translation and a rotation at once, so dropping or misplacing
# half of it cannot pass. These are TX, TY, TZ, RX, RY, RZ, which map
# one-to-one onto spacenavd's x, y, z, rx, ry, rz.
AXES = (350, 200, -150, 250, -350, -100)


def test_an_sdk_motion_event_moves_the_camera_as_spacenavd_does(win_sm):
    w, sm, feed, app = win_sm
    cam = w.viewport.camera
    start = _state(cam)

    feed.sendall(_motion(*AXES))
    assert _pump_until(app, lambda: _moved(cam, start)), (
        "the gesture never came through spacenavd")
    want = _delta(cam, start)

    _restore(cam, start)

    # the hook a 3Dconnexion SDK source would push each event buffer into
    sm.feed_sdk_event(_sdk_event(MOTION, AXES))
    assert _pump_until(app, lambda: _moved(cam, start)), (
        "the gesture never came through the 3Dconnexion SDK")
    got = _delta(cam, start)

    assert got[0] == pytest.approx(want[0], abs=1e-9), "orbit azimuth differs"
    assert got[1] == pytest.approx(want[1], abs=1e-9), "orbit elevation differs"
    assert got[2] == pytest.approx(want[2], abs=1e-9), "zoom differs"
    assert got[3] == pytest.approx(want[3], abs=1e-9), "pan differs"


def test_sdk_events_that_are_not_motion_and_junk_fields_are_ignored(win_sm):
    w, sm, feed, app = win_sm
    cam = w.viewport.camera
    start = _state(cam)

    # a non-motion event carries no motion, whatever sits in the axis words
    for other_type in (1, 3, 4):
        sm.feed_sdk_event(_sdk_event(other_type, AXES))
    _pump(app)                      # nothing to wait for: it must sit still
    assert not _moved(cam, start), (
        "a non-motion SDK event moved the camera")

    # the clean motion event, for a reference delta
    sm.feed_sdk_event(_sdk_event(MOTION, AXES))
    assert _pump_until(app, lambda: _moved(cam, start)), (
        "the gesture never came through the 3Dconnexion SDK")
    want = _delta(cam, start)

    _restore(cam, start)

    # the same axes, with every unrelated int word set to nonsense
    sm.feed_sdk_event(_sdk_event(MOTION, AXES, junk=9999))
    assert _pump_until(app, lambda: _moved(cam, start)), (
        "the gesture never came through with the other fields filled in")
    got = _delta(cam, start)

    assert got[0] == pytest.approx(want[0], abs=1e-9), "orbit azimuth differs"
    assert got[1] == pytest.approx(want[1], abs=1e-9), "orbit elevation differs"
    assert got[2] == pytest.approx(want[2], abs=1e-9), "zoom differs"
    assert got[3] == pytest.approx(want[3], abs=1e-9), "pan differs"
