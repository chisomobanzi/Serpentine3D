"""A Sub-D goes out to Rhino as a Sub-D: the same cage, creases and
corners, as a real rhino3dm SubD that a .3dm carries (#75).

rhino3dm has no way to build a SubD, only to decode one from the bytes
its Encode() writes, so the writer makes those bytes itself. These tests
hold it to three things: the bytes are openNURBS's own (a real Encode is
rebuilt byte for byte, and openNURBS's own tag and coefficient update
leaves ours as they are); what comes back reads as the shape that went
out; and Rhino's surface is ours, limit point for limit point.
"""

import base64
import json
import math
import os
import struct

import numpy as np
import pytest

rhino3dm = pytest.importorskip("rhino3dm")

from serpentine3d.core.subd import INF, SubDShape             # noqa: E402
from serpentine3d.fileio import rhino                          # noqa: E402
from serpentine3d.fileio import rhino_subd_archive as archive  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures",
                       "rhino_subd.json")


# -- cages -------------------------------------------------------------------

def _cube():
    v = [(x, y, z) for z in (0, 1) for y in (0, 1) for x in (0, 1)]
    f = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4),
         (1, 3, 7, 5), (3, 2, 6, 7), (2, 0, 4, 6)]
    return SubDShape(v, f)


def _grid(nx, ny, z):
    v = [(x, y, z(x, y)) for y in range(ny + 1) for x in range(nx + 1)]
    f = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            f.append((a, a + 1, a + nx + 2, a + nx + 1))
    return v, f


def _sheet():
    """An open sheet: its edge is a crease and its four corners pinned."""
    v, f = _grid(4, 3, lambda x, y: 0.3 * math.sin(x) * math.cos(y))
    return SubDShape(v, f)


def _pyramid():
    """A pentagon closed off by five triangles."""
    v = [(math.cos(2 * math.pi * k / 5), math.sin(2 * math.pi * k / 5), 0)
         for k in range(5)] + [(0.1, -0.2, 1.3)]
    f = [(4, 3, 2, 1, 0)] + [(k, (k + 1) % 5, 5) for k in range(5)]
    return SubDShape(v, f)


def _creased():
    """A sheet with a hard crease right across it and a corner on that.

    The crease runs straight: Rhino weights the smooth edges at a corner
    by the angle its creases make, and only a straight one is weighted
    as plain Catmull-Clark weights it (see the dart test below)."""
    v, f = _grid(4, 4, lambda x, y: 0.2 * x * y - 0.1 * y * y)
    row = [10 + i for i in range(5)]
    creases = {(row[i], row[i + 1]): INF for i in range(4)}
    return SubDShape(v, f, creases, {12: INF})


CAGES = {"cube": _cube, "sheet": _sheet, "pentagon and triangles": _pyramid,
         "crease and corner": _creased}


# -- helpers -----------------------------------------------------------------

def _same_cycle(f, g):
    f, g = tuple(f), tuple(g)
    return len(f) == len(g) and any(g == f[k:] + f[:k]
                                    for k in range(len(f)))


def _meaning(shape):
    """A shape's creases and corners as they shape its surface. An open
    edge is a crease whatever is listed, and a vertex where three hard
    creases meet, or where an open cage turns a corner, is pinned
    whatever is listed; Rhino's tags say both outright, so they come
    back listed where they went out implied."""
    c = shape.topology.cage
    two_faced = {tuple(e) for e, n in zip(c.edges.tolist(), c.edge_nfaces)
                 if n == 2}
    creases = {k: s for k, s in shape.creases.items() if k in two_faced}
    hard = np.isinf(c.edge_sharp)
    n_hard = np.bincount(c.edges[hard].ravel(), minlength=c.n_verts)
    pinned = (n_hard >= 3) | ((c.valence == 2) & (c.vert_nfaces == 1))
    corners = {v: s for v, s in shape.corners.items() if not pinned[v]}
    return creases, corners


def _surface_points(subd):
    return np.array([[p.X, p.Y, p.Z] for p in
                     (v.SurfacePoint for v in rhino._walk(subd.Vertices))])


def _fixture():
    with open(FIXTURE, encoding="utf-8") as f:
        doc = json.load(f)
    return doc, rhino3dm.CommonObject.Decode(doc["encoded"])


def _edges_of(subd):
    """A Rhino Sub-D's edges in its order, each from its first vertex."""
    index = {v.Id: k for k, v in enumerate(rhino._walk(subd.Vertices))}
    return [(index[e.VertexId(0)], index[e.VertexId(1)])
            for e in rhino._walk(subd.Edges)]


# -- the bytes are openNURBS's ---------------------------------------------

def test_a_real_encode_is_rebuilt_byte_for_byte():
    doc, subd = _fixture()
    shape = rhino.r3_subd_to_shape(subd)
    want = base64.b64decode(doc["encoded"]["data"])
    assert doc["encoded"]["archive3dm"] == 60
    got = archive._archive(shape, version=60, edges=_edges_of(subd))
    assert got == want


