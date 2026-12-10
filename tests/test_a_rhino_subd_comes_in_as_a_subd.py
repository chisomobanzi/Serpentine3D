"""A Sub-D in a .3dm comes in as a Sub-D: its control net, creases and
corners, so it can go on being edited. It used to be dropped without a
word (#75). Its smooth surface is Rhino's: the limit point of every cage
vertex lands where Rhino says it does."""

import json
import os

import numpy as np
import pytest

rhino3dm = pytest.importorskip("rhino3dm")

from serpentine3d.core.subd import SubDShape                 # noqa: E402
from serpentine3d.fileio import rhino                         # noqa: E402

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures",
                       "rhino_subd.json")


def _fixture():
    with open(FIXTURE, encoding="utf-8") as f:
        doc = json.load(f)
    return (rhino3dm.CommonObject.Decode(doc["encoded"]),
            np.asarray(doc["surface_points"], float))


def _file(tmp_path, units=None, hidden=False):
    subd, _ = _fixture()
    model = rhino3dm.File3dm()
    if units is not None:
        model.Settings.ModelUnitSystem = units
    attrs = rhino3dm.ObjectAttributes()
    attrs.Name = "Blob"
    attrs.Visible = not hidden
    model.Objects.Add(subd, attrs)
    path = str(tmp_path / "subd.3dm")
    model.Write(path, 8)
    return path


def test_the_cage_comes_across_and_lands_where_rhino_puts_it():
    subd, rhino_limit = _fixture()
    shape = rhino.r3_subd_to_shape(subd)
    assert isinstance(shape, SubDShape)
    assert len(shape.vertices) == 26 and shape.n_faces == 24
    assert shape.is_closed
    ours = shape.limit_points(1)[: len(shape.vertices)]
    assert np.abs(ours - rhino_limit).max() < 1e-9


def test_importing_the_file_gives_a_subd_object(tmp_path):
    items = rhino.import_3dm(_file(tmp_path))
    (name, shape, _attrs), = items
    assert name == "Blob"
    assert isinstance(shape, SubDShape)


def test_a_hidden_one_waits_as_a_subd(tmp_path):
    from serpentine3d.core.scene import Scene
    items = rhino.import_3dm(_file(tmp_path, hidden=True))
    scene = Scene()
    (name, shape, attrs), = items
    obj = scene.add(shape, name=name)
    assert obj.kind == "subd"
    assert isinstance(obj.shape, SubDShape)


def test_an_inch_file_comes_in_at_its_real_size(tmp_path):
    subd, _ = _fixture()
    mm = rhino.r3_subd_to_shape(subd)
    items = rhino.import_3dm(_file(tmp_path, rhino3dm.UnitSystem.Inches),
                             units="mm")
    (_n, shape, _a), = items
    lo, hi = shape.bbox()
    mlo, mhi = mm.bbox()
    assert np.allclose(np.subtract(hi, lo), np.subtract(mhi, mlo) * 25.4)
