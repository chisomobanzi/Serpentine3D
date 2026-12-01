"""A move says how it moved, so a renderer can follow it without the shape.

Raytraced mode holds each object's triangles in Cycles. A gumball drag
replaces the object's shape dozens of times a second, and meshing each new
shape again (or building the whole session again) left the render frozen
until the drag stopped. `Scene.replace_shape(..., moved=(base, matrix))`
says the new shape is `base` carried by `matrix`, and the object keeps that
as `_moved`, so the renderer can move what it holds instead. Whatever else
replaces the object says nothing, and leaves `_moved` None.
"""
from __future__ import annotations

import math

import numpy as np
import pytest
from OCP.BRep import BRep_Tool
from OCP.TopAbs import TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from serpentine3d.core import geometry as g
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.utils import math3d


def _corners(shape) -> np.ndarray:
    pts = []
    exp = TopExp_Explorer(shape, TopAbs_VERTEX)
    while exp.More():
        p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(exp.Current()))
        pts.append((p.X(), p.Y(), p.Z()))
        exp.Next()
    return np.unique(np.round(np.array(pts), 9), axis=0)


def _carries(base, matrix, shape) -> bool:
    """Whether `matrix` takes every corner of `base` onto one of `shape`'s,
    and the two have as many."""
    m = np.asarray(matrix, float)
    assert m.shape == (4, 4) and np.allclose(m[3], (0, 0, 0, 1))
    there = _corners(base) @ m[:3, :3].T + m[:3, 3]
    got = _corners(shape)
    if len(there) != len(got):
        return False
    gaps = np.linalg.norm(there[:, None, :] - got[None, :, :], axis=2)
    return bool(gaps.min(axis=1).max() < 1e-6)


def _moved_right(obj, base) -> bool:
    return (obj._moved is not None and obj._moved[0] is base
            and _carries(base, obj._moved[1], obj.shape))


# -- the scene -----------------------------------------------------------------

def test_replace_shape_keeps_how_the_shape_moved():
    scene = Scene()
    box = scene.add(g.make_box((0, 0, 0), 1, 2, 3))
    base = box.shape
    heard = []
    scene.add_listener(lambda: heard.append(1))
    revision = scene.revision
    matrix = math3d.translation((5, 0, 0))
    new = scene.replace_shape(box.id, g.translate(base, (5, 0, 0)),
                              moved=(base, matrix))
    assert scene.get(box.id) is new and new._moved[0] is base
    assert np.array_equal(new._moved[1], matrix)
    assert scene.revision == revision + 1 and heard == [1]


def test_whatever_else_replaces_the_object_forgets_it():
    scene = Scene()
    history = History(scene)
    box = scene.add(g.make_box((0, 0, 0), 1, 1, 1))
    assert box._moved is None
    history.checkpoint("move")
    base = box.shape
    scene.replace_shape(box.id, g.translate(base, (1, 0, 0)),
                        moved=(base, math3d.translation((1, 0, 0))))
    assert scene.get(box.id)._moved is not None
    assert scene.update(box.id, color=(1, 0, 0))._moved is None

    moved = scene.replace_shape(box.id, g.translate(base, (2, 0, 0)),
                                moved=(base, math3d.translation((2, 0, 0))))
    assert moved.clone()._moved is None
    assert scene.replace_shape(box.id, g.make_box((0, 0, 0), 3, 3, 3)) \
        ._moved is None

    scene.replace_shape(box.id, g.translate(base, (3, 0, 0)),
                        moved=(base, math3d.translation((3, 0, 0))))
    history.undo()
    assert scene.get(box.id)._moved is None
    history.redo()
    assert scene.get(box.id)._moved is None


def test_it_is_no_part_of_what_the_object_is():
    scene = Scene()
    box = scene.add(g.make_box((0, 0, 0), 1, 1, 1))
    base = box.shape
    shape = g.translate(base, (1, 0, 0))
    moved = scene.replace_shape(box.id, shape,
                                moved=(base, math3d.translation((1, 0, 0))))
    plain = moved.clone()
    assert plain._moved is None and plain == moved
    assert "_moved" not in repr(moved)


# -- the matrices ------------------------------------------------------------

BOX = g.make_box((1, 2, 3), 4, 2, 1)


@pytest.mark.parametrize("name, shape, matrix", [
    ("translate", g.translate(BOX, (3, -1, 2)),
     math3d.translation((3, -1, 2))),
    ("rotate", g.rotate(BOX, (1, 1, 0), (1, 2, 3), 37.0),
     math3d.rotation((1, 1, 0), (1, 2, 3), 37.0)),
    ("scale", g.scale(BOX, (2, 0, 1), 1.5), math3d.scaling((2, 0, 1), 1.5)),
    ("scalenu", g.scale(BOX, (2, 0, 1), 1.0, factors=(2, 0.5, 3)),
     math3d.scaling((2, 0, 1), (2, 0.5, 3))),
    ("along an axis", g.scale_along_axis(BOX, (0, 1, 0), (1, 1, 0), 2.5),
     math3d.axis_scaling((0, 1, 0), (1, 1, 0), 2.5)),
    ("mirror", g.mirror(BOX, (0, 0, 2), (0, 1, 1)),
     math3d.reflection((0, 0, 2), (0, 1, 1))),
])
def test_each_matrix_does_what_its_transform_does(name, shape, matrix):
    assert _carries(BOX, matrix, shape), name


# -- the gumball ---------------------------------------------------------------