def test_the_version_8_layout_matches_a_version_8_file(tmp_path):
    """What is written is the version 8 layout; Rhino's own is the one a
    File3dm saves at version 8, found in the file by the class id."""
    _, subd = _fixture()
    model = rhino3dm.File3dm()
    model.Objects.Add(subd)
    path = tmp_path / "v8.3dm"
    assert model.Write(str(path), 8)
    data = path.read_bytes()
    at = data.find(archive.SUBD_CLASS_ID.bytes_le)
    assert at > 0
    # the class chunk's header and the class id chunk's header precede it
    start = at - 24
    typecode, length = struct.unpack_from("<Iq", data, start)
    assert typecode == archive.TCODE_OPENNURBS_CLASS
    want = data[start:start + 12 + length]
    # the saving session's content serial number, read and dropped; it
    # sits 63 bytes from the end (two flags, an id, an empty hash chunk,
    # two CRCs and the end chunk follow it)
    serial, = struct.unpack_from("<Q", want, len(want) - 71)
    shape = rhino.r3_subd_to_shape(subd)
    got = archive._archive(shape, version=80, edges=_edges_of(subd),
                           content_serial=serial)
    assert got == want


def _dart():
    """A cube with one hard crease: both its ends are darts."""
    c = _cube()
    return SubDShape(c.vertices, c.faces(), {c.edge_keys()[0]: INF})


def _bent_corner():
    """A corner where the crease through it bends."""
    v, f = _grid(4, 4, lambda x, y: 0.2 * x * y - 0.1 * x * x)
    row = [10 + i for i in range(5)]
    return SubDShape(v, f, {(row[i], row[i + 1]): INF for i in range(4)},
                     {12: INF})


@pytest.mark.parametrize("make", list(CAGES.values()) + [_dart, _bent_corner],
                         ids=list(CAGES) + ["dart", "bent corner"])
def test_the_tags_and_coefficients_are_the_ones_opennurbs_works_out(make):
    """openNURBS, asked to set every tag and sector coefficient itself,
    writes back exactly the bytes we wrote."""
    ours = archive._archive(make(), version=60)
    subd = archive._decode(ours, 60)
    assert subd.IsValid
    subd.UpdateAllTagsAndSectorCoefficients()
    assert base64.b64decode(subd.Encode()["data"]) == ours


# -- it reads back as the shape that went out --------------------------------

@pytest.mark.parametrize("make", CAGES.values(), ids=CAGES.keys())
def test_it_comes_back_as_the_same_cage(make):
    shape = make()
    subd = archive.subd_to_r3(shape)
    assert isinstance(subd, rhino3dm.SubD) and subd.IsValid
    back = rhino.r3_subd_to_shape(subd)
    assert np.allclose(back.vertices, shape.vertices)
    assert len(back.faces()) == len(shape.faces())
    assert all(_same_cycle(f, g) for f, g in zip(shape.faces(),
                                                 back.faces()))
    assert _meaning(back) == _meaning(shape)
    assert np.allclose(back.limit_points(2), shape.limit_points(2))


def test_the_crease_and_corner_are_tagged_as_rhino_tags_them():
    shape = _creased()
    subd = archive.subd_to_r3(shape)
    tags = [str(v.Tag).split(".")[-1] for v in rhino._walk(subd.Vertices)]
    # the sheet's corners, the crease's two ends and the corner asked for
    assert [k for k, t in enumerate(tags) if t == "Corner"] == \
        [0, 4, 10, 12, 14, 20, 24]
    assert tags[11] == tags[13] == "Crease"
    # crease edges: the sheet's open edge and the crease across it
    c = shape.topology.cage
    want = {tuple(e) for e, n in zip(c.edges.tolist(), c.edge_nfaces)
            if n == 1} | set(shape.creases)
    hard = {tuple(sorted((e.VertexId(0) - 1, e.VertexId(1) - 1)))
            for e in rhino._walk(subd.Edges)
            if str(e.Tag).endswith(".Crease")}
    assert hard == want


@pytest.mark.parametrize("make", CAGES.values(), ids=CAGES.keys())
def test_rhino_puts_each_vertex_where_we_do(make):
    shape = make()
    subd = archive.subd_to_r3(shape)
    ours = shape.limit_points(1)[: len(shape.vertices)]
    assert np.abs(_surface_points(subd) - ours).max() < 1e-9


def test_the_example_subd_lands_where_rhino_put_it():
    doc, subd = _fixture()
    shape = rhino.r3_subd_to_shape(subd)
    ours = archive.subd_to_r3(shape)
    rhino_limit = np.asarray(doc["surface_points"], float)
    assert np.abs(_surface_points(ours) - rhino_limit).max() < 1e-9


def test_it_survives_a_3dm_file(tmp_path):
    shape = _creased()
    model = rhino3dm.File3dm()
    model.Objects.Add(archive.subd_to_r3(shape))
    path = str(tmp_path / "out.3dm")
    assert model.Write(path, 8)
    (obj,) = list(rhino3dm.File3dm.Read(path).Objects)
    geo = obj.Geometry
    assert isinstance(geo, rhino3dm.SubD)
    assert (geo.Vertices.Count, geo.Edges.Count, geo.Faces.Count) == \
        (len(shape.vertices), shape.n_edges, shape.n_faces)
    (_name, back, _attrs), = rhino.import_3dm(path)
    assert isinstance(back, SubDShape)
    assert _meaning(back) == _meaning(shape)


