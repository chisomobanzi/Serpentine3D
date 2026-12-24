"""The calibration dialog: five movements of the cap, then try it, then save.

Motion arrives the way it does from the puck, as spacenavd packets on a
socket, and a step moves on once its movement has been held long enough
and the cap has come back to rest. The last screen moves a box live with
the cap, through whichever choice is ticked, and saves that choice.
"""

import json
import socket
import struct
import time

import pytest

from serpentine3d.ui.spacemouse import CALIBRATION_STEPS, DEFAULT_AXIS_MAP, mapping_for

# spacenavd's frame: right +x, up +y, away +z, tilt away -rx, twist +ry
SPNAV = {"right": (0, 1), "up": (1, 1), "away": (2, 1),
         "tilt_away": (3, -1), "twist_cw": (4, 1)}


def _motion(v):
    return struct.pack("iiiiiiii", 0, *v, 16)


def _pump(app, ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def _pump_until(app, done, ms=4000):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if done():
            return True
        time.sleep(0.005)
    return False


@pytest.fixture
def win_sm(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"spacemouse": {"invert_orbit": True}}))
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
    app = QApplication.instance()
    made = []
    yield w, w.spacemouse, a, app, made
    for d in made:
        d.close()
        d.deleteLater()
    a.close()
    w._saved_revision = w.scene.revision
    w.close()


def _open(w, made):
    from serpentine3d.ui.spacemouse_calibrate import SpaceMouseCalibrationDialog
    d = SpaceMouseCalibrationDialog(w, rest_ms=150)
    made.append(d)
    d.show()
    return d


def _gesture(feed, app, axis, value, packets=30):
    v = [0] * 6
    v[axis] = value
    for _ in range(packets):
        feed.sendall(_motion(v))
        _pump(app, 4)


def _all_five(d, feed, app, frame=SPNAV):
    for i, (gesture, _headline, _hint) in enumerate(CALIBRATION_STEPS):
        assert d.step == i
        axis, sign = frame[gesture]
        _gesture(feed, app, axis, 300 * sign)
        assert _pump_until(app, lambda i=i: d.step == i + 1), f"{gesture} never finished"


def test_five_movements_then_save_keeps_todays_mapping_in_camera_mode(win_sm):
    w, sm, feed, app, made = win_sm
    d = _open(w, made)
    assert sm.capture is not None, "the dialog must listen while it is open"
    _all_five(d, feed, app)
    assert d.camera_mode.isChecked(), "camera is what the defaults have always been"
    assert d.save_button.isEnabled()
    d.save_button.click()
    saved = {k: list(v) for k, v in w.cfg.get("spacemouse", "axis_map").items()}
    assert saved == {k: list(v) for k, v in DEFAULT_AXIS_MAP.items()}
    # the choice decides every direction, so a leftover invert would flip it
    assert w.cfg.get("spacemouse", "invert_orbit") is False
    assert sm.capture is None, "the view gets the puck back after saving"


def test_the_choice_and_a_flip_are_what_gets_saved(win_sm):
    w, _sm, feed, app, made = win_sm
    odd = {"right": (1, 1), "up": (0, -1), "away": (2, 1),
           "tilt_away": (3, 1), "twist_cw": (4, -1)}
    d = _open(w, made)
    _all_five(d, feed, app, odd)
    d.model_mode.setChecked(True)
    d.flip_boxes["orbit"].setChecked(True)
    d.save_button.click()
    saved = {k: tuple(v) for k, v in w.cfg.get("spacemouse", "axis_map").items()}
    assert saved == mapping_for(odd, "model", {"orbit"})


def test_on_the_last_screen_the_box_follows_the_cap(win_sm):
    w, _sm, feed, app, made = win_sm
    d = _open(w, made)
    _all_five(d, feed, app)
    assert d.live.isVisible()
    _gesture(feed, app, 0, 300, packets=15)       # push right
    assert _pump_until(app, lambda: d.live.pose.get("tx", 0.0) < -0.05), (
        "in camera mode pushing right moves you right, so the box goes left")
    d.model_mode.setChecked(True)
    assert d.live.pose == {}, "changing the choice starts the box again"
    _gesture(feed, app, 0, 300, packets=15)
    assert _pump_until(app, lambda: d.live.pose.get("tx", 0.0) > 0.05), (
        "holding the model, pushing right moves the box right")


def test_cancel_saves_nothing_and_lets_go(win_sm):
    w, sm, feed, app, made = win_sm
    d = _open(w, made)
    _gesture(feed, app, 4, 300)
    d.reject()
    assert sm.capture is None
    assert w.cfg.get("spacemouse", "axis_map", default=None) is None
    assert w.cfg.get("spacemouse", "invert_orbit") is True


def test_a_movement_split_between_two_axes_is_asked_for_again(win_sm):
    w, _sm, feed, app, made = win_sm
    d = _open(w, made)
    for _ in range(30):                      # half right, half away
        feed.sendall(_motion([250, 0, 260, 0, 0, 0]))
        _pump(app, 4)
    _pump(app, 400)
    assert d.step == 0
    assert "again" in d.message.text().lower()


def test_turning_the_cap_on_a_push_step_says_so(win_sm):
    w, _sm, feed, app, made = win_sm
    d = _open(w, made)
    _gesture(feed, app, 4, 300)              # a twist, on "push right"
    _pump(app, 400)
    assert d.step == 0
    assert "slide" in d.message.text().lower()


def test_sliding_the_cap_on_a_turn_step_says_so(win_sm):
    w, _sm, feed, app, made = win_sm
    d = _open(w, made)
    _all_five_until = [g for g, _h, _t in CALIBRATION_STEPS].index("tilt_away")
    for i, (gesture, _h, _t) in enumerate(CALIBRATION_STEPS[:_all_five_until]):
        axis, sign = SPNAV[gesture]
        _gesture(feed, app, axis, 300 * sign)
        assert _pump_until(app, lambda i=i: d.step == i + 1)
    _gesture(feed, app, 0, 300)              # a push, on "tilt away"
    _pump(app, 400)
    assert d.step == _all_five_until
    assert "tilt" in d.message.text().lower()


def test_back_redoes_the_previous_step(win_sm):
    w, _sm, feed, app, made = win_sm
    d = _open(w, made)
    axis, sign = SPNAV["right"]
    _gesture(feed, app, axis, 300 * sign)
    assert _pump_until(app, lambda: d.step == 1)
    d.back_button.click()
    assert d.step == 0
    assert not d.save_button.isEnabled()
