"""A Sub-D in the scene: its own kind, moved, turned, mirrored, measured,
copied, saved and undone like any other object, and never turned into
something else on the way."""

import math

import numpy as np
import pytest

from serpentine3d.core import geometry as g
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.subd import INF, SubDShape
from serpentine3d.ui.object_chooser import kind_label


def _cube(creased=False):
    v = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
         (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
         (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    s = SubDShape(v, f)
    if creased:
        s = s.with_creases({e: INF for e in s.edge_keys()})
    return s


def test_it_is_its_own_kind():
    assert g.shape_kind(_cube()) == "subd"
    scene = Scene()
    obj = scene.add(_cube())
    assert obj.kind == "subd"
    assert kind_label("subd") == "SubD"


@pytest.mark.parametrize("op", [
    lambda s: g.translate(s, (1, 2, 3)),
    lambda s: g.rotate(s, (0, 0, 0), (0, 0, 1), 30),
    lambda s: g.scale(s, (0, 0, 0), 2.0),
    lambda s: g.scale(s, (0, 0, 0), 1.0, factors=(1, 2, 3)),
    lambda s: g.scale_along_axis(s, (0, 0, 0), (1, 1, 0), 2.0),
    lambda s: g.mirror(s, (0, 0, 0), (1, 0, 0)),
    lambda s: g.apply_matrix(s, np.diag([1, 1, 3, 1.0])),
    g.copy_shape,
])
def test_every_transform_keeps_it_a_subd_with_its_creases(op):
    cube = _cube().with_creases({(0, 1): 2.0})
    out = op(cube)
    assert isinstance(out, SubDShape)
    assert len(out.creases) == 1
    assert out.n_faces == 6


def test_a_mirror_image_still_faces_outward():
    from serpentine3d.core.subd import subd_to_display
    m = g.mirror(_cube(), (3, 0, 0), (1, 0, 0))
    dm = subd_to_display(m, level=2)
    centre = np.asarray(dm.vertices).mean(axis=0)
    out = np.einsum("ij,ij->i", dm.normals, dm.vertices - centre)
    assert np.all(out > 0)


def test_it_measures_as_its_smooth_surface():
    sharp = _cube(creased=True)
    assert math.isclose(g.surface_area(sharp), 24.0, rel_tol=1e-9)
    assert math.isclose(g.volume(sharp), 8.0, rel_tol=1e-9)
    smooth = _cube()
    # rounder than the cage, so smaller, but well past its inscribed ball
    assert 4 / 3 * math.pi * 0.5 ** 3 < g.volume(smooth) < 8.0
    assert g.surface_area(smooth) < 24.0
    lo, hi = g.extent_along(smooth, (1, 0, 0))
    assert -1 < lo < -0.5 and 0.5 < hi < 1


def test_its_bytes_bring_back_the_same_cage():
    cube = _cube().with_creases({(0, 1): 2.5, (2, 6): INF}).with_corners(
        {5: INF}).with_display("box")
    back = g.shape_from_bytes(g.shape_to_bytes(cube))
    assert isinstance(back, SubDShape)
    assert np.array_equal(back.vertices, cube.vertices)
    assert back.faces() == cube.faces()
    assert back.creases == cube.creases
    assert back.corners == cube.corners
    assert back.display == "box"


def test_a_serp_file_keeps_it_and_asks_for_a_reader_that_knows_it(tmp_path):
    import json
    import zipfile
    from serpentine3d.fileio import native
    scene = Scene()
    scene.add(_cube().with_creases({(0, 1): 1.5}), name="Cup")
    path = str(tmp_path / "subd.serp")
    native.save_scene(scene, path)
    with zipfile.ZipFile(path) as z:
        doc = json.loads(z.read("document.json"))
    assert doc["version"] >= 11
    back = Scene()
    native.load_scene(back, path)
    (obj,) = back.all()
    assert obj.kind == "subd" and obj.name == "Cup"
    assert obj.shape.creases == {(0, 1): 1.5}


def test_undo_brings_back_the_cage_it_had():
    scene = Scene()
    hist = History(scene)
    obj = scene.add(_cube())
    hist.checkpoint("move")
    scene.replace_shape(obj.id, g.translate(obj.shape, (5, 0, 0)))
    hist.undo()
    assert np.allclose(scene.get(obj.id).shape.vertices,
                       _cube().vertices)


def test_it_snaps_where_its_cage_lands_on_the_surface():
    from serpentine3d.core.snaps import _static_snap_points
    cube = _cube()
    pts = _static_snap_points(cube)
    ends = np.array([p for p, k in pts if k == "end"])
    mids = np.array([p for p, k in pts if k == "mid"])
    lim = cube.limit_points(2)
    assert len(ends) == 8 and len(mids) == 12
    assert np.allclose(np.sort(ends, axis=0), np.sort(lim[:8], axis=0))
    # an edge's middle on the surface, not on the cage
    assert np.allclose(np.sort(mids, axis=0), np.sort(lim[8:20], axis=0))
    # drawn as its cage, it snaps to the cage
    box = _static_snap_points(cube.with_display("box"))
    ends = np.array([p for p, k in box if k == "end"])
    assert np.allclose(np.sort(ends, axis=0), np.sort(cube.vertices, axis=0))
    mids = np.array([p for p, k in box if k == "mid"])
    assert any(np.allclose(m, (1, 1, 0)) for m in mids)