def test_a_semi_sharp_edge_keeps_its_sharpness():
    """Rhino 8's edge sharpness, the same at both ends; Rhino holds no
    sharper than four, so a sharper edge goes out at four."""
    c = _cube()
    keys = c.edge_keys()
    shape = SubDShape(c.vertices, c.faces(),
                      {keys[0]: 1.5, keys[1]: 2.0, keys[5]: 6.0})
    subd = archive.subd_to_r3(shape)
    got = {}
    for e in rhino._walk(subd.Edges):
        assert str(e.Tag).endswith(".Smooth")
        a, b = sorted((e.VertexId(0) - 1, e.VertexId(1) - 1))
        if e.EndSharpness(0) > 0:
            assert e.EndSharpness(1) == pytest.approx(e.EndSharpness(0))
            got[(a, b)] = e.EndSharpness(0)
    assert got == pytest.approx({keys[0]: 1.5, keys[1]: 2.0, keys[5]: 4.0})


def test_a_vertex_on_no_face_is_left_out():
    c = _cube()
    v = np.vstack([c.vertices, [[5.0, 5.0, 5.0]]])
    subd = archive.subd_to_r3(SubDShape(v, c.faces()))
    assert subd.Vertices.Count == 8


# -- what Rhino cannot hold is refused ------------------------------------

def test_an_edge_with_three_faces_is_refused():
    v = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)]
    f = [(0, 1, 2), (1, 0, 3), (0, 1, 4)]
    with pytest.raises(ValueError, match="three|3 faces"):
        archive.subd_to_r3(SubDShape(v, f))


def test_a_corner_where_no_creases_meet_is_refused():
    c = _cube()
    with pytest.raises(ValueError, match="corner"):
        archive.subd_to_r3(SubDShape(c.vertices, c.faces(), None, {0: INF}))


def test_a_corner_of_finite_sharpness_is_refused():
    shape = _creased()
    with pytest.raises(ValueError, match="sharpness"):
        archive.subd_to_r3(shape.with_corners({12: 2.0}))


def test_a_corner_rhino_pins_anyway_goes_out_quietly():
    """A corner on a vertex the cage pins already (where the crease
    meets the sheet's edge) changes nothing, whatever its sharpness."""
    shape = _creased().with_corners({10: 1.5, 0: 0.5})
    subd = archive.subd_to_r3(shape)
    assert subd.IsValid


# -- through the exporter ------------------------------------------------------

def _scene_with(shape, name="Blob"):
    from serpentine3d.core.scene import Scene
    scene = Scene()
    scene.add(shape, name=name)
    return scene


def test_exporting_a_3dm_writes_a_subd_that_comes_back_a_subd(tmp_path):
    from serpentine3d.core import subd_build as sb
    from serpentine3d.fileio import rhino
    box = sb.box((0, 0, 0), (2, 2, 2), (2, 2, 2))
    creased = box.with_creases({box.edge_keys()[3]: math.inf})
    path = str(tmp_path / "out.3dm")
    rhino.export_3dm(_scene_with(creased), path, version=8)
    model = rhino3dm.File3dm.Read(path)
    (obj,) = list(model.Objects)
    assert isinstance(obj.Geometry, rhino3dm.SubD)
    assert obj.Attributes.Name == "Blob"
    (name, shape, _attrs), = rhino.import_3dm(path)
    assert np.allclose(shape.vertices, creased.vertices)
    assert shape.faces() == creased.faces()
    assert shape.creases == creased.creases


def test_a_rhino_6_file_has_no_subd_so_it_gets_the_mesh(tmp_path):
    from serpentine3d.core import subd_build as sb
    from serpentine3d.fileio import rhino
    path = str(tmp_path / "old.3dm")
    rhino.export_3dm(_scene_with(sb.sphere((0, 0, 0), 2.0)), path,
                     version=6)
    (obj,) = list(rhino3dm.File3dm.Read(path).Objects)
    assert isinstance(obj.Geometry, rhino3dm.Mesh)


def test_a_corner_rhino_cannot_hold_goes_out_smooth_and_says_so(tmp_path):
    from serpentine3d.core import subd_build as sb
    from serpentine3d.fileio import rhino
    # a cone's tip pinned with no crease through it: Rhino keeps corners
    # only where creases meet
    cone = sb.cone((0, 0, 0), 2.0, 4.0)
    tip = int(np.argmax(cone.vertices[:, 2]))
    pinned = cone.with_corners({tip: math.inf})
    path = str(tmp_path / "cone.3dm")
    notes = []
    rhino.export_3dm(_scene_with(pinned, "Cone"), path, version=8,
                     notes=notes)
    (obj,) = list(rhino3dm.File3dm.Read(path).Objects)
    assert isinstance(obj.Geometry, rhino3dm.SubD)
    assert any("Cone" in n and "corner" in n for n in notes)
