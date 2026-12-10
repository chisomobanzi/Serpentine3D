"""Editing a Sub-D's cage: each edit gives a new cage that is still a
sound polygon mesh, faces still facing out, creases kept on the edges
that survive it."""

import numpy as np
import pytest

from serpentine3d.core import geometry as g
from serpentine3d.core import subd_build as sb
from serpentine3d.core import subd_edit as se
from serpentine3d.core.subd import INF


def _box(n=2):
    return sb.box((-2, -2, -2), (4, 4, 4), (n, n, n))


def _faces_where(shape, pred):
    P = shape.vertices
    return [i for i, f in enumerate(shape.faces()) if pred(P[list(f)])]


def _consistent(shape):
    """Every edge walked once each way (or once, on an open edge)."""
    seen = {}
    for f in shape.faces():
        for a, b in zip(f, f[1:] + f[:1]):
            if (a, b) in seen:
                return False
            seen[(a, b)] = True
    return True


def test_deleting_faces_opens_the_cage_and_drops_lonely_vertices():
    box = _box(1)
    top = _faces_where(box, lambda p: np.all(p[:, 2] > 1.9))
    out = se.delete_faces(box, top)
    assert out.n_faces == 5
    assert len(out.vertices) == 8
    assert not out.is_closed and _consistent(out)
    # all faces gone: nothing left
    with pytest.raises(ValueError):
        se.delete_faces(box, range(6))


def test_deleting_a_vertex_deletes_the_faces_round_it():
    box = _box(2)
    centre_top = int(np.argmin(np.linalg.norm(box.vertices - (0, 0, 2),
                                              axis=1)))
    out = se.delete_vertices(box, [centre_top])
    assert out.n_faces == 24 - 4
    assert len(out.vertices) == 25


def test_creases_survive_an_edit_on_the_edges_that_survive():
    box = _box(1)
    keys = box.edge_keys()
    creased = box.with_creases({k: INF for k in keys})
    top = _faces_where(creased, lambda p: np.all(p[:, 2] > 1.9))
    out = se.delete_faces(creased, top)
    # every surviving edge keeps its crease
    assert len(out.creases) == out.n_edges


def test_points_on_reads_and_moves_the_cage():
    box = _box(1)
    pts = g.get_control_points(box)
    assert np.allclose(pts, box.vertices)
    moved = g.move_control_point(box, 3, (9, 9, 9))
    assert np.allclose(moved.vertices[3], (9, 9, 9))
    assert moved.topology is box.topology
    fewer = g.delete_control_points(box, [3])
    assert fewer.n_faces == 3


def _signed_volume(shape):
    from serpentine3d.core.subd import subd_to_display
    dm = subd_to_display(shape, level=2)
    P = np.asarray(dm.vertices, float)
    t = dm.triangles.astype(np.int64)
    return np.einsum("ij,ij->i", P[t[:, 0]],
                     np.cross(P[t[:, 1]], P[t[:, 2]])).sum() / 6


def _top(shape, z=2):
    return _faces_where(shape, lambda p: np.all(np.abs(p[:, 2] - z) < 1e-9))


# -- extrude -----------------------------------------------------------------

def test_extruding_a_face_lifts_it_and_walls_it_in():
    box = _box(2)
    top = _top(box)[0]
    out = se.extrude_faces(box, [top], offset=(0, 0, 3))
    assert out.n_faces == 24 + 4
    assert out.is_closed and _consistent(out)
    # the face keeps its number and is where it was put
    assert np.allclose(out.vertices[list(out.face(top)), 2], 5)
    assert _signed_volume(out) > _signed_volume(box)


def test_extruding_neighbouring_faces_moves_them_as_one_region():
    box = _box(2)
    tops = _top(box)
    out = se.extrude_faces(box, tops, distance=2.0)
    # one wall all round the four of them, none between them
    assert out.n_faces == 24 + 8
    assert out.is_closed and _consistent(out)
    for f in tops:
        assert np.allclose(out.vertices[list(out.face(f)), 2], 4)


