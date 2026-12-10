"""The SpaceMouse mapping is data: the defaults behave exactly as before,
and a calibrated `spacemouse.axis_map` decides which movement does what."""

import json
import random

import numpy as np
import pytest


@pytest.fixture
def win(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({}))
    monkeypatch.setenv("SERP3D_CONFIG", str(cfg))
    monkeypatch.setenv("SERP3D_AUTOSAVE_DIR", str(tmp_path / "as"))
    monkeypatch.setenv("SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    import serpentine3d.ui.spacemouse as sm_mod
    monkeypatch.setattr(sm_mod, "SPNAV_SOCKET", str(tmp_path / "nonexistent.sock"))
    monkeypatch.setattr(sm_mod.SpaceMouseNavigator, "_open_evdev", lambda self: None)
    from serpentine3d.app import MainWindow
    w = MainWindow()
    w.viewport.resize(640, 480)
    yield w
    w._saved_revision = w.scene.revision
    w.close()


def _old_model(cam, m, sens, h, s_pan=1.0, s_zoom=1.0, s_orb=1.0):
    """The mapping as it was hard-coded before calibration existed."""
    x, y, z, rx, ry, _rz = (v / 350.0 for v in m)
    if abs(x) > 1e-3 or abs(y) > 1e-3:
        cam.pan(s_pan * -x * 9.0 * sens, s_pan * y * 9.0 * sens, h)
    if abs(z) > 1e-3:
        cam.zoom(s_zoom * z * 0.22 * sens)
    if abs(rx) > 1e-3 or abs(ry) > 1e-3:
        cam.orbit(s_orb * ry * 7.0 * sens, s_orb * -rx * 7.0 * sens)


def _cam_state(cam):
    return (cam.azimuth, cam.elevation, cam.distance, *(float(v) for v in cam.target))


def _motions(n=25, seed=7):
    rnd = random.Random(seed)
    return [[rnd.choice([0, rnd.randint(-350, 350)]) for _ in range(6)] for _ in range(n)]


def test_the_default_mapping_moves_the_camera_exactly_as_before(win):
    from serpentine3d.ui.camera import Camera
    sm, cam = win.spacemouse, win.viewport.camera
    win.cfg.set("spacemouse", "sensitivity", 0.67)
    ref = Camera()
    ref.restore(cam.state())
    for m in _motions():
        sm._apply(m, [])
        _old_model(ref, m, 0.67, win.viewport.height())
        assert _cam_state(cam) == pytest.approx(_cam_state(ref))


def test_the_invert_switches_still_flip_the_default_mapping(win):
    from serpentine3d.ui.camera import Camera
    sm, cam = win.spacemouse, win.viewport.camera
    for key in ("invert_pan", "invert_zoom", "invert_orbit"):
        win.cfg.set("spacemouse", key, True)
    ref = Camera()
    ref.restore(cam.state())
    for m in _motions(seed=11):
        sm._apply(m, [])
        _old_model(ref, m, 1.0, win.viewport.height(), -1.0, -1.0, -1.0)
        assert _cam_state(cam) == pytest.approx(_cam_state(ref))


def test_on_a_sheet_the_default_mapping_pans_and_zooms_as_before(win):
    from serpentine3d.core.layout import Layout
    lay = Layout(name="Sheet 1")
    win.scene.layouts.append(lay)
    win.viewport.set_space(lay.id)
    lv, sm = win.viewport.layout_view, win.spacemouse
    try:
        for m in _motions(seed=3):
            pan0, ppm0 = lv.pan.copy(), lv.px_per_mm
            sm._apply(m, [])
            x, y, z = (v / 350.0 for v in m[:3])
            k = 9.0 / max(ppm0, 1e-6)
            assert lv.pan[0] == pytest.approx(pan0[0] + x * k, abs=1e-6) or abs(z) > 1e-3
            assert lv.pan[1] == pytest.approx(pan0[1] - y * k, abs=1e-6) or abs(z) > 1e-3
            if abs(z) > 1e-3:
                assert (lv.px_per_mm > ppm0) == (z > 0)
            else:
                assert lv.px_per_mm == ppm0
    finally:
        win.viewport.set_space("model")


def test_a_calibrated_mapping_decides_which_movement_does_what(win):
    sm, cam = win.spacemouse, win.viewport.camera
    # this puck: zoom on the slide axis, pan on push/pull, both turned round
    win.cfg.set("spacemouse", "axis_map", {
        "pan_x": [2, 1], "pan_y": [1, 1], "zoom": [0, -1],
        "orbit_x": [4, 1], "orbit_y": [3, -1]})
    d0, t0 = cam.distance, cam.target.copy()
    sm._apply([-300, 0, 0, 0, 0, 0], [])          # slide left: zoom in
    assert cam.distance < d0
    assert np.allclose(cam.target, t0)
    sm._apply([0, 0, 300, 0, 0, 0], [])           # push: model slides right
    right, _up = cam.right_up()
    assert np.dot(cam.target - t0, right) < 0     # the eye went left


def test_a_damaged_mapping_falls_back_to_the_defaults(win):
    from serpentine3d.ui.camera import Camera
    sm, cam = win.spacemouse, win.viewport.camera
    win.cfg.set("spacemouse", "axis_map", {"pan_x": [9, 1], "zoom": "nonsense"})
    ref = Camera()
    ref.restore(cam.state())
    for m in _motions(n=5, seed=5):
        sm._apply(m, [])
        _old_model(ref, m, 1.0, win.viewport.height())
        assert _cam_state(cam) == pytest.approx(_cam_state(ref))