@pytest.fixture
def pane(_qapp):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    from serpentine3d.ui.viewport import Viewport
    scene = Scene()
    sel = SelectionManager(scene)
    vp = Viewport(scene, sel)
    vp.resize(900, 700)
    vp.camera.target = np.zeros(3)
    vp.camera.distance = 40.0
    box = scene.add(g.make_box((-2, -1, 0), 4, 2, 1))
    sel.set([box.id])
    yield vp, scene, box
    vp.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _grab(vp, kind, axis):
    from PySide6.QtCore import Qt
    assert vp.gumball.begin_drag((kind, axis), vp.width() / 2,
                                 vp.height() / 2,
                                 Qt.KeyboardModifier.NoModifier)


@pytest.mark.parametrize("kind, axis, value, uniform", [
    ("move", 0, 3.0, False), ("move", 2, -1.5, False),
    ("rot", 2, 30.0, False), ("rot", 0, -75.0, False),
    ("scale", 1, 1.7, False), ("scale", 0, 0.5, True),
])
def test_a_gumball_drag_says_how_from_where_it_began(pane, kind, axis,
                                                     value, uniform):
    vp, scene, box = pane
    start = box.shape
    _grab(vp, kind, axis)
    vp.gumball.apply_scalar(value / 2, uniform=uniform)
    vp.gumball.apply_scalar(value, uniform=uniform)
    # every step is the whole drag so far, from the shape it began on
    assert _moved_right(scene.get(box.id), start)
    vp.gumball.end_drag()


def test_scaling_in_a_plane_says_how(pane):
    vp, scene, box = pane
    start = box.shape
    _grab(vp, "pad", 2)
    anchor, axes = vp.gumball.drag["anchor"], vp.gumball.drag["axes"]
    vp.gumball._scale_in_plane_by(anchor, axes[2], 1.8)
    assert _moved_right(scene.get(box.id), start)
    vp.gumball.end_drag()


def test_a_drag_taken_back_to_nothing_says_so(pane):
    vp, scene, box = pane
    start = box.shape
    _grab(vp, "move", 0)
    vp.gumball.type_char("4")
    vp.gumball.type_char("back")           # nothing typed: back to start
    obj = scene.get(box.id)
    assert obj._moved is not None and obj._moved[0] is start
    assert np.allclose(obj._moved[1], np.eye(4))
    vp.gumball.end_drag()


def test_a_held_face_is_reshaped_and_says_nothing(pane):
    from PySide6.QtCore import Qt
    vp, scene, box = pane
    top = max(range(len(g.faces_of(box.shape))),
              key=lambda i: g.centroid(g.faces_of(box.shape)[i])[2])
    vp.selection.set_subobjects([(box.id, "face", top)])
    assert vp.gumball.begin_drag(("move", 2), vp.width() / 2,
                                 vp.height() / 2,
                                 Qt.KeyboardModifier.NoModifier)
    vp.gumball.apply_scalar(1.0)
    assert scene.get(box.id)._moved is None
    vp.gumball.end_drag()


def test_a_nudge_says_how(pane):
    vp, scene, box = pane
    start = box.shape
    assert vp._nudge((1, 0, 0))
    assert _moved_right(scene.get(box.id), start)


# -- commands ----------------------------------------------------------------

def _run(env, name, *answers):
    scene, _sel, _hist, _ctx, proc = env
    box = scene.add(g.make_box((0, 0, 0), 2, 1, 1), name="Box")
    start = box.shape
    proc.run(name)
    proc.click_object(box.id)
    proc.finish_selection()
    for a in answers:
        proc.provide_text(",".join(map(str, a)) if isinstance(a, tuple)
                          else str(a))
    assert not proc.busy, proc.prompt_text()
    return scene.get(box.id), start


@pytest.mark.parametrize("name, answers", [
    ("move", [(0, 0, 0), (3, 4, 0)]),
    ("rotate", [(1, 0, 0), 45]),
    ("scale", [(0, 0, 0), 2]),
    ("scalenu", [(0, 0, 0), 2, 3, 0.5]),
    ("scale1d", [(0, 0, 0), 2]),
    ("scale2d", [(0, 0, 0), 2]),
    ("mirror", ["c=No", (0, 0, 0), (1, 1, 0)]),
    ("rotate3d", [(0, 0, 0), (1, 0, 0), 60]),
])
def test_a_transform_command_says_how(env, name, answers):
    obj, start = _run(env, name, *answers)
    assert obj.shape is not start, "the command did nothing"
    assert _moved_right(obj, start), name


def test_the_api_says_how(_qapp):
    from serpentine3d.app import MainWindow
    from serpentine3d.api import SerpApi
    w = MainWindow()
    try:
        api = SerpApi(w)
        box = w.scene.add(g.make_box((0, 0, 0), 1, 1, 1), name="Crate")
        for op, params in (("move", {"offset": [1, 2, 3]}),
                           ("rotate", {"center": [0, 0, 0], "axis": [0, 0, 1],
                                       "angle": 30}),
                           ("scale", {"center": [1, 1, 1], "factor": 2}),
                           ("scale", {"factors": [1, 2, 3]}),
                           ("mirror", {"plane_point": [0, 0, 0],
                                       "plane_normal": [1, 0, 0]})):
            start = w.scene.get(box.id).shape
            api.transform(op, ["Crate"], params)
            assert _moved_right(w.scene.get(box.id), start), op
    finally:
        w.mark_saved()
        w.close()
        w.deleteLater()


def test_rescaling_for_new_units_says_how(env):
    scene, _sel, _hist, _ctx, proc = env
    box = scene.add(g.make_box((1, 1, 1), 2, 1, 1), name="Box")
    start = box.shape
    proc.run("units")
    proc.provide_text("cm")
    proc.provide_text("Yes")
    assert not proc.busy, proc.prompt_text()
    obj = scene.get(box.id)
    assert obj.shape is not start and _moved_right(obj, start)
    assert math.isclose(obj._moved[1][0, 0], 0.1)
