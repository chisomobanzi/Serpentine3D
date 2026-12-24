"""meshtobrep finds the flat faces and holes an STL was made of (#184).

Each part is modelled, written to STL and read back, so the mesh is what a
real import gives: float32 points and the triangles a CAD export makes.
"""

import math

import numpy as np
import pytest

from serpentine3d.core import geometry as g
from serpentine3d.core.mesh import MeshShape
from serpentine3d.core.mesh_recognise import RecogniseError, recognise
from serpentine3d.fileio import stl
from serpentine3d.scripting import Document


def _as_stl(shape, tmp_path, name="part"):
    path = str(tmp_path / f"{name}.stl")
    stl.export_stl([(name, shape)], path, quality="fine")
    return stl.import_stl(path)[0][1]


def _cylinder_radii(shape):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType
    radii = []
    for face in g.faces_of(shape):
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() == GeomAbs_SurfaceType.GeomAbs_Cylinder:
            radii.append(surface.Cylinder().Radius())
    return sorted(radii)


def _plate_with_holes():
    plate = g.make_box((0, 0, 0), 60, 40, 8)
    for x in (15, 45):
        plate = g.boolean_difference(
            plate, g.make_cylinder((x, 20, -1), 3, 10))
    return plate


def test_a_plate_with_holes_comes_back_as_an_extrusion(tmp_path):
    mesh = _as_stl(_plate_with_holes(), tmp_path)
    found = recognise(mesh)
    assert found.kind == "extrusion"
    # top, bottom, four sides and one wall per hole
    assert found.faces == 8
    assert found.triangles == len(mesh.triangles)
    assert g.shape_kind(found.shape) == "solid"
    assert g.is_valid(found.shape)


def test_its_holes_are_true_cylinders_of_the_drawn_size(tmp_path):
    found = recognise(_as_stl(_plate_with_holes(), tmp_path))
    assert _cylinder_radii(found.shape) == pytest.approx([3, 3], abs=1e-3)
    exact = 60 * 40 * 8 - 2 * math.pi * 3 ** 2 * 8
    assert g.volume(found.shape) == pytest.approx(exact, rel=1e-4)


def test_a_slot_comes_back_as_two_half_cylinders_and_two_flats(tmp_path):
    plate = g.make_box((0, 0, 0), 60, 30, 6)
    slot = g.boolean_union(g.make_cylinder((20, 15, -1), 4, 8),
                           g.make_cylinder((40, 15, -1), 4, 8))
    slot = g.boolean_union(slot, g.make_box((20, 11, -1), 20, 8, 8))
    found = recognise(_as_stl(g.boolean_difference(plate, slot), tmp_path))
    assert found.kind == "extrusion"
    radii = _cylinder_radii(found.shape)
    assert radii and all(r == pytest.approx(4, abs=1e-3) for r in radii)
    exact = 60 * 30 * 6 - (math.pi * 4 ** 2 + 20 * 8) * 6
    assert g.volume(found.shape) == pytest.approx(exact, rel=1e-4)


def test_an_extrusion_along_another_axis_is_found_too(tmp_path):
    # an L seen from the front, pushed back along y
    step = g.boolean_union(g.make_box((0, 0, 0), 40, 20, 10),
                           g.make_box((0, 0, 10), 15, 20, 10))
    found = recognise(_as_stl(step, tmp_path))
    assert found.kind == "extrusion"
    assert found.faces == 8
    assert g.volume(found.shape) == pytest.approx(40 * 20 * 10 + 15 * 20 * 10,
                                                  rel=1e-6)


def test_a_part_that_is_no_extrusion_keeps_its_flat_faces(tmp_path):
    # a pedestal: the shoulder rules out every axis
    pedestal = g.boolean_union(g.make_box((0, 0, 0), 40, 40, 10),
                               g.make_box((10, 10, 10), 20, 20, 10))
    mesh = _as_stl(pedestal, tmp_path)
    found = recognise(mesh)
    assert found.kind == "faces"
    assert found.faces == 11
    assert g.shape_kind(found.shape) == "solid"
    assert g.volume(found.shape) == pytest.approx(40 * 40 * 10 + 20 * 20 * 10,
                                                  rel=1e-6)


