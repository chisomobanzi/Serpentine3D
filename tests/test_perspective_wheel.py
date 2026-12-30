"""Perspective wheel travel and point visibility (GitHub #277)."""
import math

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent

from serpentine3d.core import geometry as g
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui.viewport import Viewport


def _view():
    scene = Scene()
    vp = Viewport(scene, SelectionManager(scene))
    vp.resize(900, 600)
    cam = vp.camera
    cam.azimuth = -math.pi / 2
    cam.elevation = 0
    cam.target = np.array([0., 0., 1.7])
    cam.distance = 20
    return vp


def _wheel(vp, count, x=450, y=300, delta=120):
    pos = QPointF(x, y)
    event = QWheelEvent(pos, pos, QPoint(), QPoint(0, delta),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.ScrollUpdate, False)
    for _ in range(count):
        vp.wheelEvent(event)


def _street():
    vp = _view()
    vp.scene.add(g.make_box((-80, -60, -0.4), 160, 160, 0.4))
    for x in (-20, 6):
        vp.scene.add(g.make_box((x, -30, 0), 14, 110, 28))
    vp._refresh_camera_bounds()
    return vp


def test_the_second_forty_notches_keep_moving_along_the_open_street():
    vp = _street()
    cam = vp.camera
    _wheel(vp, 40)
    halfway = cam.position
    _wheel(vp, 40)
    assert cam.position[1] > halfway[1] + 5
    assert cam.position[1] > 0  # past the old orbit target
    assert cam.position[[0, 2]] == pytest.approx([0, 1.7])
    assert cam.clip_planes()[0] > 0.01


def test_reopening_a_stalled_view_retains_depth_precision_near_rooftops():
    vp = _street()
    cam = vp.camera
    cam.distance = 0.000056
    cam.elevation = math.radians(-76)
    near, far = cam.clip_planes()
    assert 0.01 < near < 1.7
    assert far > 100


@pytest.mark.parametrize("kind", ["face", "point", "curve"])
def test_wheel_uses_the_depth_under_the_cursor_even_off_axis(kind):
    vp = _view()
    cam = vp.camera
    goal = (10., 40., 1.7)
    shape = {
        "face": lambda: g.make_box((8, 40, 0), 4, 2, 4),
        "point": lambda: g.make_point(goal),
        "curve": lambda: g.make_line((0, 20, 1.7), (20, 60, 1.7)),
    }[kind]()
    vp.scene.add(shape).locked = True  # visible, even when unselectable
    x, y, depth = cam.project([goal], 900, 600)[0]
    _wheel(vp, 40, x, y)
    assert cam.project([goal], 900, 600)[0] == pytest.approx(
        [x, y, depth * 0.88 ** 40], abs=1e-4)


def test_the_nearer_face_stops_a_zoom_even_with_the_pivot_beyond_it():
    vp = _view()
    vp.scene.add(g.make_box((-3, 30, 0), 6, 1, 3))
    vp.scene.add(g.make_box((-3, -10, 0), 6, 1, 3))
    _wheel(vp, 40)
    assert vp.camera.position[1] == pytest.approx(-10 - 10 * 0.88 ** 40)
    _wheel(vp, 40, delta=-120)
    assert vp.camera.position[1] == pytest.approx(-20)


def test_parallel_zoom_keeps_its_scale_and_cursor_anchor():
    vp = _street()
    cam = vp.camera
    cam.projection = "parallel"
    goal = (6, 15, 3)
    x, y, _ = cam.project([goal], 900, 600)[0]
    _wheel(vp, 6, x, y)
    assert cam.distance == pytest.approx(20 * 0.88 ** 6)
    assert cam.project([goal], 900, 600)[0, :2] == pytest.approx([x, y])


@pytest.mark.parametrize("projection", ["perspective", "parallel"])
def test_point_arms_keep_their_projected_size_at_different_depths(
        monkeypatch, projection):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from serpentine3d.ui import viewport

    vp = _view()
    cam = vp.camera
    cam.projection = projection
    # The orbit plane is right by the eye, both points are well beyond it.
    cam.distance = 0.12
    anchor = np.array([6_200_000., 0., 0.])
    cam.target += anchor
    pts = anchor + np.array([[0, 15, 1.7], [0, 132, 1.7]])
    mvp = viewport.anchored(cam.proj_matrix(900, 600) @ cam.view_matrix(), anchor)
    draws = []
    vp._preview = SimpleNamespace(update=draws.append, vao=0)
    monkeypatch.setattr(viewport, "GL", Mock())
    monkeypatch.setattr(vp, "_set_line_uniforms", Mock())
    monkeypatch.setattr(vp, "_line_width", Mock())
    for selected in (False, True):
        vp._draw_point_markers(mvp, pts, (1, 0, 0, 1), selected, anchor)
    widths = []
    for vertices in draws:
        ends = cam.project(vertices + anchor, 900, 600).reshape(2, 6, 3)
        widths.append(ends[:, 1, 0] - ends[:, 0, 0])
    assert widths[0][0] > 8
    assert widths[0][1] == pytest.approx(widths[0][0])
    assert np.all(widths[1] > widths[0])


