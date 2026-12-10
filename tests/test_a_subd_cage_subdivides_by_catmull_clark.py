"""A Sub-D object is a polygon cage whose smooth surface is the limit of
Catmull-Clark subdivision: the rules every other part of Sub-D stands on."""

import math

import numpy as np
import pytest

from serpentine3d.core.subd import SubDShape, INF


def _cube(size=2.0):
    h = size / 2
    v = [(-h, -h, -h), (h, -h, -h), (h, h, -h), (-h, h, -h),
         (-h, -h, h), (h, -h, h), (h, h, h), (-h, h, h)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
         (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return SubDShape(v, f)


def _grid(n=6, z=None):
    """An n x n open sheet of quads, z per vertex if given."""
    verts = []
    for j in range(n + 1):
        for i in range(n + 1):
            verts.append((float(i), float(j),
                          0.0 if z is None else z[j][i]))
    faces = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            faces.append((a, a + 1, a + n + 2, a + n + 1))
    return SubDShape(verts, faces)


def test_one_step_of_a_cube_counts_as_catmull_clark_says():
    lv = _cube().refined(1)
    assert lv.n_verts == 8 + 12 + 6
    assert lv.n_faces == 24
    assert lv.n_edges == 48


def test_one_step_puts_the_points_where_the_rules_put_them():
    cube = _cube()
    pts = cube.refined(1).positions
    # a cage vertex keeps its index: (1,1,1) moves to 5/9 of the way out
    assert np.allclose(pts[6], (5 / 9, 5 / 9, 5 / 9))
    # face points average their face: the +x face's lands at (1,0,0)
    assert any(np.allclose(p, (1, 0, 0)) for p in pts)
    # a smooth edge point averages its ends with the two face points
    assert any(np.allclose(p, (0.75, 0.75, 0)) for p in pts)


def test_a_smooth_cube_limits_inside_its_cage_and_stays_symmetric():
    lim = _cube().limit_points(3)
    assert np.all(np.abs(lim) <= 1 + 1e-12)
    # the cube corner goes in the same way on every axis
    assert np.allclose(lim[6], -lim[0])
    assert np.isclose(lim[6][0], lim[6][1]) and np.isclose(lim[6][1],
                                                          lim[6][2])
    # rounder than the cage, but nowhere near a point
    assert 0.3 < lim[6][0] < 0.7


def test_the_limit_of_a_regular_vertex_is_the_bicubic_b_spline():
    rng = np.random.default_rng(4)
    z = rng.normal(size=(7, 7)).tolist()
    sheet = _grid(6, z)
    lim = sheet.limit_points(1)
    zz = np.asarray(z)
    # vertex (3,3) is interior and regular: [1 4 1] x [1 4 1] / 36
    w = np.outer([1, 4, 1], [1, 4, 1]) / 36.0
    expect = float((zz[2:5, 2:5] * w).sum())
    assert math.isclose(lim[3 * 7 + 3][2], expect, abs_tol=1e-12)
    # and it is the same answer however finely it was subdivided first
    assert np.allclose(sheet.limit_points(1)[: 49],
                       sheet.limit_points(3)[: 49])


def test_an_open_sheet_keeps_its_corners_and_curves_its_boundary():
    rng = np.random.default_rng(1)
    z = rng.normal(size=(5, 5)).tolist()
    sheet = _grid(4, z)
    lim = sheet.limit_points(2)
    cage = np.asarray(sheet.vertices)
    for corner in (0, 4, 20, 24):
        assert np.allclose(lim[corner], cage[corner])
    # a boundary vertex limits to the cubic B-spline of the boundary
    b = (cage[1] + 4 * cage[2] + cage[3]) / 6
    assert np.allclose(lim[2], b)


def test_a_cube_creased_everywhere_is_its_own_cage():
    cube = _cube()
    sharp = cube.with_creases({e: INF for e in cube.edge_keys()})
    lim = sharp.limit_points(3)
    assert np.allclose(np.abs(lim).max(axis=1), 1.0)
    assert np.allclose(lim[: 8], np.asarray(cube.vertices))


def test_a_harder_crease_pulls_the_surface_further_toward_the_cage():
    cube = _cube()
    # the four vertical edges through x, y = +-1
    edges = [(0, 4), (1, 5), (2, 6), (3, 7)]
    reaches = []
    for s in (0.0, 0.5, 1.0, 2.0, INF):
        shape = cube.with_creases({e: s for e in edges})
        lv = shape.refined(4)
        # the edge's own midpoint, followed down the levels
        mid = shape.limit_points(4)[lv.edge_midpoint_index((2, 6))]
        reaches.append(mid[0] + mid[1])
    assert all(b > a + 1e-6 for a, b in zip(reaches, reaches[1:]))
    # a crease's ends are darts, which round off like the rest, so even an
    # infinitely sharp one bows in; pinned at both ends it is straight
    assert reaches[-1] < 2.0 - 0.1
    pinned = cube.with_creases({e: INF for e in edges}).with_corners(
        {2: INF, 6: INF})
    mid = pinned.limit_points(4)[pinned.refined(4).edge_midpoint_index(
        (2, 6))]
    assert np.allclose(mid, (1, 1, 0))


def test_any_polygon_becomes_quads_after_one_step():
    # a pentagonal prism: two pentagons and five quads
    ring = [(math.cos(a), math.sin(a)) for a in
            np.linspace(0, 2 * math.pi, 6)[:-1]]
    verts = [(x, y, 0.0) for x, y in ring] + [(x, y, 1.0) for x, y in ring]
    faces = [tuple(range(4, -1, -1)), tuple(range(5, 10))]
    faces += [(i, (i + 1) % 5, (i + 1) % 5 + 5, i + 5) for i in range(5)]
    lv = SubDShape(verts, faces).refined(1)
    assert lv.n_faces == 5 + 5 + 5 * 4
    assert all(len(f) == 4 for f in lv.faces())


def test_triangles_subdivide_too():
    tet = SubDShape([(1, 1, 1), (-1, -1, 1), (-1, 1, -1), (1, -1, -1)],
                    [(0, 1, 2), (0, 3, 1), (0, 2, 3), (1, 3, 2)])
    lim = tet.limit_points(3)
    assert np.all(np.isfinite(lim))
    assert np.all(np.linalg.norm(lim, axis=1) < math.sqrt(3))


def test_moving_it_moves_its_limit_and_shares_the_cage_topology():
    cube = _cube()
    m = np.eye(4)
    m[:3, :3] = [[0, -2, 0], [1, 0, 0], [0, 0, 3]]
    m[:3, 3] = (5, -1, 2)
    moved = cube.transformed(m)
    assert moved.topology is cube.topology
    want = cube.limit_points(3) @ m[:3, :3].T + m[:3, 3]
    assert np.allclose(moved.limit_points(3), want)


def test_a_cage_must_be_polygons():
    with pytest.raises(ValueError):
        SubDShape([(0, 0, 0), (1, 0, 0)], [(0, 1)])
    with pytest.raises(ValueError):
        SubDShape([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 5)])


@pytest.mark.parametrize("level", [1, 2, 3])
def test_every_subdivided_edge_and_face_knows_its_cage_edge_and_face(level):
    # a cube with one five-sided face, so not everything is a quad
    shape = SubDShape(
        [(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0), (0, 0, 2), (2, 0, 2),
         (2, 2, 2), (0, 2, 2), (1, 0, 2.5)],
        [(0, 3, 2, 1), (4, 8, 5, 6, 7), (0, 1, 5, 8, 4),
         (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    lv = shape.refined(level).topo
    cage = shape.topology.cage
    for e, (a, b) in enumerate(cage.edges.tolist()):
        mine = lv.edges[lv.edge_origin == e]
        assert len(mine) == 2 ** level
        # they chain from one end of the cage edge to the other
        ends, counts = np.unique(mine, return_counts=True)
        assert set(ends[counts == 1].tolist()) == {a, b}
        assert np.all(counts[~np.isin(ends, [a, b])] == 2)
    for f in range(cage.n_faces):
        assert (lv.face_origin == f).sum() == cage.sizes[f] * 4 ** (level - 1)
    # and nothing else claims a cage edge
    assert (lv.edge_origin >= 0).sum() == cage.n_edges * 2 ** level


def test_its_box_is_the_cages_and_asking_subdivides_nothing():
    cube = _cube()
    assert cube.bbox() == ((-1, -1, -1), (1, 1, 1))
    assert len(cube.topology.levels) == 1