def _tetrahedron():
    """Four triangles, no two on one plane: nothing to recognise."""
    return MeshShape(
        np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]], float),
        np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]], np.uint32))


def test_a_mesh_with_nothing_flat_is_left_to_the_facets():
    with pytest.raises(RecogniseError):
        recognise(_tetrahedron())


def test_a_curved_part_is_not_worth_rebuilding(tmp_path):
    # a sphere is meshed in flat four-sided patches of two triangles; merging
    # those would make a solid of thousands of faces nobody can edit
    mesh = _as_stl(g.make_sphere((0, 0, 0), 10), tmp_path)
    with pytest.raises(RecogniseError, match="too little of it is flat"):
        recognise(mesh)


def _two_plates(tmp_path):
    a = _as_stl(_plate_with_holes(), tmp_path, "a")
    b = _as_stl(g.translate(_plate_with_holes(), (0, 100, 0)), tmp_path, "b")
    from serpentine3d.core.mesh import merge
    return merge([a, b])


def test_separate_pieces_are_found(tmp_path):
    from serpentine3d.core.mesh_recognise import split_pieces
    both = _two_plates(tmp_path)
    pieces = split_pieces(both)
    assert len(pieces) == 2
    assert sum(len(p.triangles) for p in pieces) == len(both.triangles)
    assert split_pieces(pieces[0]) == [pieces[0]]


def test_meshtobrep_makes_one_solid_per_part(tmp_path):
    doc = Document()
    doc.add(_two_plates(tmp_path), name="Parts")
    said = doc.run("meshtobrep", ["Parts", ""])
    assert doc.get("Parts") is None
    for name in ("Parts part 1", "Parts part 2"):
        obj = doc.get(name)
        assert obj.kind == "solid"
        assert len(g.faces_of(obj.shape)) == 8
    assert any("make 2 parts; 2 became solids" in s for s in said)


def test_splitdisjointmesh_leaves_meshes(tmp_path):
    doc = Document()
    doc.add(_two_plates(tmp_path), name="Parts")
    doc.run("splitdisjointmesh", ["Parts", ""])
    assert doc.get("Parts") is None
    assert doc.get("Parts 1").kind == "mesh"
    assert doc.get("Parts 2").kind == "mesh"


def test_an_open_mesh_is_refused():
    triangle = MeshShape(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float),
                         np.array([[0, 1, 2]], np.uint32))
    with pytest.raises(RecogniseError, match="not closed"):
        recognise(triangle)


def test_meshtobrep_says_what_it_found(tmp_path):
    doc = Document()
    doc.add(_as_stl(_plate_with_holes(), tmp_path), name="Plate")
    said = doc.run("meshtobrep", ["Plate", ""])
    obj = doc.get("Plate")
    assert obj.kind == "solid"
    assert len(g.faces_of(obj.shape)) == 8
    assert any("became 8 faces (a straight extrusion)" in s for s in said)


def test_meshtobrep_leaves_a_mesh_when_nothing_matches():
    doc = Document()
    doc.add(_tetrahedron(), name="Tetra")
    said = doc.run("meshtobrep", ["Tetra", ""])
    assert any("Tetra: left as a mesh" in s for s in said)
    assert doc.get("Tetra").kind == "mesh"


def test_method_faceted_still_gives_one_face_per_triangle(tmp_path):
    doc = Document()
    mesh = _as_stl(g.make_box((0, 0, 0), 10, 10, 10), tmp_path)
    doc.add(mesh, name="Box")
    doc.run("meshtobrep", ["Method=Faceted", "Box", ""])
    assert len(g.faces_of(doc.get("Box").shape)) == len(mesh.triangles)


def _half_round(cut_at=0.0):
    """A radius-10, height-20 cylinder with everything past x = cut_at gone."""
    return g.boolean_difference(g.make_cylinder((0, 0, 0), 10, 20),
                                g.make_box((cut_at, -20, -1), 40, 40, 22))