def test_centre_zoom_and_inverted_fractional_steps_follow_preferences():
    from types import SimpleNamespace

    vp = _view()
    settings = {"zoom_to_cursor": False, "zoom_speed": 0.5, "invert_scroll": True}
    vp.config = SimpleNamespace(get=lambda group, key, default: settings.get(key, default))
    vp.scene.add(g.make_box((-1, 20, 0), 2, 1, 3))
    _wheel(vp, 1, 650, 100, delta=-60)
    assert vp.camera.position == pytest.approx([0, 20 - 40 * 0.88 ** 0.25, 1.7])


def test_cut_away_faces_do_not_catch_the_wheel(monkeypatch):
    vp = _view()
    vp.scene.add(g.make_box((-1, -10, 0), 2, 1, 3))
    vp.scene.add(g.make_box((-1, 20, 0), 2, 1, 3))
    monkeypatch.setattr(vp, "_clip_vectors", lambda: [(0, 1, 0, 0)])
    _wheel(vp, 1)
    assert vp.camera.position[1] == pytest.approx(-20 + 0.12 * 40)


def test_millimetre_detail_still_fills_the_view_in_a_large_scene():
    vp = _view()
    vp.scene.add(g.make_box((-0.01, 0, 0), 0.02, 0.01, 2))
    vp.scene.add(g.make_box((100, 100, 0), 1, 1, 1))
    cam = vp.camera
    cam.distance = 0.02
    _wheel(vp, 10)
    assert cam.distance == pytest.approx(0.02 * 0.88 ** 10)
    assert cam.clip_planes()[0] < cam.distance


@pytest.mark.parametrize("x", [450, 475, 495])
def test_scrolling_back_retraces_the_street_one_notch_at_a_time(x):
    vp = _street()
    cam = vp.camera
    path = []
    for _ in range(80):
        path.append((cam.position, cam.target.copy(), cam.distance))
        _wheel(vp, 1, x)
    for position, target, distance in reversed(path):
        _wheel(vp, 1, x, delta=-120)
        assert cam.position == pytest.approx(position, abs=1e-8)
        assert cam.target == pytest.approx(target, abs=1e-8)
        assert cam.distance == pytest.approx(distance)


def test_coalesced_and_fractional_notches_cross_the_walking_threshold():
    vp = _street()
    other = _street()
    start = vp.camera.position
    _wheel(vp, 1, delta=120 * 40)
    _wheel(other, 160, delta=30)
    assert vp.camera.position == pytest.approx(other.camera.position)
    _wheel(vp, 60, delta=-60)
    _wheel(vp, 1, delta=-120 * 10)
    assert vp.camera.position == pytest.approx(start)
    # Once back, further scrolling out is ordinary exponential zoom.
    _wheel(vp, 1, delta=-120)
    assert vp.camera.distance == pytest.approx(20 / 0.88)


def test_restoring_another_view_leaves_no_walk_to_unwind():
    vp = _street()
    before = vp.camera.state()
    _wheel(vp, 80)
    vp.camera.restore(before)
    _wheel(vp, 1, delta=-120)
    assert vp.camera.distance == pytest.approx(20 / 0.88)
    assert vp.camera.target == pytest.approx(before["target"])


def test_backing_out_after_turning_uses_the_current_ray_and_both_zoom_scales():
    vp = _street()
    cam = vp.camera
    start = cam.position
    _wheel(vp, 40)
    walked = cam.position[1] - start[1]
    cam.azimuth = math.pi
    turned = cam.position
    _wheel(vp, 40)
    before = cam.position
    zoomed = before[0] - turned[0]
    _wheel(vp, 1, delta=-80 * 120)
    # We turned to face +X. Both legs back out along -X, without sending
    # the eye kilometres from a drawing only tens of metres across.
    assert cam.position[1:] == pytest.approx(before[1:])
    assert before[0] - cam.position[0] == pytest.approx(walked + zoomed)
    assert cam.distance == pytest.approx(20)


def test_zooming_further_at_the_numerical_limit_does_not_trap_the_wheel():
    vp = _view()
    vp.scene.add(g.make_box((-3, 0, 0), 6, 1, 3))
    _wheel(vp, 180)
    distance = vp.camera.distance
    _wheel(vp, 1, delta=-120)
    assert vp.camera.distance > distance
