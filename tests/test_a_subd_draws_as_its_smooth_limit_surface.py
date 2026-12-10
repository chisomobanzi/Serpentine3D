"""What the viewport is handed for a Sub-D: its limit surface, shaded with
the surface's own normals, the images of its cage edges drawn on it, and
every triangle and line segment traceable to the cage face or edge it
came from (which is what Ctrl+Shift picking reads)."""

import numpy as np

from serpentine3d.core.subd import INF, SubDShape, subd_to_display
from serpentine3d.core.tessellate import tessellate


def _cube():
    v = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
         (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
         (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return SubDShape(v, f)


def test_tessellate_hands_the_viewport_the_limit_surface():
    cube = _cube()
    dm = tessellate(cube)
    L = cube.display_level()
    assert len(dm.triangles) == 2 * 24 * 4 ** (L - 1)
    assert np.all(np.abs(dm.vertices) <= 1 + 1e-9)
    # every triangle comes from a cage face, each face its equal share
    assert np.bincount(dm.face_of_triangle).tolist() == \
        [2 * 4 * 4 ** (L - 1)] * 6


def test_the_cage_edges_are_drawn_where_they_land_on_the_surface():
    cube = _cube()
    L = 3
    dm = subd_to_display(cube, level=L)
    assert len(dm.edge_segments) == 12 * 2 ** L
    assert np.bincount(dm.edge_of_segment).tolist() == [2 ** L] * 12
    # the image of an edge runs between its two cage vertices' limits
    lim = cube.limit_points(L)
    e = cube.edge_index((2, 6))
    pts = dm.edge_segments[dm.edge_of_segment == e].reshape(-1, 3)
    for v in (2, 6):
        assert np.min(np.linalg.norm(pts - lim[v], axis=1)) < 1e-6


def test_a_smooth_cube_shades_smoothly_and_outward():
    dm = subd_to_display(_cube(), level=3)
    n = np.asarray(dm.normals, float)
    assert np.allclose(np.linalg.norm(n, axis=1), 1, atol=1e-5)
    # outward everywhere on something convex round the origin
    assert np.all(np.einsum("ij,ij->i", n, dm.vertices) > 0)
    # one normal per point: nothing on a smooth surface is split
    assert len(dm.vertices) == len(np.unique(
        np.round(dm.vertices, 9), axis=0))


def test_the_normals_are_the_limit_surfaces_own():
    # however coarse the drawing, a smooth vertex's normal is the exact
    # limit normal: compare a coarse drawing with a much finer one
    cube = _cube()
    coarse = subd_to_display(cube, level=2)
    fine = subd_to_display(cube, level=5)
    for p, n in zip(coarse.vertices, coarse.normals):
        d = np.linalg.norm(fine.vertices - p, axis=1)
        i = int(np.argmin(d))
        assert d[i] < 1e-9
        assert np.dot(n, fine.normals[i]) > np.cos(np.radians(0.05))


def test_a_hard_crease_splits_the_shading():
    cube = _cube()
    sharp = cube.with_creases({e: INF for e in cube.edge_keys()})
    dm = subd_to_display(sharp, level=2)
    n = np.asarray(dm.normals, float)
    # every face of a cube creased all round is flat, and shades flat
    axis = np.abs(n).max(axis=1)
    assert np.allclose(axis, 1, atol=1e-6)
    # so the corners and edges carry one normal per face they touch
    assert len(dm.vertices) > len(np.unique(np.round(dm.vertices, 9),
                                            axis=0))


def test_box_mode_draws_the_cage_itself():
    cube = _cube().with_display("box")
    dm = tessellate(cube)
    assert len(dm.triangles) == 12
    assert len(dm.edge_segments) == 12
    assert sorted(dm.edge_of_segment.tolist()) == list(range(12))
    assert np.bincount(dm.face_of_triangle).tolist() == [2] * 6
    assert np.allclose(np.abs(dm.vertices), 1)
