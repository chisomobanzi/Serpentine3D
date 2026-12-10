"""Ctrl+Shift on a Sub-D picks a part of its cage: the face under the
cursor, the cage edge whose image on the surface it is on, or a cage
vertex where that vertex lands on the surface; never one round the back."""

import numpy as np

from serpentine3d.core import subd_build as sb
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui import viewport as vp_mod


def _viewport(scene):
    view = vp_mod.Viewport(scene, SelectionManager(scene))
    view.resize(800, 600)
    view.camera.set_standard_view("front")       # looking along +Y
    view.camera.target = np.array([0.0, 0.0, 0.0])
    view.camera.distance = 20.0
    return view


def _px(view, pt):
    scr = view.camera.project(np.asarray([pt], float), view.width(),
                              view.height())
    return float(scr[0, 0]), float(scr[0, 1])


def _box():
    return sb.box((-2, -2, -2), (4, 4, 4), (2, 2, 2))


def test_the_face_under_the_cursor():
    scene = Scene()
    obj = scene.add(_box())
    view = _viewport(scene)
    shape = obj.shape
    # the front (-y) face at the lower left: its middle on the surface
    P = shape.vertices
    front = [i for i, f in enumerate(shape.faces())
             if np.all(np.abs(P[list(f), 1] + 2) < 1e-9)]
    f = front[0]
    at = shape.part_points(faces=[f])[0]
    hit = view.pick_subobject(*_px(view, at))
    assert hit == (obj.id, "face", f)


def test_a_vertex_where_it_lands_on_the_surface():
    scene = Scene()
    obj = scene.add(_box())
    view = _viewport(scene)
    shape = obj.shape
    # the cage vertex in the middle of the front face
    v = int(np.argmin(np.linalg.norm(shape.vertices - (0, -2, 0), axis=1)))
    at = shape.part_points(vertices=[v])[0]
    x, y = _px(view, at)
    assert view.pick_subobject(x + 2, y - 1) == (obj.id, "vertex", v)


def test_never_the_vertex_round_the_back():
    scene = Scene()
    obj = scene.add(_box())
    view = _viewport(scene)
    shape = obj.shape
    back = int(np.argmin(np.linalg.norm(shape.vertices - (0, 2, 0), axis=1)))
    # seen from the front it is right behind the front one, which is the
    # one a click there means
    hit = view.pick_subobject(*_px(view, shape.part_points(
        vertices=[back])[0]))
    front = int(np.argmin(np.linalg.norm(shape.vertices - (0, -2, 0),
                                         axis=1)))
    assert hit == (obj.id, "vertex", front)


def test_an_edge_on_its_image():
    scene = Scene()
    obj = scene.add(_box())
    view = _viewport(scene)
    dm = obj.mesh
    # a segment on the front of the object, well clear of every vertex
    front = np.flatnonzero(dm.edge_segments.mean(axis=1)[:, 1] < -1.5)
    verts = obj.shape.part_points(vertices=range(len(obj.shape.vertices)))
    vpx = np.array([_px(view, p) for p in verts])
    clear = [k for k in front
             if np.min(np.linalg.norm(vpx - _px(view, dm.edge_segments[k]
                                                .mean(axis=0)), axis=1))
             > 2 * vp_mod.PICK_RADIUS_PX]
    seg = int(clear[0])
    e = int(dm.edge_of_segment[seg])
    a, b = dm.edge_segments[seg]
    hit = view.pick_subobject(*_px(view, (a + b) / 2))
    assert hit == (obj.id, "edge", e)
