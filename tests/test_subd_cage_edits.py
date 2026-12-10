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
