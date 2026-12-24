"""An STL of an assembly splits into its parts, not into every piece.

A real file had 1,916 pieces for 434 closed parts: open surfaces and
fragments left by the export. Each closed piece is a part; every other
piece joins the smallest part around it, or what it touches, or else the
loose rest.
"""

import numpy as np

from serpentine3d.core import geometry as g
from serpentine3d.core.mesh import MeshShape, merge
from serpentine3d.core.mesh_parts import components, smart_parts
from serpentine3d.fileio import stl
from serpentine3d.scripting import Document


def _stl(shape, tmp_path, name):
    path = str(tmp_path / f"{name}.stl")
    stl.export_stl([(name, shape)], path, quality="fine")
    return stl.import_stl(path)[0][1]


def _patch(x, y, z, size=2.0):
    """An open square: two triangles, the kind of surface an export leaves."""
    return MeshShape([[x, y, z], [x + size, y, z], [x + size, y + size, z],
                      [x, y + size, z]], [[0, 1, 2], [0, 2, 3]])


def _sliver(x, y, z):
    return MeshShape([[x, y, z], [x + 0.5, y, z], [x, y + 0.5, z]],
                     [[0, 1, 2]])


def test_components_join_what_is_linked():
    label = components(6, np.array([0, 1, 4]), np.array([1, 2, 5]))
    assert label.tolist() == [0, 0, 0, 3, 4, 4]


def test_open_bits_join_the_part_around_them(tmp_path):
    case = _stl(g.make_box((0, 0, 0), 50, 40, 30), tmp_path, "case")
    pin = _stl(g.make_box((100, 0, 0), 5, 5, 20), tmp_path, "pin")
    mesh = merge([case, pin, _patch(10, 10, 10), _patch(20, 20, 15),
                  _sliver(101, 1, 5)])
    found = smart_parts(mesh)
    assert found.pieces == 5
    assert found.closed == 2
    assert len(found.parts) == 2
    assert found.folded == 3
    assert found.loose is None
    sizes = sorted(len(p.triangles) for p in found.parts)
    assert sizes == [len(pin.triangles) + 1, len(case.triangles) + 4]


def test_what_belongs_to_no_part_stays_loose_together(tmp_path):
    case = _stl(g.make_box((0, 0, 0), 50, 40, 30), tmp_path, "case")
    mesh = merge([case, _patch(500, 500, 0), _sliver(600, 0, 0)])
    found = smart_parts(mesh)
    assert len(found.parts) == 1
    assert found.loose is not None and len(found.loose.triangles) == 3


def test_a_part_smaller_than_asked_joins_the_one_around_it(tmp_path):
    case = _stl(g.make_box((0, 0, 0), 50, 40, 30), tmp_path, "case")
    nub = _stl(g.make_box((10, 10, 10), 2, 2, 2), tmp_path, "nub")
    mesh = merge([case, nub])
    assert len(smart_parts(mesh).parts) == 2
    assert len(smart_parts(mesh, smallest=5.0).parts) == 1


def test_a_file_of_open_surfaces_keeps_its_large_pieces(tmp_path):
    sheet = MeshShape([[0, 0, 0], [100, 0, 0], [100, 100, 0], [0, 100, 0]],
                      [[0, 1, 2], [0, 2, 3]])
    found = smart_parts(merge([sheet, _sliver(10, 10, 0)]))
    assert len(found.parts) == 1


def test_meshparts_makes_one_object_per_part(tmp_path):
    case = _stl(g.make_box((0, 0, 0), 50, 40, 30), tmp_path, "case")
    pin = _stl(g.make_box((100, 0, 0), 5, 5, 20), tmp_path, "pin")
    doc = Document()
    doc.add(merge([case, pin, _patch(10, 10, 10)]), name="Model")
    said = doc.run("meshparts", ["Model", "", ""])
    assert doc.get("Model") is None
    assert doc.get("Model part 1").kind == "mesh"
    assert doc.get("Model part 2").kind == "mesh"
    assert any("3 pieces make 2 parts" in s for s in said)


def test_a_larger_smallest_size_never_gives_more_parts(tmp_path):
    # past the size of every part the split fell back to the rule for files
    # of open surfaces, and the small box came back
    mesh = merge([_stl(g.make_box((0, 0, 0), 10, 10, 10), tmp_path, "big"),
                  _stl(g.make_box((4, 4, 4), 2, 2, 2), tmp_path, "small")])
    counts = [len(smart_parts(mesh, smallest=s).parts) for s in (0, 5, 20)]
    assert counts == [2, 1, 1]


def _hollow(tmp_path, name="hollow"):
    return _stl(g.boolean_difference(g.make_box((-20, -20, -20), 40, 40, 40),
                                     g.make_box((-15, -15, -15), 30, 30, 30)),
                tmp_path, name)


def test_a_cavity_is_not_a_part(tmp_path):
    mesh = _hollow(tmp_path)
    found = smart_parts(mesh)
    assert (found.pieces, found.cavities, found.folded) == (2, 1, 0)
    assert found.parts == [mesh]


def test_a_part_loose_inside_a_cavity_is_a_part(tmp_path):
    ball = _stl(g.make_box((-5, -5, -5), 10, 10, 10), tmp_path, "ball")
    found = smart_parts(merge([_hollow(tmp_path), ball]))
    assert found.cavities == 1
    assert sorted(round(p.volume()) for p in found.parts) == [
        1000, 40 ** 3 - 30 ** 3]


def test_a_cavity_goes_with_a_part_too_small_to_keep(tmp_path):
    case = _stl(g.make_box((-100, -100, -100), 200, 200, 200), tmp_path,
                "case")
    mesh = merge([case, _hollow(tmp_path)])
    assert len(smart_parts(mesh).parts) == 2
    assert len(smart_parts(mesh, smallest=100.0).parts) == 1


def test_a_reversed_piece_beside_a_part_is_no_cavity(tmp_path):
    a = _stl(g.make_box((0, 0, 0), 40, 40, 40), tmp_path, "a")
    b = _stl(g.make_box((60, 0, 0), 10, 10, 10), tmp_path, "b")
    # inside the box around an L, but not inside the L
    ell = _stl(g.boolean_difference(g.make_box((0, 0, 0), 40, 40, 40),
                                    g.make_box((10, 10, -1), 40, 40, 42)),
               tmp_path, "ell")
    nook = _stl(g.make_box((25, 25, 10), 5, 5, 5), tmp_path, "nook")
    for one, other in ((a, b), (ell, nook)):
        back = MeshShape(other.vertices, other.triangles[:, ::-1])
        found = smart_parts(merge([one, back]))
        assert found.cavities == 0
        assert len(found.parts) == 2


def test_parts_keep_their_vertices_and_normals():
    # two tetrahedra, four corners to each face as Rhino stores them
    corners = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]], float)
    faces = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    verts = np.concatenate([corners[faces].reshape(-1, 3),
                            corners[faces].reshape(-1, 3) + (50, 0, 0)])
    normals = np.tile([0.0, 0.6, 0.8], (24, 1))
    normals[12:] = (1.0, 0.0, 0.0)
    mesh = MeshShape(verts, np.arange(24).reshape(-1, 3), normals)
    from serpentine3d.core.mesh_recognise import split_pieces
    for pieces in (smart_parts(mesh).parts, split_pieces(mesh)):
        assert len(pieces) == 2
        for piece in pieces:
            half = slice(0, 12) if piece.vertices[:, 0].max() < 20 \
                else slice(12, 24)
            assert np.array_equal(piece.vertices, verts[half])
            assert np.array_equal(piece.normals, normals[half])