def test_extruding_an_open_edge_grows_the_sheet():
    sheet = sb.plane((0, 0, 0), (2, 2), (2, 2))
    keys = sheet.edge_keys()
    P = sheet.vertices
    edge = next(i for i, (a, b) in enumerate(keys)
                if P[a][1] == 0 and P[b][1] == 0)
    out = se.extrude_edges(sheet, [edge], offset=(0, -1, 0))
    assert out.n_faces == 5 and _consistent(out)


# -- edge loops --------------------------------------------------------------

def test_insert_edge_runs_a_loop_round_the_ring_of_quads():
    box = _box(1)
    # an edge running along x: its ring goes round the box through y, z
    keys = box.edge_keys()
    P = box.vertices
    e = next(i for i, (a, b) in enumerate(keys)
             if abs(P[a][0] - P[b][0]) > 1)
    out = se.insert_edge_ring(box, e, 0.5)
    assert out.n_faces == 6 + 4
    assert len(out.vertices) == 8 + 4
    assert out.is_closed and _consistent(out)
    new = out.vertices[8:]
    assert np.allclose(new[:, 0], 0.0)          # half way along x


def test_an_edge_loop_stops_at_a_polygon_that_is_not_a_quad():
    from serpentine3d.core.subd import SubDShape
    # two quads in a row, and a triangle on the far end of the second
    pts = [(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0), (1, 1, 0), (2, 1, 0),
           (3, 0.5, 0)]
    s = SubDShape(pts, [(0, 1, 4, 3), (1, 2, 5, 4), (5, 2, 6)])
    out = se.insert_edge_ring(s, s.edge_keys().index((1, 4)), 0.5)
    assert _consistent(out)
    # both quads cut in two, and the triangle took the cut into its outline
    assert sorted(len(f) for f in out.faces()) == [4, 4, 4, 4, 4]
    # the edge itself and the two across from it, one cut each
    assert len(out.vertices) == 7 + 3


# -- merge, dissolve, delete -------------------------------------------------

def test_merging_faces_makes_one_polygon_of_them():
    box = _box(2)
    tops = _top(box)
    out = se.merge_faces(box, tops)
    assert out.n_faces == 24 - 3
    assert sorted(len(f) for f in out.faces())[-1] == 8
    assert out.is_closed and _consistent(out)


def test_dissolving_an_edge_merges_the_faces_either_side():
    box = _box(2)
    keys = box.edge_keys()
    tops = _top(box)
    inner = [i for i, k in enumerate(keys)
             if set(k) <= set(box.face(tops[0])) | set(box.face(tops[1]))
             and sum(set(k) <= set(box.face(t)) for t in tops[:2]) == 2]
    out = se.dissolve_edges(box, inner[:1])
    assert out.n_faces == 23 and _consistent(out)


# -- bridge, fill ------------------------------------------------------------

def test_bridging_two_faces_makes_a_handle():
    cyl = sb.cylinder((0, 0, 0), 2.0, 6.0, around=8, vertical=4,
                      caps=True)
    P = cyl.vertices
    quads = [i for i, f in enumerate(cyl.faces()) if len(f) == 4]
    mid = {i: P[list(cyl.face(i))].mean(axis=0) for i in quads}
    # the column of side faces facing the most +x
    far = max(mid[i][0] for i in quads)
    side = [i for i in quads if mid[i][0] > far - 1e-9]
    lo = min(side, key=lambda i: P[list(cyl.face(i)), 2].mean())
    hi = max(side, key=lambda i: P[list(cyl.face(i)), 2].mean())
    out = se.bridge_faces(cyl, lo, hi, segments=4)
    assert out.is_closed and _consistent(out)
    assert out.n_faces == cyl.n_faces - 2 + 4 * 4
    # it reaches out from the body, as a handle does
    assert out.vertices[:, 0].max() > 3.0
    # one object with a hole through it: genus one, Euler characteristic 0
    assert len(out.vertices) - out.n_edges + out.n_faces == 0


def test_fill_closes_a_hole():
    box = _box(1)
    top = _top(box)
    opened = se.delete_faces(box, top)
    keys = opened.edge_keys()
    boundary = [i for i in range(opened.n_edges)
                if opened.topology.cage.edge_nfaces[i] == 1]
    out = se.fill_hole(opened, boundary[0])
    assert out.is_closed and _consistent(out)
    assert out.n_faces == 6


# -- mirror, subdivide, inset ------------------------------------------------

