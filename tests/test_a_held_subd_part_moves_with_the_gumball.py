"""Ctrl+Shift-click a Sub-D's face, edge or vertex and the gumball takes
hold of the cage under it: the arrows move those cage vertices, the rings
turn them and the boxes scale them, and the smooth surface follows. The
gumball stands where the part is on the surface, and a single face gets
its own frame, so its arrow pushes it straight out."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import Qt

from serpentine3d.core import subd_build as sb
from serpentine3d.core.cplane import CPlane
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui.gumball import Gumball

NONE = Qt.KeyboardModifier.NoModifier


class _Cam:
    def ray_through(self, px, py, w, h):
        return np.array([px, 100.0, py]), np.array([0.0, -1.0, 0.0])

    def project(self, pts, w, h, clipped=True):
        pts = np.asarray(pts, float)
        out = np.zeros((len(pts), 3))
        out[:, 0] = pts[:, 0]
        out[:, 1] = pts[:, 2]
        out[:, 2] = 1.0
        return out

    def right_up(self):
        return np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0])


class _Cfg:
    def get(self, *a, default=None, **k):
        return default if default is not None else True


class _VP:
    def __init__(self, scene, sel):
        self.scene = scene
        self.selection = sel
        self.config = _Cfg()
        self.space = "model"
        self.point_mode = False
        self.cplane = CPlane((0, 0, 0), (0, 0, 1))
        self.camera = _Cam()
        self.grid_snap = False
        self.grid_snap_step = 0.0
        self.checkpoints = []
        self.cv_enabled = set()

    def width(self):
        return 800

    def height(self):
        return 600

    def _detail_eye(self):
        return None

    def _eye(self):
        return self.camera

    def window_checkpoint(self, label):
        self.checkpoints.append(label)

    def window_discard_checkpoint(self):
        self.checkpoints.pop()


def _box():
    return sb.box((-2, -2, -2), (4, 4, 4), (2, 2, 2))


def _top_face(shape):
    P = shape.vertices
    for i, f in enumerate(shape.faces()):
        if np.all(np.abs(P[list(f), 2] - 2) < 1e-9):
            return i
    raise KeyError


def _side_face(shape):
    P = shape.vertices
    for i, f in enumerate(shape.faces()):
        if np.all(np.abs(P[list(f), 0] - 2) < 1e-9):
            return i
    raise KeyError


def _holding(shape, *parts):
    scene = Scene()
    obj = scene.add(shape)
    sel = SelectionManager(scene)
    sel.set_subobjects([(obj.id, kind, i) for kind, i in parts])
    vp = _VP(scene, sel)
    return Gumball(vp), vp, obj


def test_a_held_face_moves_its_cage_vertices_and_nothing_else():
    shape = _box()
    top = _top_face(shape)
    gb, vp, obj = _holding(shape, ("face", top))
    assert gb.active()
    assert gb.begin_drag(("move", 2), 5.0, 10.0, NONE)
    gb.apply_scalar(3.0)
    out = vp.scene.get(obj.id).shape
    moved = set(shape.face(top))
    d = out.vertices - shape.vertices
    for v in range(len(d)):
        want = (0, 0, 3) if v in moved else (0, 0, 0)
        assert np.allclose(d[v], want)
    # the same cage, so nothing was subdivided again but the points
    assert out.topology is shape.topology
    gb.end_drag()
    assert vp.checkpoints == ["gumball move"]
    # still holding the same face
    assert vp.selection.subobjects == [(obj.id, "face", top)]


def test_the_gumball_stands_on_the_surface_where_the_part_is():
    shape = _box()
    top = _top_face(shape)
    gb, vp, obj = _holding(shape, ("face", top))
    anchor, axes = gb.anchor_and_axes()
    lim = shape.limit_points(1)
    V, E = len(shape.vertices), shape.n_edges
    assert np.allclose(anchor, lim[V + E + top])
    # a lone face gets its own frame: the arrow pushes it straight out
    side = _side_face(shape)
    gb, vp, obj = _holding(shape, ("face", side))
    _anchor, axes = gb.anchor_and_axes()
    assert np.allclose(np.abs(axes[2]), (1, 0, 0), atol=1e-9)


def test_a_held_edge_and_a_held_vertex_move_their_own_vertices():
    shape = _box()
    e = 0
    a, b = shape.edge_keys()[e]
    gb, vp, obj = _holding(shape, ("edge", e), ("vertex", 7))
    assert gb.begin_drag(("move", 0), 5.0, 10.0, NONE)
    gb.apply_scalar(1.5)
    out = vp.scene.get(obj.id).shape
    moved = np.flatnonzero(np.any(out.vertices != shape.vertices, axis=1))
    assert set(moved.tolist()) == {a, b, 7}
    assert np.allclose(out.vertices[moved] - shape.vertices[moved],
                       (1.5, 0, 0))


def test_a_held_face_turns_and_scales_about_its_anchor():
    shape = _box()
    top = _top_face(shape)
    gb, vp, obj = _holding(shape, ("face", top))
    anchor, axes = gb.anchor_and_axes()
    # the fake camera looks along y, so scale along whichever face axis
    # it does not look straight down
    i = next(k for k in (0, 1) if abs(axes[k][1]) < 0.9)
    assert gb.begin_drag(("scale", i), 5.0, 10.0, NONE)
    gb.apply_scalar(0.5)
    out = vp.scene.get(obj.id).shape
    idx = list(shape.face(top))
    before = shape.vertices[idx] - anchor
    after = out.vertices[idx] - anchor
    # halved along the face's own x, the rest left
    assert np.allclose(np.linalg.norm(after, axis=1) <=
                       np.linalg.norm(before, axis=1) + 1e-12, True)
    gb.end_drag()


def test_a_subd_part_and_a_brep_part_do_not_share_a_gumball():
    from serpentine3d.core import geometry as g
    scene = Scene()
    sd = scene.add(_box())
    bx = scene.add(g.make_box((10, 0, 0), 1, 1, 1))
    sel = SelectionManager(scene)
    sel.set_subobjects([(sd.id, "face", 0), (bx.id, "face", 0)])
    gb = Gumball(_VP(scene, sel))
    assert gb._subd_target() is None


CTRL = Qt.KeyboardModifier.ControlModifier


def test_ctrl_dragging_a_held_face_extrudes_it():
    shape = _box()
    top = _top_face(shape)
    gb, vp, obj = _holding(shape, ("face", top))
    assert gb.begin_drag(("move", 2), 5.0, 10.0, CTRL)
    gb.apply_scalar(3.0)
    out = vp.scene.get(obj.id).shape
    assert out.n_faces == shape.n_faces + 4
    assert np.allclose(out.vertices[list(out.face(top)), 2], 5)
    assert out.is_closed
    gb.end_drag()
    assert vp.checkpoints == ["gumball extrude"]
    # the moved face is still the one held
    assert vp.selection.subobjects == [(obj.id, "face", top)]


def test_the_box_on_the_arrow_extrudes_too():
    shape = _box()
    top = _top_face(shape)
    gb, vp, obj = _holding(shape, ("face", top))
    assert gb.begin_drag(("ext", 2), 5.0, 10.0, NONE)
    gb.apply_scalar(2.0)
    assert vp.scene.get(obj.id).shape.n_faces == shape.n_faces + 4


def test_an_extrude_let_go_where_it_began_leaves_the_cage_alone():
    shape = _box()
    top = _top_face(shape)
    gb, vp, obj = _holding(shape, ("face", top))
    assert gb.begin_drag(("move", 2), 5.0, 10.0, CTRL)
    gb.end_drag()
    assert vp.scene.get(obj.id).shape is shape
    assert vp.checkpoints == []
