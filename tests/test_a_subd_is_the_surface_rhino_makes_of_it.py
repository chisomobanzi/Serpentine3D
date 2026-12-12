"""A Sub-D's surface is the one Rhino makes of the same cage: not plain
Catmull-Clark everywhere, but openNURBS's rules, which weight a smooth
edge's end at a crease, a dart or a corner by the angle of its sector.
The oracle is Rhino itself: the cage goes to rhino3dm as a SubD, Rhino
subdivides it and puts its vertices on its limit surface, and ours must
land on the same points."""

import math

import numpy as np
import pytest

rhino3dm = pytest.importorskip("rhino3dm")

from serpentine3d.core import subd_build as sb                 # noqa: E402
from serpentine3d.core.subd import INF, SubDShape               # noqa: E402
from serpentine3d.fileio.rhino import _walk                      # noqa: E402
from serpentine3d.fileio.rhino_subd_archive import subd_to_r3    # noqa: E402


def _rhino_level(shape, level):
    """Rhino's control net after `level` steps, and its limit points."""
    subd = subd_to_r3(shape).Duplicate()
    if level:
        subd.Subdivide(level)
    net, lim = [], []
    for v in _walk(subd.Vertices):
        p, q = v.ControlNetPoint, v.SurfacePoint
        net.append((p.X, p.Y, p.Z))
        lim.append((q.X, q.Y, q.Z))
    return np.asarray(net), np.asarray(lim)


def _apart(a, b):
    """How far the furthest point of either set is from the other set."""
    d = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)
    return max(d.min(axis=1).max(), d.min(axis=0).max())


def _matches_rhino(shape, tol=1e-9):
    net0, lim0 = _rhino_level(shape, 0)
    # the cage vertices go across in order, so their limits compare in order
    ours0 = shape.limit_points(1)[: len(shape.vertices)]
    assert np.abs(ours0 - lim0).max() < tol, "limit points of the cage"
    net1, lim1 = _rhino_level(shape, 1)
    assert _apart(shape.refined(1).positions, net1) < tol, "one step"
    assert _apart(shape.limit_points(1), lim1) < tol, "limits after a step"


def _cube():
    return sb.box((-1, -1, -1), (2, 2, 2), (1, 1, 1))


def _edge(shape, a, b):
    """The cage edge from the vertex nearest `a` to the one nearest `b`."""
    P = shape.vertices
    i = int(np.argmin(np.linalg.norm(P - a, axis=1)))
    j = int(np.argmin(np.linalg.norm(P - b, axis=1)))
    return (min(i, j), max(i, j))


def test_a_plain_cage_already_matches():
    _matches_rhino(_cube())
    _matches_rhino(sb.box((0, 0, 0), (3, 2, 1), (3, 2, 1)))


def test_a_crease_with_a_dart_at_each_end():
    cube = _cube()
    _matches_rhino(cube.with_creases({_edge(cube, (1, 1, 1), (1, 1, -1)):
                                      INF}))


def test_a_crease_that_turns_a_corner_of_the_cube():
    cube = _cube()
    e1 = _edge(cube, (1, 1, 1), (1, 1, -1))
    e2 = _edge(cube, (1, 1, 1), (-1, 1, 1))
    _matches_rhino(cube.with_creases({e1: INF, e2: INF}))


def test_corners_where_three_creases_meet():
    cube = _cube()
    keys = cube.edge_keys()
    top = [k for k in keys if cube.vertices[k[0]][2] > 0
           and cube.vertices[k[1]][2] > 0]
    sides = [k for k in keys if cube.vertices[k[0]][2]
             != cube.vertices[k[1]][2]]
    _matches_rhino(cube.with_creases({k: INF for k in top + sides[:2]}))


def test_a_corner_on_a_bent_crease():
    cube = _cube()
    e1 = _edge(cube, (1, 1, 1), (1, 1, -1))
    e2 = _edge(cube, (1, 1, 1), (-1, 1, 1))
    v = int(np.argmin(np.linalg.norm(cube.vertices - (1, 1, 1), axis=1)))
    _matches_rhino(cube.with_creases({e1: INF, e2: INF})
                   .with_corners({v: INF}))


def test_an_open_sheet_and_an_l_shaped_one():
    _matches_rhino(sb.plane((0, 0, 0), (3, 2), (3, 2)))
    # an L: its inner corner is an open-edge vertex with three faces
    pts = [(x, y, 0.1 * x * y) for y in range(3) for x in range(3)][:8]
    faces = [(0, 1, 4, 3), (1, 2, 5, 4), (3, 4, 7, 6)]
    _matches_rhino(SubDShape(pts, faces))


def test_a_cylinder_with_open_ends_and_a_cone_tip():
    _matches_rhino(sb.cylinder((0, 0, 0), 1.0, 2.0, caps=False))
    _matches_rhino(sb.cone((0, 0, 0), 1.0, 2.0))


def test_polygons_and_triangles():
    ring = [(math.cos(a), math.sin(a)) for a in
            np.linspace(0, 2 * math.pi, 6)[:-1]]
    verts = [(x, y, 0.0) for x, y in ring] + [(x, y, 1.0) for x, y in ring]
    faces = [tuple(range(4, -1, -1)), tuple(range(5, 10))]
    faces += [(i, (i + 1) % 5, (i + 1) % 5 + 5, i + 5) for i in range(5)]
    prism = SubDShape(verts, faces)
    _matches_rhino(prism)
    e = prism.edge_keys()[0]
    _matches_rhino(prism.with_creases({e: INF}))


def test_semi_sharp_creases_alone_and_meeting():
    cube = _cube()
    keys = cube.edge_keys()
    _matches_rhino(cube.with_creases({keys[0]: 2.0}))
    _matches_rhino(cube.with_creases({keys[0]: 1.5, keys[3]: 0.5}))
    # three semi-sharp edges at every corner: the sharpest of them leans
    # the corner, not their mean
    _matches_rhino(cube.with_creases({k: 1.0 + 0.5 * (i % 3)
                                      for i, k in enumerate(keys)}))
    # a semi-sharp edge ending at a hard crease
    e1 = _edge(cube, (1, 1, 1), (1, 1, -1))
    e2 = _edge(cube, (1, 1, 1), (-1, 1, 1))
    _matches_rhino(cube.with_creases({e1: INF, e2: 2.5}))


def test_two_steps_down_it_is_still_rhinos():
    cube = _cube()
    e1 = _edge(cube, (1, 1, 1), (1, 1, -1))
    e2 = _edge(cube, (1, 1, 1), (-1, 1, 1))
    shape = cube.with_creases({e1: INF, e2: INF})
    net2, lim2 = _rhino_level(shape, 2)
    assert _apart(shape.refined(2).positions, net2) < 1e-9
    assert _apart(shape.limit_points(2), lim2) < 1e-9


def test_the_dart_masks_are_openNURBS_own():
    from serpentine3d.core.subd import _dart_mask
    assert np.allclose(_dart_mask(2), np.array([16, 20, 3, 20, 3]) / 62)
    assert np.allclose(_dart_mask(3),
                       np.array([243, 130, 19, 120, 29, 120, 19]) / 680)
    assert np.allclose(_dart_mask(4), np.array(
        [752, 210, 29, 160, 44, 180, 44, 160, 29]) / 1608)