def test_reflect_mirrors_a_half_and_welds_it_on_the_plane():
    half = sb.box((0, -1, -1), (2, 2, 2), (1, 1, 1))
    # the face on x = 0 is where the other half joins, so it goes
    on_plane = _faces_where(half, lambda p: np.all(np.abs(p[:, 0]) < 1e-9))
    half = se.delete_faces(half, on_plane)
    whole = se.reflect(half, (0, 0, 0), (1, 0, 0))
    assert whole.is_closed and _consistent(whole)
    assert whole.n_faces == 10 and len(whole.vertices) == 12
    lim = whole.limit_points(3)
    assert np.isclose(lim[:, 0].min(), -lim[:, 0].max())


def test_subdividing_keeps_the_surface_exactly():
    box = _box(1).with_creases({(0, 1): 2.0})
    finer = se.subdivide(box)
    assert finer.n_faces == 24
    a = box.limit_points(3)
    b = finer.limit_points(2)
    # every limit point of the finer cage is one of the original's
    for p in b[:: 7]:
        assert np.min(np.linalg.norm(a - p, axis=1)) < 1e-9


def test_inset_puts_a_smaller_face_inside_each_held_face():
    box = _box(1)
    top = _top(box)[0]
    out = se.inset_faces(box, [top], 0.25)
    assert out.n_faces == 6 + 4
    assert out.is_closed and _consistent(out)
    inner = out.vertices[list(out.face(top))]
    assert np.allclose(np.abs(inner[:, :2]), 1.5)


def test_offset_gives_an_open_cage_a_wall_with_a_rim():
    box = _box(1)
    cup = se.delete_faces(box, _top(box))
    solid = se.offset(cup, 0.25, solid=True)
    assert solid.is_closed and _consistent(solid)
    assert solid.n_faces == 5 + 5 + 4
    assert len(solid.vertices) == 16
    # the inner wall is inside the outer one: each inner vertex nearer the
    # middle than the outer one it was moved from
    outer = np.linalg.norm(cup.vertices, axis=1)
    inner = np.linalg.norm(solid.vertices[8:], axis=1)
    assert np.all(inner < outer - 0.1)
    assert _signed_volume(solid) > 0
    # not solid: just the surface moved along its normals
    skin = se.offset(cup, 0.25, solid=False)
    assert skin.n_faces == 5 and not skin.is_closed


def test_joining_two_halves_welds_them_where_they_meet():
    a = sb.box((0, -1, -1), (2, 2, 2), (1, 1, 1))
    b = sb.box((-2, -1, -1), (2, 2, 2), (1, 1, 1))
    on = lambda s: _faces_where(s, lambda p: np.all(np.abs(p[:, 0]) < 1e-9))
    a = se.delete_faces(a, on(a))
    b = se.delete_faces(b, on(b))
    whole = se.join([a, b])
    assert whole.is_closed and _consistent(whole)
    assert len(whole.vertices) == 12 and whole.n_faces == 10
    # apart, they are one cage with two pieces
    far = se.join([a, b.translated((-5, 0, 0))])
    assert far.n_faces == 10 and len(far.vertices) == 16


def test_a_bridge_between_faces_on_one_side_stays_a_round_tube():
    # two faces looking the same way, one above the other: the handle
    # loops out and back, and its cross-section must not flatten half way
    cyl = sb.cylinder((0, 0, 0), 3.0, 8.0, around=8, vertical=5)
    P = cyl.vertices
    quads = [i for i, f in enumerate(cyl.faces()) if len(f) == 4]
    mid = {i: P[list(cyl.face(i))].mean(axis=0) for i in quads}
    ang = {i: np.arctan2(mid[i][1], mid[i][0]) for i in quads}
    col = sorted((i for i in quads if abs(ang[i] - np.pi / 8) < 1e-6),
                 key=lambda i: mid[i][2])
    a, b = col[1], col[3]
    width = np.ptp(P[list(cyl.face(a))], axis=0).max()
    out = se.bridge_faces(cyl, a, b, segments=6)
    new = out.vertices[len(cyl.vertices):]
    rings = new.reshape(-1, 4, 3)
    for ring in rings:
        sides = np.linalg.norm(ring - np.roll(ring, 1, axis=0), axis=1)
        # every ring keeps roughly the size of the faces it joins
        assert sides.min() > 0.4 * width
    # and it loops well out, about half the gap between the faces
    gap = np.linalg.norm(mid[b] - mid[a])
    reach = np.max(new @ np.array([np.cos(np.pi / 8), np.sin(np.pi / 8), 0]))
    assert reach - 3.0 > 0.35 * gap


