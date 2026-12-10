"""Moving a blend's point shows the tangent line to move it along.

BlendCrv with Tangent leaves a curve running on from the ends of the two it
joins. Select its second point and Move it, and nothing showed which way it
had to go to stay smooth: off by a hair, and the blend kinked where it met
the curve.

Now Move draws the tangent line through the point it moves from, and the
cursor snaps onto the line near it, as in Rhino. Snapping is a pull, not a
lock: away from the line the point goes where it is put, and a point
dragged with the mouse, outside any command, moves as freely as before.
"""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from serpentine3d.core import geometry as g
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
import serpentine3d.commands  # registers all commands  # noqa: F401
from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core.history import History
from serpentine3d.ui.viewport import Viewport

NONE = Qt.KeyboardModifier.NoModifier

# Two lines heading towards each other, offset, so the blend between them is
# an S: it leaves (10,0,0) heading +x and arrives at (20,10,0) heading +x.
LEFT = ((0.0, 0.0, 0.0), (10.0, 0.0, 0.0))
RIGHT = ((20.0, 10.0, 0.0), (30.0, 10.0, 0.0))


def _lines():
    return g.make_line(*LEFT), g.make_line(*RIGHT)


def _blend():
    a, b = _lines()
    return g.blend_curves(a, b, continuity="tangent")


def _unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def _tangent_at_start(shape):
    (p, t), _ = g._curve_end_tangents(shape)
    return p, t


# -- which points, on which lines --

def test_both_inner_points_of_a_blend_have_a_line():
    guides = g.tangent_guides(_blend(), list(_lines()))
    assert set(guides) == {1, 2}
    end, along = guides[1]
    assert np.allclose(end, LEFT[1]) and np.allclose(along, (1, 0, 0))
    end, along = guides[2]
    assert np.allclose(end, RIGHT[0]) and np.allclose(along, (-1, 0, 0))


def test_a_curve_touching_nothing_has_no_lines():
    assert g.tangent_guides(_blend(), []) == {}


def test_an_end_that_meets_at_an_angle_has_no_line():
    # the same end point, but the other curve comes in from below: the curve
    # is not tangent there, so there is no tangency to keep
    across = g.make_line((10.0, -10.0, 0.0), (10.0, 0.0, 0.0))
    assert 1 not in g.tangent_guides(_blend(), [across])


def test_a_point_held_by_both_ends_stays_free():
    # three points: the middle one is next to both ends and cannot follow
    # two lines at once
    pts = [(10.0, 0.0, 0.0), (15.0, 0.0, 0.0), (20.0, 10.0, 0.0)]
    arc = g.make_control_curve(pts, degree=2)
    assert len(g.get_control_points(arc)) == 3
    flat = g.make_line((0.0, 0.0, 0.0), (10.0, 0.0, 0.0))
    up = g.make_line((20.0, 10.0, 0.0),
                     tuple(np.add((20.0, 10.0, 0.0),
                                  np.subtract(pts[2], pts[1]))))
    assert 1 not in g.tangent_guides(arc, [flat, up])


def test_sliding_along_the_line_keeps_the_blend_tangent():
    blend = _blend()
    end, along = g.tangent_guides(blend, list(_lines()))[1]
    moved = g.move_control_point(blend, 1, tuple(end + along * 7.0))
    p, t = _tangent_at_start(moved)
    assert np.allclose(p, LEFT[1])
    assert np.linalg.norm(np.cross(t, (1, 0, 0))) < 1e-9


# -- Move offers the line --

@pytest.fixture
def env():
    scene = Scene()
    sel = SelectionManager(scene)
    ctx = CommandContext(scene, sel, History(scene))
    a, b = _lines()
    scene.add(a)
    scene.add(b)
    obj = scene.add(_blend())
    return scene, sel, CommandProcessor(ctx), obj


def test_moving_the_second_point_offers_its_tangent_line(env):
    scene, sel, proc, obj = env
    sel.set_subobjects([(obj.id, "cv", 1)])
    proc.run("move")
    proc.provide_text("3,4,0")
    guides = proc.request.guides
    assert guides is not None and len(guides) == 1
    base, along = guides[0]
    assert np.allclose(base, (3.0, 4.0, 0.0)), "not through the from point"
    assert np.allclose(along, (1.0, 0.0, 0.0))


def test_moving_along_the_line_keeps_the_blend_tangent(env):
    scene, sel, proc, obj = env
    sel.set_subobjects([(obj.id, "cv", 1)])
    proc.run("move")
    proc.provide_text("0,0,0")
    proc.provide_text("6,0,0")
    assert not proc.busy
    p, t = _tangent_at_start(scene.get(obj.id).shape)
    assert np.allclose(p, LEFT[1])
    assert np.linalg.norm(np.cross(t, (1, 0, 0))) < 1e-9


def test_the_line_does_not_stop_a_move_off_it(env):
    scene, sel, proc, obj = env
    before = np.asarray(g.get_control_points(scene.get(obj.id).shape))
    sel.set_subobjects([(obj.id, "cv", 1)])
    proc.run("move")
    proc.provide_text("0,0,0")
    proc.provide_text("0,5,0")
    after = np.asarray(g.get_control_points(scene.get(obj.id).shape))
    assert np.allclose(after[1], before[1] + (0.0, 5.0, 0.0))