def test_a_half_cylinder_keeps_its_flat_side(tmp_path):
    # the flat side's ends are on the circle too, so the whole outline fits
    # one: it came back as the full cylinder, twice the volume
    mesh = _as_stl(_half_round(), tmp_path)
    found = recognise(mesh)
    assert found.kind == "extrusion"
    assert found.faces == 4                 # two caps, the round, the flat
    assert _cylinder_radii(found.shape) == pytest.approx([10], abs=1e-3)
    assert g.volume(found.shape) == pytest.approx(math.pi * 100 * 20 / 2,
                                                  rel=1e-4)
    assert g.volume(found.shape) == pytest.approx(mesh.volume(), rel=5e-3)


@pytest.mark.parametrize("cut_at", [-5.0, 5.0, 9.0, 9.8])
def test_a_round_bar_with_a_flat_keeps_it(cut_at, tmp_path):
    shape = _half_round(cut_at)
    found = recognise(_as_stl(shape, tmp_path))
    assert found.faces == 4
    assert g.volume(found.shape) == pytest.approx(g.volume(shape), rel=1e-4)


def test_a_d_shaped_hole_keeps_its_flat(tmp_path):
    hole = g.boolean_difference(g.make_cylinder((20, 20, -1), 6, 12),
                                g.make_box((23, 0, -2), 20, 40, 14))
    plate = g.boolean_difference(g.make_box((0, 0, 0), 40, 40, 10), hole)
    found = recognise(_as_stl(plate, tmp_path))
    assert found.faces == 8
    assert g.volume(found.shape) == pytest.approx(g.volume(plate), rel=1e-4)


