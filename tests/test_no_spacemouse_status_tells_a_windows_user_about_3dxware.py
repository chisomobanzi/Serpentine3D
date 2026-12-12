"""The `spacemouse` status, with no device, must advise the host it runs on.

A Windows user who runs `spacemouse` and sees no device is sent after
spacenavd and /dev/input today — a daemon that cannot be installed on
Windows and a path that does not exist there, which is exactly the dead
end reported in issue #178. On Windows the message must name the real
route (3DxWare) instead; on POSIX it must still name spacenavd.

Both cases run everywhere, so the platform the navigator advises for is
read from the module-level ``PLATFORM`` seam (``sys.platform``), which a
test can set.
"""

import json
import socket

import pytest


@pytest.fixture
def win_no_device(tmp_path, monkeypatch):
    """A real MainWindow whose navigator found no SpaceMouse at all."""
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
    # and keep the Windows routes off this machine's real hardware: on
    # a Windows host with a puck attached they genuinely connect, which
    # is right in the app and wrong in a test that means "no device"
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_sdk",
                        lambda self: None)
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_hid",
                        lambda self: None)
    w = MainWindow()
    # keep the window's own navigator off any real daemon for teardown
    a, b = socket.socketpair()
    w.spacemouse.attach_socket(b)
    QApplication.instance()
    yield w, sm_mod
    a.close()
    w._saved_revision = w.scene.revision
    w.close()


def test_on_windows_no_device_points_at_3dxware_not_spacenavd(
        win_no_device, monkeypatch):
    w, sm_mod = win_no_device
    monkeypatch.setattr(sm_mod, "PLATFORM", "win32", raising=False)
    nav = sm_mod.SpaceMouseNavigator(w)
    assert nav.source is None
    msg = nav.status()
    low = msg.lower()
    assert "spacenavd" not in low, msg
    assert "spnav" not in low, msg
    assert "/dev/input" not in low, msg
    assert "3dxware" in low, msg


def test_on_posix_no_device_still_points_at_spacenavd(
        win_no_device, monkeypatch):
    w, sm_mod = win_no_device
    monkeypatch.setattr(sm_mod, "PLATFORM", "linux", raising=False)
    nav = sm_mod.SpaceMouseNavigator(w)
    assert nav.source is None
    msg = nav.status()
    assert "no SpaceMouse source" in msg
    assert "spacenavd" in msg.lower(), msg
