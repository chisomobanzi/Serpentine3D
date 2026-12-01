"""The lens and sensor you set are the ones the next session opens with.

GitHub #132 asks for the focal length to be adjustable independently of
the eye separation, and for both to be kept between sessions. `Camera
Lens` and `Camera Sensor` already set them for a pane; now the last ones
set are what every pane opens with. A pane still opens showing as much of
the model as it always did: the lens changes the perspective, not how far
in the app starts zoomed.
"""

from __future__ import annotations

import math

import pytest

from serpentine3d.utils.config import Config


@pytest.fixture
def session(monkeypatch, tmp_path):
    """Opens the app the way a new session does, on one settings file."""
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "s.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    from serpentine3d.app import MainWindow
    opened = []

    def open_one():
        w = MainWindow()
        opened.append(w)
        return w

    yield open_one
    for w in opened:
        w.mark_saved()
        w.close()


def _settings(tmp_path):
    return Config(str(tmp_path / "s.json"))


def _panes(win):
    return [win.viewport, *win.aux_viewports]


def _half_height(cam):
    """How much of the model a pane shows, at the target."""
    return cam.distance * math.tan(math.radians(cam.fov) / 2)


def test_a_lens_you_set_is_kept_between_sessions(session):
    session().processor.run("camera lens 50")
    assert session().viewport.camera.focal_length == pytest.approx(50.0)


def test_a_sensor_you_pick_is_kept_with_its_lens(session):
    first = session()
    first.processor.run("camera lens 35")
    first.processor.run("camera sensor FullFrame")
    cam = session().viewport.camera
    assert cam.sensor_name == "FullFrame"
    assert cam.focal_length == pytest.approx(35.0)


def test_every_pane_opens_with_it(session):
    session().processor.run("camera lens 85")
    win = session()
    win.set_view_layout("quad")
    win.new_viewport_dock()
    panes = [*_panes(win), *win.dock_viewports]
    assert len(panes) >= 5
    for vp in panes:
        assert vp.camera.focal_length == pytest.approx(85.0)


def test_a_pane_opens_showing_as_much_as_it_always_did(session):
    first = session()
    first.set_view_layout("quad")
    before = [_half_height(vp.camera) for vp in _panes(first)]
    first.processor.run("camera lens 120")
    win = session()
    win.set_view_layout("quad")
    after = [_half_height(vp.camera) for vp in _panes(win)]
    assert after == pytest.approx(before)
    assert win.viewport.camera.focal_length == pytest.approx(120.0)


def test_nothing_to_frame_shows_as_much_at_any_lens():
    # Zoom Extents on an empty scene is how the side panes open.
    from serpentine3d.ui.camera import Camera
    home = Camera()
    home.zoom_extents(None)
    assert home.distance == pytest.approx(60.0)
    for mm in (10, 50, 120):
        cam = Camera()
        cam.set_focal_length(mm)
        cam.zoom_extents(None)
        assert _half_height(cam) == pytest.approx(_half_height(home))


def test_without_a_saved_lens_a_pane_opens_as_before(session, tmp_path):
    from serpentine3d.ui.camera import Camera
    cam = session().viewport.camera
    assert cam.fov == pytest.approx(Camera().fov)
    assert cam.sensor_name == Camera().sensor_name
    assert _settings(tmp_path).get("display", "camera_lens") is None


@pytest.mark.parametrize("lens", [
    "fifty", None, "nan", float("inf"), -5, 0, 0.5, [50], {"mm": 50}])
def test_a_hand_edited_lens_that_cannot_be_used_leaves_the_default(
        session, tmp_path, lens):
    from serpentine3d.ui.camera import Camera
    _settings(tmp_path).set("display", "camera_lens", lens)
    cam = session().viewport.camera
    assert cam.fov == pytest.approx(Camera().fov)
    assert math.isfinite(cam.distance) and cam.distance > 0


def test_a_hand_edited_lens_written_as_text_is_read(session, tmp_path):
    _settings(tmp_path).set("display", "camera_lens", "50")
    assert session().viewport.camera.focal_length == pytest.approx(50.0)


@pytest.mark.parametrize("sensor", ["Bogus", None, 5, ["Super35"]])
def test_a_hand_edited_sensor_that_is_not_one_leaves_the_default(
        session, tmp_path, sensor):
    from serpentine3d.ui.camera import Camera
    cfg = _settings(tmp_path)
    cfg.set("display", "camera_sensor", sensor)
    cfg.set("display", "camera_lens", 50)
    cam = session().viewport.camera
    assert cam.sensor_name == Camera().sensor_name
    assert cam.focal_length == pytest.approx(50.0)
