"""On Windows the navigator must find the SpaceMouse and say which route it got.

A Windows user plugs the puck in and expects it to work, with no setup:
the navigator has to go looking for it by itself. There are two Windows
routes and they are mutually exclusive -- with 3Dconnexion's 3DxWare
driver installed the driver claims the device and only its SDK delivers
motion, and without the driver the device shows up on Windows' generic
HID stack and only raw HID delivers. So the SDK route is preferred and
raw HID is the fallback, and `spacemouse` must report which of the two
the user is actually on. On POSIX nothing changes: neither Windows route
is tried there.

Both routes run everywhere, so the host is read from the module-level
``PLATFORM`` seam and each Windows route is opened through a seam a test
can replace, exactly as ``_open_evdev`` already is. No siappdll, no
Windows API, no real device.
"""

import json
import socket
import struct
import time

import pytest


MOTION = 2           # 3Dconnexion SDK event type for a motion event

# Slide right and lift up while twisting and tilting: one gesture that is
# a translation and a rotation at once, so half of it going missing cannot
# pass. In spacenavd's x, y, z, rx, ry, rz.
AXES = (350, 200, -150, 250, -350, -100)


def _sdk_event(axes):
    """One 3Dconnexion SDK event buffer, as siappdll hands it back."""
    words = [0] * 16
    words[0] = MOTION
    words[5:11] = list(axes)
    return struct.pack("16i", *words)


def _hid_report():
    """One USB HID input report: ID byte then three int16 LE raw axes."""
    return struct.pack("<Bhhh", 1, 350, 0, 200)


class FakeSdkSource:
    """Stands in for whatever ``_open_sdk`` hands back when 3DxWare is there.

    A real one starts 3DxWare's event delivery and pushes each event
    buffer into the navigator's ``feed_sdk_event``; this one pushes on
    demand, so a route that connects but is wired to nothing is visible.
    """

    def __init__(self, nav):
        self.nav = nav

    def deliver(self):
        self.nav.feed_sdk_event(_sdk_event(AXES))


class FakeHidSource:
    """Stands in for whatever ``_open_hid`` hands back with no vendor driver.

    A real one reads the generic-HID device and pushes each input report
    into the navigator's ``feed_hid_report``.
    """

    def __init__(self, nav):
        self.nav = nav

    def deliver(self):
        self.nav.feed_hid_report(_hid_report())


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


def _fake_windows_host(monkeypatch, sm_mod, platform, sdk, hid):
    """Pretend to be `platform`, with the given Windows routes available.

    Each route is opened through its own seam on the navigator, called
    with the navigator and returning a live source or None when that
    route is not available on this host -- the shape ``_open_evdev``
    already has.
    """
    opened = []

    def open_sdk(self):
        if not sdk:
            return None
        src = FakeSdkSource(self)
        opened.append(src)
        return src

    def open_hid(self):
        if not hid:
            return None
        src = FakeHidSource(self)
        opened.append(src)
        return src

    monkeypatch.setattr(sm_mod, "PLATFORM", platform, raising=False)
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_sdk", open_sdk,
                        raising=False)
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_hid", open_hid,
                        raising=False)
    return opened


def _state(cam):
    return (cam.azimuth, cam.elevation, cam.distance, cam.target.copy())


def _moved(cam, st):
    return (cam.azimuth, cam.elevation, cam.distance,
            tuple(cam.target)) != (st[0], st[1], st[2], tuple(st[3]))


def _pump_until(app, done, ms=3000):
    """Spin the event loop until the navigator has acted on what we sent."""
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if done():
            return True
    return False


def test_with_3dxware_installed_windows_connects_via_the_sdk(
        win_no_device, monkeypatch):
    w, sm_mod, app = win_no_device
    # the real Windows case with the driver: it claims the device, so the
    # generic HID stack would give nothing even though it is there
    opened = _fake_windows_host(monkeypatch, sm_mod, "win32", sdk=True,
                                hid=True)

    nav = sm_mod.SpaceMouseNavigator(w)

    assert nav.source is not None, (
        "a Windows host with 3DxWare found no SpaceMouse: " + nav.status())
    assert f"connected via {nav.source}" == nav.status()
    route = nav.source.lower()
    assert "3dxware" in route or "sdk" in route, (
        f"source {nav.source!r} does not name the 3Dconnexion SDK route")
    assert "hid" not in route, (
        f"source {nav.source!r} reports raw HID, but 3DxWare was installed")
    assert [type(s) for s in opened] == [FakeSdkSource], (
        "raw HID was opened as well as the SDK; they are mutually exclusive")

    # and the route it connected is live: motion from it reaches the camera
    cam = w.viewport.camera
    start = _state(cam)
    opened[0].deliver()
    assert _pump_until(app, lambda: _moved(cam, start)), (
        "the connected SDK source's motion never reached the camera")


def test_without_3dxware_windows_falls_back_to_raw_hid(
        win_no_device, monkeypatch):
    w, sm_mod, app = win_no_device
    # no vendor driver: the device sits on Windows' generic HID stack
    opened = _fake_windows_host(monkeypatch, sm_mod, "win32", sdk=False,
                                hid=True)

    nav = sm_mod.SpaceMouseNavigator(w)

    assert nav.source is not None, (
        "a Windows host with the device on the generic HID stack found no "
        "SpaceMouse: " + nav.status())
    assert f"connected via {nav.source}" == nav.status()
    route = nav.source.lower()
    assert "hid" in route, (
        f"source {nav.source!r} does not name the raw HID route")
    assert "3dxware" not in route and "sdk" not in route, (
        f"source {nav.source!r} reports the SDK, which was not available")

    cam = w.viewport.camera
    start = _state(cam)
    opened[0].deliver()
    assert _pump_until(app, lambda: _moved(cam, start)), (
        "the connected HID source's motion never reached the camera")


def test_on_posix_neither_windows_route_is_tried(win_no_device, monkeypatch):
    w, sm_mod, app = win_no_device
    # both Windows routes would happily connect if they were consulted
    _fake_windows_host(monkeypatch, sm_mod, "linux", sdk=True, hid=True)

    nav = sm_mod.SpaceMouseNavigator(w)

    assert nav.source is None, (
        f"a POSIX host connected a Windows route: {nav.status()}")
    assert "no SpaceMouse source" in nav.status()