# -- bevel -------------------------------------------------------------------

def _edges_where(shape, pred):
    P = shape.vertices
    return [i for i, (a, b) in enumerate(shape.edge_keys())
            if pred(P[a], P[b])]


def _euler(shape):
    return len(shape.vertices) - shape.n_edges + shape.n_faces


def test_bevelling_one_box_edge_cuts_a_strip_and_trims_its_ends():
    box = _box(1)
    # the edge along x at y = z = 2
    (e,) = _edges_where(box, lambda p, q: p[1] == q[1] == 2 and
                        p[2] == q[2] == 2)
    out = se.bevel_edges(box, [e], 0.5)
    assert out.is_closed and _consistent(out) and _euler(out) == 2
    assert out.n_faces == 7 and len(out.vertices) == 10
    # the end faces lost their corner and gained the strip's two ends
    assert sorted(len(f) for f in out.faces()) == [4, 4, 4, 4, 4, 5, 5]
    # nothing is left where the edge was
    assert not np.any(np.all(np.isclose(out.vertices[:, 1:], 2), axis=1))
    # the cage lost the chamfer's worth; the smooth surface, now held in
    # by more cage at that corner, turns it more tightly instead
    cage_volume = lambda s: _signed_volume(s.with_display("box"))
    assert np.isclose(cage_volume(box) - cage_volume(out),
                      0.5 * 0.5 * 0.5 * 4)
    assert _signed_volume(out) > _signed_volume(box)


def test_bevelling_every_box_edge_chamfers_the_cube():
    box = _box(1)
    out = se.bevel_edges(box, range(box.n_edges), 0.5)
    assert out.is_closed and _consistent(out) and _euler(out) == 2
    # six faces, twelve strips, eight corner triangles
    assert out.n_faces == 26 and len(out.vertices) == 24
    assert sorted(len(f) for f in out.faces()).count(3) == 8


def test_two_bevelled_edges_meet_at_a_mitre():
    box = _box(1)
    a = _edges_where(box, lambda p, q: p[1] == q[1] == 2 and p[2] == q[2] == 2)
    b = _edges_where(box, lambda p, q: p[0] == q[0] == 2 and p[2] == q[2] == 2)
    out = se.bevel_edges(box, a + b, 0.5)
    assert out.is_closed and _consistent(out) and _euler(out) == 2


def test_a_loop_of_edges_bevels_into_a_band():
    box = _box(2)
    loop = _edges_where(box, lambda p, q: abs(p[2]) < 1e-9 and
                        abs(q[2]) < 1e-9)
    assert len(loop) == 8
    out = se.bevel_edges(box, loop, 0.4)
    assert out.is_closed and _consistent(out) and _euler(out) == 2
    assert out.n_faces == 24 + 8


def test_an_edge_ending_inside_a_grid_closes_with_a_triangle():
    box = _box(2)
    # a top edge from the middle of the top face to the middle of a side
    top_mid = int(np.argmin(np.linalg.norm(box.vertices - (0, 0, 2),
                                           axis=1)))
    (e,) = [i for i, (p, q) in enumerate(box.edge_keys())
            if top_mid in (p, q) and np.allclose(
                box.vertices[q if p == top_mid else p], (2, 0, 2))]
    out = se.bevel_edges(box, [e], 0.3)
    assert out.is_closed and _consistent(out) and _euler(out) == 2


def test_a_bevel_wider_than_its_edges_is_held_back():
    box = _box(1)
    out = se.bevel_edges(box, range(box.n_edges), 10.0)
    # still a sound cage: the width was kept under half of every edge
    assert out.is_closed and _consistent(out)
    assert np.all(np.abs(out.vertices) <= 2 + 1e-9)


