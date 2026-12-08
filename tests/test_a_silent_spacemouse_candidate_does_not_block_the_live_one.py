"""A dead SpaceMouse look-alike must not swallow the gesture the real one sends.

A Windows machine routinely presents more than one device that looks
exactly like a SpaceMouse: on the development machine a 3Dconnexion
Universal Receiver and the puck on its own cable are both attached, and
both advertise the same HID usage and the same report length. Only one of
them is carrying the gestures. The other opens perfectly and then never
sends a report.

So the raw HID route may not commit to the first look-alike it happens to
enumerate. A user who twists the puck must see the view move, whichever
of the candidates the gesture arrives on and whatever order the machine
lists them in -- and must see it move once, not twice, just because
several candidates are open.

Enumerating and opening real devices is Win32/ctypes work that no test can
do, so it sits behind a seam on the navigator, the shape ``_open_evdev``
and ``_open_sdk`` already have:

* ``SpaceMouseNavigator._hid_candidates()`` -> a list of every device on
  this host that looks like a SpaceMouse, in enumeration order, as
  unopened candidates (empty when there is none). The real one asks
  ``spacemouse_win``; this test substitutes fakes.
* each candidate has ``start(nav)``, which begins delivering that device's
  input reports into ``nav.feed_hid_report``, and ``close()``, which stops
  it and hands the device back.

The raw HID route is then whatever the navigator makes of that list. No
real device, no Windows API, no handle, no DLL: this runs on Linux and on
Windows alike.
"""

import json
import socket
import struct
import time

import pytest


# Slide right and pull up: one report ID 1, raw axes 0, 1, 2, as
# tests/test_a_spacemouse_gesture_arrives_as_windows_hid_reports.py sends
# them. Full deflection is about +/-350.
REPORT = struct.pack("<Bhhh", 1, 350, 0, 200)


class FakeHidCandidate:
    """One device on this host that looks like a SpaceMouse.

    A real candidate, once started, reads its device and pushes every
    input report into the navigator's ``feed_hid_report``. This one
    delivers on demand, and only while it is started: a candidate the
    route never started, or closed again, is as silent as the dead
    receiver is in the hand.
    """

    def __init__(self, label, reports=()):
        self.label = label
        self.reports = list(reports)
        self.nav = None

    def start(self, nav):
        self.nav = nav

    def close(self):
        self.nav = None

    def deliver(self):
        """What the device sends when the user makes the gesture."""
        for report in self.reports:
            if self.nav is not None:
                self.nav.feed_hid_report(report)


def silent(label):
    """A candidate that opens and then never sends anything."""
    return FakeHidCandidate(label)


def live(label):
    """The candidate actually carrying the gesture."""
    return FakeHidCandidate(label, [REPORT])


@pytest.fixture
def win_no_device(tmp_path, monkeypatch):
    """A real MainWindow; a fresh navigator here finds nothing by itself."""
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({}), encoding="utf-8")
    monkeypatch.setenv("SERP3D_CONFIG", str(cfg))
    monkeypatch.setenv("SERP3D_AUTOSAVE_DIR", str(tmp_path / "as"))
    monkeypatch.setenv("SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    from PySide6.QtWidgets import QApplication
    from serpentine3d.app import MainWindow
    import serpentine3d.ui.spacemouse as sm_mod
    monkeypatch.setattr(sm_mod, "SPNAV_SOCKET",
                        str(tmp_path / "nonexistent.sock"))
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_evdev",
                        lambda self: None)
    w = MainWindow()
    # keep the window's own navigator off any real daemon for teardown
    a, b = socket.socketpair()
    w.spacemouse.attach_socket(b)
    app = QApplication.instance()
    yield w, sm_mod, app
    a.close()
    w._saved_revision = w.scene.revision
    w.close()


def _windows_with_hid_candidates(monkeypatch, sm_mod, candidates):
    """Pretend to be Windows with no 3DxWare and these HID look-alikes."""
    monkeypatch.setattr(sm_mod, "PLATFORM", "win32", raising=False)
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_sdk",
                        lambda self: None, raising=False)
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_hid_candidates",
                        lambda self: list(candidates), raising=False)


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


def _pump_until(app, done, ms=3000):
    """Spin the event loop until the navigator has acted on what we sent."""
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if done():
            return True
    return False


@pytest.mark.parametrize("order", ["silent first", "live first"])
def test_the_gesture_arrives_whichever_candidate_carries_it(
        win_no_device, monkeypatch, order):
    w, sm_mod, app = win_no_device
    carrier = live("the puck")
    dead = silent("the receiver")
    candidates = ([dead, carrier] if order == "silent first"
                  else [carrier, dead])
    _windows_with_hid_candidates(monkeypatch, sm_mod, candidates)

    nav = sm_mod.SpaceMouseNavigator(w)

    cam = w.viewport.camera
    start = _state(cam)
    carrier.deliver()
    assert _pump_until(app, lambda: _moved(cam, start)), (
        f"the gesture on {carrier.label} never reached the camera: "
        f"{len(candidates)} look-alikes, {order}, and the route the "
        f"navigator took is {nav.source!r} ({nav.status()})")
    got = _delta(cam, start)

    assert "hid" in (nav.source or "").lower(), (
        f"source {nav.source!r} does not name the raw HID route")

    # and exactly once: several candidates open must not double a report
    _restore(cam, start)
    nav.feed_hid_report(REPORT)
    assert _pump_until(app, lambda: _moved(cam, start)), (
        "one report applied once moved nothing")
    once = _delta(cam, start)
    for what, g, o in zip(("azimuth", "elevation", "zoom"), got, once):
        assert g == pytest.approx(o, abs=1e-9), (
            f"{what} moved by {g} where one report moves it by {o}: the "
            f"report was applied more than once")
    assert got[3] == pytest.approx(once[3], abs=1e-9), (
        f"pan moved by {got[3]} where one report moves it by {once[3]}: "
        f"the report was applied more than once")
