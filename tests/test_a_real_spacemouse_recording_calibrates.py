"""Calibrating from a real puck: the movements a hand makes, not clean ones.

The fixture is a SpaceMouse Wireless on its cable through spacenavd, each
movement held for four seconds. A real tilt pushes the cap down too (here
the push is half as big as the tilt), so a step only counts the kind of
movement it asks for: a push is judged on the sliding axes, a tilt or a
twist on the turning ones.
"""

import json
from pathlib import Path

from serpentine3d.ui.spacemouse import (
    DEFAULT_AXIS_MAP,
    mapping_for,
    solve_frame,
    solve_gesture,
)

RECORDED = json.loads(
    (Path(__file__).parent / "data" / "spacemouse_wireless_cabled_gestures.json").read_text())


def test_the_real_recording_calibrates_without_a_complaint():
    frame, problems = solve_frame(RECORDED["gestures"])
    assert problems == []
    assert frame == {"right": (0, 1), "up": (1, 1), "away": (2, 1),
                     "tilt_away": (3, -1), "twist_cw": (4, -1)}


def test_on_this_puck_only_the_twist_runs_against_the_defaults():
    frame, _ = solve_frame(RECORDED["gestures"])
    calibrated = mapping_for(frame, "camera")
    differs = {a for a in DEFAULT_AXIS_MAP if calibrated[a] != DEFAULT_AXIS_MAP[a]}
    assert differs == {"orbit_x"}


def test_no_invert_switch_could_have_put_this_puck_right():
    # Invert orbit turns round the twist and the tilt together, and the tilt
    # was already right: with it off the twist is backwards, with it on the
    # tilt is. Only a calibration can turn round one without the other.
    frame, _ = solve_frame(RECORDED["gestures"])
    want = mapping_for(frame, "camera")
    groups = {"pan": ("pan_x", "pan_y"), "zoom": ("zoom",), "orbit": ("orbit_x", "orbit_y")}
    for bits in range(8):
        flipped = dict(DEFAULT_AXIS_MAP)
        for i, actions in enumerate(groups.values()):
            if bits & (1 << i):
                for a in actions:
                    axis, sign = flipped[a]
                    flipped[a] = (axis, -sign)
        assert flipped != want


def test_a_tilt_that_also_pushes_is_still_a_tilt():
    # the push on z is half the tilt on rx, as in the real recording
    samples = [[0, 0, 160, -320, 0, 40]] * 40
    assert solve_gesture(samples, axes=(3, 4, 5)) == (3, -1)


def test_a_push_that_also_rolls_is_still_a_push():
    samples = [[300, 0, 80, 0, 0, 90]] * 40
    assert solve_gesture(samples, axes=(0, 1, 2)) == (0, 1)


def test_the_real_recording_walks_through_the_dialog(tmp_path, monkeypatch):
    """The recorded packets, sent through the calibration window as the
    puck would send them, finish every step and save the twist turned
    round and nothing else."""
    import socket
    import struct
    import time

    from PySide6.QtWidgets import QApplication

    from serpentine3d.ui.spacemouse import CALIBRATION_STEPS

    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({}))
    monkeypatch.setenv("SERP3D_CONFIG", str(cfg))
    monkeypatch.setenv("SERP3D_AUTOSAVE_DIR", str(tmp_path / "as"))
    import serpentine3d.ui.spacemouse as sm_mod
    monkeypatch.setattr(sm_mod, "SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_evdev", lambda self: None)
    from serpentine3d.app import MainWindow
    from serpentine3d.ui.spacemouse_calibrate import SpaceMouseCalibrationDialog
    w = MainWindow()
    feed, theirs = socket.socketpair()
    w.spacemouse.attach_socket(theirs)
    app = QApplication.instance()
    d = SpaceMouseCalibrationDialog(w, rest_ms=150)
    d.show()

    def pump(ms):
        end = time.time() + ms / 1000
        while time.time() < end:
            app.processEvents()
            time.sleep(0.003)
    try:
        for i, (gesture, _headline, _hint) in enumerate(CALIBRATION_STEPS):
            for packet in RECORDED["gestures"][gesture]:
                feed.sendall(struct.pack("iiiiiiii", 0, *packet, 16))
                pump(2)
            end = time.time() + 3
            while d.step == i and time.time() < end:
                pump(20)
            assert d.step == i + 1, f"{gesture}: {d.message.text()}"
        d.save_button.click()
        saved = {k: tuple(v) for k, v in w.cfg.get("spacemouse", "axis_map").items()}
        expect = dict(DEFAULT_AXIS_MAP)
        expect["orbit_x"] = (4, -1)
        assert saved == expect
    finally:
        d.close()
        d.deleteLater()
        feed.close()
        w._saved_revision = w.scene.revision
        w.close()