def test_an_end_point_gets_no_line(env):
    scene, sel, proc, obj = env
    sel.set_subobjects([(obj.id, "cv", 0)])
    proc.run("move")
    proc.provide_text("0,0,0")
    assert proc.request.guides is None


def test_a_blend_touching_nothing_gets_no_line():
    scene = Scene()
    sel = SelectionManager(scene)
    proc = CommandProcessor(CommandContext(scene, sel, History(scene)))
    obj = scene.add(_blend())
    sel.set_subobjects([(obj.id, "cv", 1)])
    proc.run("move")
    proc.provide_text("0,0,0")
    assert proc.request.guides is None


# -- the viewport: drawn, a pull near it, free away from it --

@pytest.fixture
def pane():
    QApplication.instance() or QApplication([])
    scene = Scene()
    vp = Viewport(scene, SelectionManager(scene))
    vp.resize(800, 600)
    vp.set_view("top")
    vp.grid_snap = False
    a, b = _lines()
    scene.add(a)
    scene.add(b)
    obj = scene.add(_blend())
    vp.camera.target = np.array([15.0, 5.0, 0.0])
    vp.camera.distance = 60.0
    return vp, obj


def _screen(vp, pt):
    scr = vp.camera.project(np.asarray([pt], float), vp.width(), vp.height())
    return float(scr[0][0]), float(scr[0][1])


def test_near_the_line_the_cursor_lands_on_it(pane):
    vp, _ = pane
    vp.point_guides = (((0.0, 30.0, 0.0), (1.0, 0.0, 0.0)),)
    x, y = _screen(vp, (12.0, 30.0, 0.0))
    p = vp._on_point_guide(x + 2.0, y + 5.0)
    assert p is not None and abs(p[1] - 30.0) < 1e-6 and abs(p[2]) < 1e-6


def test_a_point_on_the_line_is_marked_as_a_tangent_snap(pane):
    vp, _ = pane
    vp.point_guides = (((0.0, 30.0, 0.0), (1.0, 0.0, 0.0)),)
    vp.point_mode = True
    x, y = _screen(vp, (12.0, 30.0, 0.0))
    p = vp.world_point_at(x + 2.0, y + 5.0)
    assert p is not None and abs(p[1] - 30.0) < 1e-6
    assert vp._active_snap is not None and vp._active_snap[1] == "tan"
    vp.world_point_at(x, y + 60.0)
    assert vp._active_snap is None, "the mark stayed after leaving the line"


def test_with_grid_snap_the_point_steps_along_the_line(pane):
    # as it does along a held direction: whole grid steps from the point
    # the move is taken from, not from the world's grid lines
    vp, _ = pane
    vp.grid_snap = True
    vp.grid_snap_step = 1.0
    vp.point_guides = (((0.3, 30.0, 0.0), (1.0, 0.0, 0.0)),)
    vp.point_mode = True
    x, y = _screen(vp, (12.4, 30.0, 0.0))
    p = vp.world_point_at(x, y + 5.0)
    assert p is not None
    assert np.allclose(p, (12.3, 30.0, 0.0)), p
    assert vp._active_snap is not None and vp._active_snap[1] == "tan"


def test_the_tangent_snap_has_a_glyph_of_its_own():
    from serpentine3d.ui.viewport import _snap_marker
    at, right, up = np.zeros(3), np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
    tan = _snap_marker("tan", at, right, up, 1.0)
    near = _snap_marker("near", at, right, up, 1.0)
    assert len(tan) > len(near), "it fell through to the Near slash"


def test_away_from_the_line_the_cursor_is_free(pane):
    vp, _ = pane
    vp.point_guides = (((0.0, 30.0, 0.0), (1.0, 0.0, 0.0)),)
    x, y = _screen(vp, (12.0, 30.0, 0.0))
    assert vp._on_point_guide(x, y + 60.0) is None


def test_a_point_dragged_outside_a_command_moves_freely(pane):
    vp, obj = pane
    vp.cv_enabled.add(obj.id)
    before = np.asarray(g.get_control_points(vp.scene.get(obj.id).shape))
    x, y = _screen(vp, before[1])
    for kind, at in (("press", (x, y)), ("move", (x, y - 40.0))):
        t = {"press": QEvent.Type.MouseButtonPress,
             "move": QEvent.Type.MouseMove}[kind]
        button = (Qt.MouseButton.LeftButton if kind == "press"
                  else Qt.MouseButton.NoButton)
        ev = QMouseEvent(t, QPointF(*at), QPointF(*at), button,
                         Qt.MouseButton.LeftButton, NONE)
        (vp.mousePressEvent if kind == "press" else vp.mouseMoveEvent)(ev)
    after = np.asarray(g.get_control_points(vp.scene.get(obj.id).shape))
    assert after[1][1] > before[1][1] + 1.0, "the point did not follow"
