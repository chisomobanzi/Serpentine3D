"""ToNURBS: a Sub-D as a B-rep that meets the rest of the model.

Each cage quad (or each corner of a polygon with other than four sides)
becomes one bicubic B-spline surface from the subdivided cage's points,
which is the Sub-D's own surface exactly wherever the cage is regular,
across open edges and creases as well; only within one span of a vertex
with other than four edges is it an approximation. The faces are sewn
into a shell, and into a solid when the cage is closed.
"""

import math

import numpy as np
import pytest

from serpentine3d.core import geometry as g
from serpentine3d.core import subd_build as sb
from serpentine3d.core import subd_nurbs as sn
from serpentine3d.core.subd import INF, SubDShape


def _sheet(n=6, seed=3):
    rng = np.random.default_rng(seed)
    z = rng.normal(size=(n + 1, n + 1)) * 0.3
    verts = [(i, j, z[j, i]) for j in range(n + 1) for i in range(n + 1)]
    faces = [(j * (n + 1) + i, j * (n + 1) + i + 1,
              (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i)
             for j in range(n) for i in range(n)]
    return SubDShape(verts, faces)


def _misfit(shape, region, level):
    """How far the region's surface strays from the limit surface at the
    level's own vertices, which sit at its knots."""
    lim = shape.limit_points(level)
    N = region.spans
    worst = 0.0
    for i in range(N + 1):
        for j in range(N + 1):
            p = sn.bspline_point(region.poles, i / N, j / N)
            q = lim[region.vertex_index[i, j]]
            worst = max(worst, float(np.linalg.norm(p - q)))
    return worst


def test_a_regular_region_is_the_subd_exactly():
    s = _sheet()
    regions = sn.regions(s, 2)
    assert len(regions) == 36
    for r in regions:
        # the boundary ones too: an open edge is a B-spline's natural end
        assert _misfit(s, r, 2) < 1e-12


def test_a_crease_is_kept_exactly():
    s = _sheet()
    keys = [k for k in s.edge_keys()
            if s.vertices[k[0]][0] == 3 and s.vertices[k[1]][0] == 3]
    creased = s.with_creases({k: INF for k in keys})
    for r in sn.regions(creased, 2):
        assert _misfit(creased, r, 2) < 1e-12


def test_near_an_irregular_vertex_it_is_close():
    cube = sb.box((-1, -1, -1), (2, 2, 2), (1, 1, 1))
    for r in sn.regions(cube, 3):
        assert _misfit(cube, r, 3) < 2e-3


def test_a_closed_subd_becomes_a_solid_of_the_same_volume():
    cube = sb.box((-1, -1, -1), (2, 2, 2), (2, 2, 2))
    brep, dev = sn.to_brep(cube)
    assert g.shape_kind(brep) == "solid"
    assert g.is_valid(brep)
    assert len(g.faces_of(brep)) == cube.n_faces
    assert math.isclose(g.volume(brep), cube.volume(), rel_tol=2e-3)
    assert dev < 1e-2


def test_a_cube_creased_all_round_is_a_cube():
    cube = sb.box((-1, -1, -1), (2, 2, 2), (1, 1, 1))
    sharp = cube.with_creases({k: INF for k in cube.edge_keys()})
    brep, dev = sn.to_brep(sharp)
    assert math.isclose(g.volume(brep), 8.0, rel_tol=1e-6)
    assert dev < 1e-9


def test_polygons_with_other_than_four_sides_convert_corner_by_corner():
    ring = [(math.cos(a), math.sin(a)) for a in
            np.linspace(0, 2 * math.pi, 6)[:-1]]
    verts = [(x, y, 0.0) for x, y in ring] + [(x, y, 1.0) for x, y in ring]
    faces = [tuple(range(4, -1, -1)), tuple(range(5, 10))]
    faces += [(i, (i + 1) % 5, (i + 1) % 5 + 5, i + 5) for i in range(5)]
    prism = SubDShape(verts, faces)
    brep, _dev = sn.to_brep(prism)
    assert g.shape_kind(brep) == "solid" and g.is_valid(brep)
    assert len(g.faces_of(brep)) == 5 + 5 + 5


def test_an_open_sheet_becomes_a_surface():
    brep, dev = sn.to_brep(_sheet(3))
    assert g.shape_kind(brep) == "surface"
    assert dev < 1e-9


def test_what_it_reports_is_measured_between_the_knots_too():
    cube = sb.box((-1, -1, -1), (2, 2, 2), (1, 1, 1))
    _brep, dev = sn.to_brep(cube)
    # a ten-thousandth or so of the object, and not nothing: the corners
    # of a cube's cage are all irregular
    assert 0 < dev < 2e-4 * 3.5


def _proc():
    import serpentine3d.commands  # noqa: F401
    from serpentine3d.commands.base import CommandContext, CommandProcessor
    from serpentine3d.core.history import History
    from serpentine3d.core.scene import Scene
    from serpentine3d.core.selection import SelectionManager
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    return scene, ctx, CommandProcessor(ctx)


def test_the_tonurbs_command_converts_in_place_or_beside():
    scene, ctx, proc = _proc()
    a = scene.add(sb.sphere((0, 0, 0), 2.0), name="Ball")
    proc.run("tonurbs")
    proc.click_object(a.id)
    proc.finish_selection()
    assert not proc.busy
    assert scene.get(a.id).kind == "solid"
    assert scene.get(a.id).name == "Ball"
    b = scene.add(sb.sphere((9, 0, 0), 2.0))
    proc.run("tonurbs")
    proc.provide_text("DeleteInput=No")
    proc.click_object(b.id)
    proc.finish_selection()
    kinds = sorted(o.kind for o in scene.all())
    assert kinds == ["solid", "solid", "subd"]


def test_a_step_file_carries_a_subd_as_nurbs(tmp_path):
    from serpentine3d.fileio.step import export_step, import_step
    path = str(tmp_path / "ball.step")
    skipped = export_step([sb.sphere((0, 0, 0), 2.0)], path)
    assert skipped == 0
    back = import_step(path)
    assert back


def test_make2d_draws_a_subd():
    from serpentine3d.core import hlr
    from serpentine3d.core.geometry import hidden_line_form
    ball = sb.sphere((0, 0, 0), 2.0)
    res = hlr.hlr_project_safe([hidden_line_form(ball)], origin=(0, 0, 0),
                               view_dir=(0, -1, 0), x_dir=(1, 0, 0))
    assert res["outline"] or res["visible"]


def test_a_subd_that_will_not_convert_is_left_out_of_a_drawing(monkeypatch):
    # hidden-line drawing happens while a pane paints, where an exception
    # would take the paint with it: one cage the converter refuses is
    # simply not drawn
    from serpentine3d.core.geometry import hidden_line_form

    def refuse(shape, level=None):
        raise RuntimeError("sewing failed")
    monkeypatch.setattr(sn, "to_brep", refuse)
    assert hidden_line_form(sb.sphere((0, 0, 0), 1.0)) is None
    box = g.make_box((0, 0, 0), 1, 1, 1)
    assert hidden_line_form(box) is box