def test_a_bevel_reaching_an_open_edge_leaves_the_sheet_open():
    sheet = sb.plane((0, 0, 0), (4, 4), (4, 4))
    P = sheet.vertices
    # the line of edges across the middle at y = 2, border to border
    across = _edges_where(sheet, lambda p, q: p[1] == q[1] == 2)
    out = se.bevel_edges(sheet, across, 0.3)
    assert _consistent(out) and not out.is_closed
    c = out.topology.cage
    rim = [tuple(e) for e, n in zip(c.edges.tolist(), c.edge_nfaces) if n == 1]
    from serpentine3d.core.subd_edit import _loops
    # still one open border all the way round, and no face over it
    halves = []
    for f in out.faces():
        for a, b in zip(f, f[1:] + f[:1]):
            if (min(a, b), max(a, b)) in rim:
                halves.append((b, a))
    assert len(_loops(halves)) == 1
    assert out.n_faces == 16 + 4


def test_a_bridge_between_faces_of_different_sizes_stays_round():
    # a vase: rings wider and spaced unevenly going up, so the two faces
    # a handle joins differ in size and shape (#241 review: the corner
    # pairing by raw distance twisted this one into a flat blade)
    cyl = sb.cylinder((0, 0, 0), 2.0, 8.0, around=8, vertical=4)
    P = cyl.vertices.copy()
    heights = {0.0: 0.0, 2.0: 1.2, 4.0: 3.5, 6.0: 6.5, 8.0: 9.0}
    for v in range(len(P)):
        z = round(P[v, 2], 6)
        grow = 1.0 + 0.18 * heights[z]
        P[v, :2] *= grow
        P[v, 2] = heights[z]
    vase = cyl.with_vertices(P)
    quads = [i for i, f in enumerate(vase.faces()) if len(f) == 4]
    mid = {i: P[list(vase.face(i))].mean(axis=0) for i in quads}
    ang = {i: np.arctan2(mid[i][1], mid[i][0]) for i in quads}
    col = sorted((i for i in quads if abs(ang[i] - np.pi / 8) < 1e-6),
                 key=lambda i: mid[i][2])
    a, b = col[0], col[2]
    small = min(np.ptp(P[list(vase.face(f))], axis=0).max() for f in (a, b))
    out = se.bridge_faces(vase, a, b, segments=4)
    new = out.vertices[len(vase.vertices):].reshape(-1, 4, 3)
    for ring in new:
        sides = np.linalg.norm(ring - np.roll(ring, 1, axis=0), axis=1)
        assert sides.min() > 0.5 * small


def test_a_bridge_on_a_jug_follows_its_two_faces_without_a_twist():
    # the rings of a jug's back (heights and radii from the trailer's jug,
    # which found this): a wide belly face low down, a narrow neck face
    # high up. Pairing their corners by raw distance gave a half twist that
    # pinched the handle to a blade (#241 review).
    cyl = sb.cylinder((0, 0, 0), 1.0, 3.0, around=8, vertical=3)
    rings = {0.0: (0.0, 62.1), 1.0: (70.0, 77.6), 2.0: (140.0, 38.8),
             3.0: (185.0, 50.4)}
    P = cyl.vertices.copy()
    for v in range(len(P)):
        z, r = rings[round(P[v, 2], 6)]
        a = np.arctan2(P[v, 1], P[v, 0])
        P[v] = (r * np.cos(a), r * np.sin(a), z)
    jug = cyl.with_vertices(P)
    quads = [i for i, f in enumerate(jug.faces()) if len(f) == 4]
    mid = {i: P[list(jug.face(i))].mean(axis=0) for i in quads}
    col = sorted((i for i in quads
                  if abs(np.arctan2(mid[i][1], mid[i][0]) - np.pi / 8)
                  < 1e-6), key=lambda i: mid[i][2])
    a, b = col[0], col[2]

    def sides(q):
        return np.sort(np.linalg.norm(q - np.roll(q, 1, axis=0), axis=1))
    ends = np.stack([sides(P[list(jug.face(f))]) for f in (a, b)])
    lo, hi = ends.min(axis=0), ends.max(axis=0)
    out = se.bridge_faces(jug, a, b, segments=4)
    for ring in out.vertices[len(P):].reshape(-1, 4, 3):
        s = sides(ring)
        assert np.all(s > 0.8 * lo) and np.all(s < 1.25 * hi), s