@pytest.mark.parametrize("enclosed", [False, True])
def test_an_angled_bore_keeps_its_offset_or_stays_a_mesh(tmp_path, enclosed):
    """Straightening a bore can move its exit by a radius at the same volume."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_State
    from OCP.gp import gp_Pnt

    block = g.make_box((-20, -20, 0), 40, 40, 100)
    radius, shift = (6, 0.15) if enclosed else (1, 1)
    drill = g.make_cylinder((-shift / 100, 0, -1), radius, 102,
                            (shift, 0, 100))
    if enclosed:
        drill = g.boolean_intersection(
            drill, g.make_box((-12, -12, 1), 24, 24, 98))
    part = g.boolean_difference(block, drill)
    mesh = _as_stl(part, tmp_path)
    doc = Document()
    doc.add(mesh, name="Part")
    doc.run("meshtobrep", ["Part", ""])
    assert len(doc.objects()) == 1
    result = doc.get("Part").shape
    if result is mesh:
        return

    # Near the far end, these points swap sides of the wall if the bore
    # is rebuilt from its bottom circle alone.
    def inside(shape, x):
        return BRepClass3d_SolidClassifier(
            shape, gp_Pnt(x, 0, 98), 1e-6).State() == TopAbs_State.TopAbs_IN

    probes = (radius + shift / 2, -radius + shift / 2)
    assert [inside(part, x) for x in probes] == [False, True]
    assert [inside(result, x) for x in probes] == [False, True]


@pytest.mark.parametrize("shift", [0.0, 0.01])
def test_small_offsets_between_strips_of_a_wall_do_not_add_up(shift):
    # Each of 20 strips leans by less than the fitting tolerance.
    # The top as a whole can still be well away from the bottom.
    n = 32
    angles = np.arange(n) * (2 * math.pi / n)
    points = [(10 * math.cos(a) + t * shift, 10 * math.sin(a), 50 * t)
              for t in np.linspace(0, 1, 21) for a in angles]
    triangles = []
    for i in range(20):
        for j in range(n):
            a, b = i * n + j, i * n + (j + 1) % n
            triangles.extend([(a, b, b + n), (a, b + n, a + n)])
    end = 20 * n
    for j in range(1, n - 1):
        triangles.extend([(0, j + 1, j), (end, end + j, end + j + 1)])
    mesh = MeshShape(points, triangles)
    doc = Document()
    doc.add(mesh, name="Bar")
    doc.run("meshtobrep", ["Bar", ""])
    bar = doc.get("Bar")
    if not shift:
        assert bar.kind == "solid" and len(g.faces_of(bar.shape)) == 3
    assert g.bbox(bar.shape)[1][0] == pytest.approx(10 + shift, abs=1e-3)


def _hollow_box():
    return g.boolean_difference(g.make_box((-5, -5, -5), 10, 10, 10),
                                g.make_box((-4, -4, -4), 8, 8, 8))


def test_an_enclosed_cavity_stays_empty(tmp_path):
    # the inner wall is a closed piece of its own; taken for a part, it came
    # back as a second solid filling the hole
    mesh = _as_stl(_hollow_box(), tmp_path)
    assert mesh.volume() == pytest.approx(488)
    doc = Document()
    doc.add(mesh, name="Box")
    said = doc.run("meshtobrep", ["Box", ""])
    assert len(doc.scene.all()) == 1
    shape = doc.get("Box").shape
    assert doc.get("Box").kind == "solid"
    assert g.is_valid(shape)
    assert g.volume(shape) == pytest.approx(488)
    assert len(g.faces_of(shape)) == 12
    assert any("hollow" in s for s in said)


def test_a_mesh_wound_inside_out_keeps_its_cavity_too(tmp_path):
    mesh = _as_stl(_hollow_box(), tmp_path)
    found = recognise(MeshShape(mesh.vertices, mesh.triangles[:, ::-1]))
    assert found.cavities == 1
    assert g.volume(found.shape) == pytest.approx(488)


def test_a_hollow_part_whose_cavity_cannot_be_rebuilt_stays_a_mesh(tmp_path):
    shape = g.boolean_difference(g.make_box((-5, -5, -5), 10, 10, 10),
                                 g.make_sphere((0, 0, 0), 4))
    mesh = _as_stl(shape, tmp_path)
    doc = Document()
    doc.add(mesh, name="Box")
    said = doc.run("meshtobrep", ["Box", ""])
    assert len(doc.scene.all()) == 1
    assert doc.get("Box").shape is mesh
    assert any("left as a mesh, the cavity inside it" in s for s in said)


def _with_looks(doc, shape, name):
    obj = doc.scene.add(shape, name=name)
    doc.scene.update(obj.id, color=(0.9, 0.2, 0.1),
                     material={"metallic": 0.7},
                     user_text={"supplier": "Acme"})


@pytest.mark.parametrize("command, answers", [
    ("meshtobrep", ["Pair", ""]),
    ("meshparts", ["Pair", "", ""]),
    ("splitdisjointmesh", ["Pair", ""]),
])
def test_what_is_split_off_keeps_the_objects_attributes(command, answers,
                                                        tmp_path):
    from serpentine3d.core.mesh import merge
    doc = Document()
    _with_looks(doc, merge([
        _as_stl(g.make_box((0, 0, 0), 10, 10, 10), tmp_path, "a"),
        _as_stl(g.make_box((50, 0, 0), 10, 10, 10), tmp_path, "b")]), "Pair")
    doc.run(command, answers)
    made = doc.scene.all()
    assert len(made) == 2
    for obj in made:
        assert obj.name.startswith("Pair ")
        assert obj.color == (0.9, 0.2, 0.1)
        assert obj.material == {"metallic": 0.7}
        assert obj.user_text == {"supplier": "Acme"}


def test_a_mesh_that_is_not_converted_is_left_untouched():
    normals = np.array([[0, 0.6, 0.8]] * 3)
    mesh = MeshShape([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]], normals)
    doc = Document()
    doc.add(mesh, name="Sheet")
    doc.run("meshtobrep", ["Sheet", ""])
    assert doc.get("Sheet").shape is mesh
    assert np.array_equal(doc.get("Sheet").shape.normals, normals)
