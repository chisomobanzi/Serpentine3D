"""Sub-D primitives come out the size asked for and facing out, and meshes
and polygon B-reps convert to the cages a modeller would have drawn."""

import math

import numpy as np
import pytest

from serpentine3d.core import geometry as g
from serpentine3d.core import subd_build as sb
from serpentine3d.core.mesh import MeshShape
from serpentine3d.core.subd import subd_to_display


def _closed(shape):
    return bool(np.all(shape.topology.cage.edge_nfaces == 2))


def _faces_out(shape):
    """The faces wind so as to enclose a positive volume, and the shading
    normals agree with that winding."""
    dm = subd_to_display(shape, level=2)
    P = np.asarray(dm.vertices, float)
    t = dm.triangles.astype(np.int64)
    a, b, c = P[t[:, 0]], P[t[:, 1]], P[t[:, 2]]
    signed = np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6
    wind = np.cross(b - a, c - a)
    shade = dm.normals[t[:, 0]] + dm.normals[t[:, 1]] + dm.normals[t[:, 2]]
    agree = np.einsum("ij,ij->i", wind, shade)
    return bool(signed > 0 and np.all(agree > 0))


def test_a_box_cage_is_the_box_picked_cut_as_asked():
    s = sb.box((1, 2, 3), (2, 3, 4), (2, 2, 2))
    assert len(s.vertices) == 26 and s.n_faces == 24
    assert _closed(s) and _faces_out(s)
    assert np.allclose(s.bbox(), ((1, 2, 3), (3, 5, 7)))
    assert all(len(f) == 4 for f in s.faces())


def test_a_box_drawn_downward_still_faces_out():
    s = sb.box((0, 0, 0), (2, 2, -3), (1, 1, 1))
    assert _faces_out(s)


def test_a_sphere_is_round_to_its_radius():
    s = sb.sphere((1, -2, 3), 5.0, divisions=2)
    assert _closed(s) and _faces_out(s)
    lim = s.limit_points(4)
    d = np.linalg.norm(lim - (1, -2, 3), axis=1)
    assert np.all(np.abs(d - 5) < 5 * 0.02)
    # the cage points themselves are dead on
    cage = s.limit_points(1)[: len(s.vertices)]
    assert np.allclose(np.linalg.norm(cage - (1, -2, 3), axis=1), 5,
                       atol=1e-6)


def test_a_cylinder_barrel_is_at_its_radius():
    s = sb.cylinder((0, 0, 0), 2.0, 6.0, around=8, vertical=3)
    assert _closed(s) and _faces_out(s)
    lim = s.limit_points(1)[: len(s.vertices)]
    side = lim[8:16]                           # a ring off the ends
    assert np.allclose(np.hypot(side[:, 0], side[:, 1]), 2.0, atol=1e-6)


def test_an_open_tube_has_creased_open_ends():
    s = sb.cylinder((0, 0, 0), 1.0, 2.0, caps=False)
    assert not _closed(s)
    assert s.n_faces == 8


def test_a_torus_is_fitted_to_both_radii():
    s = sb.torus((0, 0, 0), 5.0, 1.0, around=8, tube=6)
    assert _closed(s) and _faces_out(s)
    cage = s.limit_points(1)[: len(s.vertices)]
    flat = np.hypot(cage[:, 0], cage[:, 1])
    tube = np.hypot(flat - 5.0, cage[:, 2])
    assert np.allclose(tube, 1.0, atol=1e-6)


def test_a_plane_keeps_its_corners():
    s = sb.plane((0, 0, 0), (4, 2), (4, 2))
    lim = s.limit_points(2)
    for corner in ((0, 0, 0), (4, 0, 0), (4, 2, 0), (0, 2, 0)):
        assert np.min(np.linalg.norm(lim - corner, axis=1)) < 1e-12
    assert np.allclose(lim[:, 2], 0)


def test_a_cone_comes_to_a_point_and_closes():
    s = sb.cone((0, 0, 0), 2.0, 5.0)
    assert _closed(s) and _faces_out(s)


def test_a_triangulated_box_mesh_becomes_a_box_of_quads():
    b = g.make_box((0, 0, 0), 2, 2, 2)
    from serpentine3d.core.mesh import mesh_from_brep
    mesh = mesh_from_brep(b)
    s = sb.from_mesh(mesh)
    assert s.n_faces == 6 and all(len(f) == 4 for f in s.faces())
    assert _closed(s) and _faces_out(s)


def test_a_mesh_turned_inside_out_comes_back_out():
    b = g.make_box((0, 0, 0), 2, 2, 2)
    from serpentine3d.core.mesh import mesh_from_brep
    mesh = mesh_from_brep(b)
    flipped = MeshShape(mesh.vertices, mesh.triangles[:, ::-1])
    assert _faces_out(sb.from_mesh(flipped))


def test_a_mesh_with_one_triangle_flipped_is_made_to_agree():
    b = g.make_box((0, 0, 0), 2, 2, 2)
    from serpentine3d.core.mesh import mesh_from_brep
    mesh = mesh_from_brep(b)
    tris = mesh.triangles.copy()
    tris[3] = tris[3][::-1]
    s = sb.from_mesh(MeshShape(mesh.vertices, tris), quads=False)
    assert _closed(s) and _faces_out(s)


def test_a_box_brep_becomes_its_six_faces_exactly():
    s = sb.from_brep(g.make_box((0, 0, 0), 2, 3, 4))
    assert len(s.vertices) == 8 and s.n_faces == 6
    assert _closed(s) and _faces_out(s)


def test_an_extruded_l_becomes_its_polygons():
    l_shape = g.make_polyline([(0, 0, 0), (3, 0, 0), (3, 1, 0), (1, 1, 0),
                               (1, 3, 0), (0, 3, 0)], closed=True)
    solid = g.extrude(g.planar_face(l_shape), (0, 0, 1), 2.0)
    s = sb.from_brep(solid)
    sizes = sorted(len(f) for f in s.faces())
    assert sizes == [4] * 6 + [6, 6]
    assert _closed(s) and _faces_out(s)


def test_a_curved_brep_goes_the_mesh_way():
    s = sb.from_brep(g.make_cylinder((0, 0, 0), 1.0, 2.0, (0, 0, 1)))
    assert s.n_faces > 6
    assert _closed(s)
