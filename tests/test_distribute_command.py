"""Tests for bounding-box distribution helpers and the distribute command."""

from __future__ import annotations

import math

import numpy as np
import pytest

from serpentine3d.commands.base import (
    CommandContext, CommandProcessor, OptionReq, PointReq,
)
from serpentine3d.core import geometry as g
from serpentine3d.core.cplane import PRESETS
from serpentine3d.core.history import History
from serpentine3d.core.mesh import MeshShape
from serpentine3d.core.picture import PictureShape
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager


class _Pane:
    """Minimal viewport stub providing an active construction plane."""

    def __init__(self, cplane):
        self._cplane = cplane

    def active_cplane(self):
        return self._cplane


def _make_env(cplane=None):
    import serpentine3d.commands  # noqa: F401
    scene = Scene()
    sel = SelectionManager(scene)
    hist = History(scene)
    vp = _Pane(cplane) if cplane is not None else None
    ctx = CommandContext(scene, sel, hist, viewport=vp)
    return scene, sel, hist, CommandProcessor(ctx), ctx


def _lo(scene, obj):
    return g.bbox(scene.get(obj.id).shape)[0]


def test_extent_along_cardinal_and_diagonal():
    box = g.make_box((2, 4, 6), 10, 20, 30)
    assert g.extent_along(box, (1.0, 0.0, 0.0)) == pytest.approx((2.0, 12.0), abs=1e-6)
    assert g.extent_along(box, (0.0, 1.0, 0.0)) == pytest.approx((4.0, 24.0), abs=1e-6)
    assert g.extent_along(box, (0.0, 0.0, 1.0)) == pytest.approx((6.0, 36.0), abs=1e-6)
    d = 1.0 / math.sqrt(2.0)
    assert g.extent_along(box, (d, d, 0.0)) == pytest.approx(
        ((2.0 + 4.0) * d, (12.0 + 24.0) * d), abs=1e-6)


def test_extent_along_measures_a_turned_object_by_itself():
    # A bar 20 long turned 45 degrees: the corners of the world box around
    # it, read along the bar, would make it 21.
    d = 1.0 / math.sqrt(2.0)
    bar = g.rotate(g.make_box((0, -0.5, 0), 20, 1, 1), (0, 0, 0), (0, 0, 1), 45)
    assert g.extent_along(bar, (d, d, 0.0)) == pytest.approx((0.0, 20.0), abs=1e-6)


def test_extent_along_a_mesh_reads_its_vertices():
    mesh = MeshShape(np.array([[0., 0, 0], [4, 0, 0], [4, 3, 0]]),
                     np.array([[0, 1, 2]], np.uint32))
    assert g.extent_along(mesh, (0.6, 0.8, 0.0)) == pytest.approx((0.0, 4.8))


def test_distribute_shifts_gap_unequal_widths():
    from serpentine3d.commands.transform import _distribute_shifts

    intervals = [(0.0, 20.0), (22.0, 26.0), (44.0, 50.0)]
    assert _distribute_shifts(intervals, mode="Gap") == pytest.approx(
        [0.0, 8.0, 0.0], abs=1e-6)


def test_distribute_shifts_centers_unequal_widths():
    from serpentine3d.commands.transform import _distribute_shifts

    intervals = [(0.0, 20.0), (22.0, 26.0), (44.0, 50.0)]
    assert _distribute_shifts(intervals, mode="Centers") == pytest.approx(
        [0.0, 4.5, 0.0], abs=1e-6)


def test_distribute_shifts_unsorted_order():
    from serpentine3d.commands.transform import _distribute_shifts

    intervals = [(44.0, 50.0), (0.0, 20.0), (22.0, 26.0)]
    assert _distribute_shifts(intervals, mode="Gap") == pytest.approx(
        [0.0, 0.0, 8.0], abs=1e-6)


def test_distribute_shifts_overlapping_negative_gap():
    from serpentine3d.commands.transform import _distribute_shifts

    intervals = [(0.0, 20.0), (2.0, 18.0), (10.0, 30.0)]
    assert _distribute_shifts(intervals, mode="Gap") == pytest.approx(
        [0.0, 5.0, 0.0], abs=1e-6)


@pytest.mark.parametrize("intervals", [
    [],
    [(0.0, 10.0)],
    [(0.0, 10.0), (20.0, 30.0)],
])
def test_distribute_shifts_fewer_than_three(intervals):
    from serpentine3d.commands.transform import _distribute_shifts

    assert _distribute_shifts(intervals) == [0.0] * len(intervals)


def test_distribute_gap_along_x_y_z():
    scene, sel, _hist, proc, _ctx = _make_env()
    a = scene.add(g.make_box((0, 5, 2), 20, 4, 4))
    b = scene.add(g.make_box((22, 9, 7), 4, 4, 4))
    c = scene.add(g.make_box((44, 13, 12), 6, 4, 4))
    sel.set([a.id, b.id, c.id])

    proc.run("distribute")
    proc.provide_text("XAxis")
    mn, mx = g.bbox(scene.get(b.id).shape)
    assert mn == pytest.approx((30.0, 9.0, 7.0), abs=1e-5)
    assert mx == pytest.approx((34.0, 13.0, 11.0), abs=1e-5)

    # YAxis (y gaps: a=[5,9], b=[9,13], c=[13,17] -> equal gaps 0; offset c to test)
    d = scene.add(g.make_box((0, 2, 0), 4, 4, 4))
    e = scene.add(g.make_box((10, 8, 0), 4, 2, 4))
    f = scene.add(g.make_box((20, 20, 0), 4, 4, 4))
    sel.set([d.id, e.id, f.id])
    proc.run("distribute")
    proc.provide_text("YAxis")
    # y_d=[2,6], y_f=[20,24], h_e=2 -> span=14, gap=(14-2)/2=6 -> e_y in [12, 14]
    assert g.bbox(scene.get(e.id).shape)[0][1] == pytest.approx(12.0, abs=1e-5)

    # ZAxis
    g1 = scene.add(g.make_box((0, 0, 0), 4, 4, 4))
    g2 = scene.add(g.make_box((0, 0, 5), 4, 4, 2))
    g3 = scene.add(g.make_box((0, 0, 18), 4, 4, 4))
    sel.set([g1.id, g2.id, g3.id])
    proc.run("distribute")
    proc.provide_text("ZAxis")
    # z_1=[0,4], z_3=[18,22], h_2=2 -> span=14, gap=6 -> g2_z in [10, 12]
    assert g.bbox(scene.get(g2.id).shape)[0][2] == pytest.approx(10.0, abs=1e-5)


def test_distribute_centers_mode():
    scene, sel, _hist, proc, _ctx = _make_env()
    a = scene.add(g.make_box((0, 0, 0), 20, 4, 4))
    b = scene.add(g.make_box((22, 0, 0), 4, 4, 4))
    c = scene.add(g.make_box((44, 0, 0), 6, 4, 4))
    sel.set([a.id, b.id, c.id])

    proc.run("distribute")
    proc.provide_text("Mode=Centers")
    proc.provide_text("XAxis")
    mn, mx = g.bbox(scene.get(b.id).shape)
    assert (mn[0], mx[0]) == pytest.approx((26.5, 30.5), abs=1e-5)


def test_distribute_custom_direction():
    scene, sel, _hist, proc, _ctx = _make_env()
    a = scene.add(g.make_box((0, 0, 0), 2, 2, 2))
    b = scene.add(g.make_box((3, 3, 0), 2, 2, 2))
    c = scene.add(g.make_box((20, 20, 0), 2, 2, 2))
    sel.set([a.id, b.id, c.id])

    proc.run("distribute")
    proc.provide_text("Direction")
    proc.provide_text("0,0,0")
    proc.provide_text("10,10,0")
    assert g.bbox(scene.get(b.id).shape)[0] == pytest.approx(
        (10.0, 10.0, 0.0), abs=1e-5)


def test_distribute_on_front_cplane():
    scene, sel, _hist, proc, _ctx = _make_env(cplane=PRESETS["front"]())
    a = scene.add(g.make_box((0, 2, 0), 4, 4, 4))
    b = scene.add(g.make_box((10, 5, 6), 4, 4, 4))
    c = scene.add(g.make_box((20, 8, 20), 4, 4, 4))
    sel.set([a.id, b.id, c.id])

    proc.run("distribute")
    proc.provide_text("YAxis")
    # Front CPlane Y is world +Z: z_a=[0,4], z_c=[20,24], h_b=4 -> z_b in [10,14]
    mn, mx = g.bbox(scene.get(b.id).shape)
    assert mn == pytest.approx((10.0, 5.0, 10.0), abs=1e-5)
    assert mx == pytest.approx((14.0, 9.0, 14.0), abs=1e-5)


def test_distribute_batches_notifications_keeps_selection_and_undoes():
    scene, sel, hist, proc, _ctx = _make_env()
    boxes = [scene.add(g.make_box((i * (i + 3.0), 0, 0), 2, 2, 2)) for i in range(15)]
    orig_bboxes = [g.bbox(b.shape) for b in boxes]
    sel.set([b.id for b in boxes])
    calls = []
    scene.add_listener(lambda: calls.append(1), kinds=("objects",))

    proc.run("distribute")
    proc.provide_text("XAxis")

    assert len(calls) == 1
    assert set(sel.ids) == {b.id for b in boxes}
    hist.undo()
    for b, orig in zip(boxes, orig_bboxes):
        assert g.bbox(scene.get(b.id).shape)[0] == pytest.approx(orig[0], abs=1e-5)


def test_gap_along_a_direction_measures_turned_objects_by_themselves():
    # Bars 4 long, turned to lie along the direction, of unlike widths. By
    # their own lengths the middle one belongs at 10..14 along it; by the
    # world boxes around them it would land at 9..13.
    d = 1.0 / math.sqrt(2.0)
    scene, sel, _hist, proc, _ctx = _make_env()
    ids = []
    for at, width in ((0, 1), (6, 3), (20, 5)):
        bar = g.rotate(g.make_box((0, -width / 2, 0), 4, width, 1),
                       (0, 0, 0), (0, 0, 1), 45)
        ids.append(scene.add(g.translate(bar, (at * d, at * d, 0))).id)
    sel.set(ids)

    proc.run("distribute")
    proc.provide_text("Direction")
    proc.provide_text("0,0,0")
    proc.provide_text("1,1,0")
    assert g.extent_along(scene.get(ids[1]).shape, (d, d, 0)) == pytest.approx(
        (10.0, 14.0), abs=1e-5)


def test_a_group_is_spaced_as_one():
    scene, sel, _hist, proc, _ctx = _make_env()
    a = scene.add(g.make_box((0, 0, 0), 2, 2, 2))
    b1 = scene.add(g.make_box((3, 0, 0), 2, 2, 2))
    b2 = scene.add(g.make_box((6, 0, 0), 2, 2, 2))
    c = scene.add(g.make_box((30, 0, 0), 2, 2, 2))
    scene.update_many([b1.id, b2.id], group_id="pair")
    sel.set([a.id, b1.id, b2.id, c.id])

    proc.run("distribute")
    proc.provide_text("XAxis")
    # a=[0,2], the pair=[3,8], c=[30,32]: gap (28 - 5) / 2 = 11.5
    assert _lo(scene, b1)[0] == pytest.approx(13.5, abs=1e-5)
    assert _lo(scene, b2)[0] == pytest.approx(16.5, abs=1e-5)
    assert _lo(scene, a)[0] == pytest.approx(0.0, abs=1e-5)
    assert _lo(scene, c)[0] == pytest.approx(30.0, abs=1e-5)


def test_a_group_and_one_object_are_two_things_not_three():
    scene, sel, _hist, proc, ctx = _make_env()
    said = []
    ctx.add_echo_listener(said.append)
    a = scene.add(g.make_box((0, 0, 0), 2, 2, 2))
    b1 = scene.add(g.make_box((3, 0, 0), 2, 2, 2))
    b2 = scene.add(g.make_box((20, 0, 0), 2, 2, 2))
    scene.update_many([b1.id, b2.id], group_id="pair")
    sel.set([a.id, b1.id, b2.id])
    before = scene.revision

    proc.run("distribute")
    assert not proc.busy
    assert scene.revision == before
    assert any("group counts as one" in m for m in said), said


def test_mode_is_one_sticky_option_at_every_prompt():
    scene, sel, _hist, proc, _ctx = _make_env()
    ids = [scene.add(g.make_box((x, 0, 0), w, 4, 4)).id
           for x, w in ((0, 20), (22, 4), (44, 6))]
    sel.set(ids)

    proc.run("distribute")
    assert isinstance(proc.request, OptionReq)
    assert ("Mode", "Gap") in proc.option_chips()
    assert "Centers" not in proc.request.options
    proc.provide_text("Mode=Centers")
    proc.provide_text("XAxis")
    mn, mx = g.bbox(scene.get(ids[1]).shape)
    assert (mn[0], mx[0]) == pytest.approx((26.5, 30.5), abs=1e-5)

    # the next run starts where this one was left, and the Direction
    # prompts carry the same chip
    sel.set(ids)
    proc.run("distribute")
    assert ("Mode", "Centers") in proc.option_chips()
    proc.provide_text("Direction")
    assert isinstance(proc.request, PointReq)
    assert ("Mode", "Centers") in proc.option_chips()
    proc.cancel()


def test_the_ghost_follows_the_mode_chip():
    scene, sel, _hist, proc, _ctx = _make_env()
    ids = [scene.add(g.make_box((x, 0, 0), w, 4, 4)).id
           for x, w in ((0, 20), (22, 4), (44, 6))]
    sel.set(ids)

    proc.run("distribute")
    def xs(ghost):
        return set(np.round(ghost.vertices[:, 0], 4))

    assert xs(proc.preview_for("XAxis")) == {0, 20, 30, 34, 44, 50}
    proc.set_option("Mode", "Centers")
    assert xs(proc.preview_for("XAxis")) == {0, 20, 26.5, 30.5, 44, 50}
    proc.cancel()


def _picture(x):
    return PictureShape(dict(origin=[x, 0, 0], u=[2, 0, 0], v=[0, 2, 0],
                             path="x.png"))


def _mesh(x):
    return MeshShape(np.array([[x, 0., 0], [x + 2, 0, 0], [x + 2, 2, 0]]),
                     np.array([[0, 1, 2]], np.uint32))


@pytest.mark.parametrize("middle", [_picture, _mesh], ids=["picture", "mesh"])
def test_the_ghost_shows_a_picture_or_mesh_with_the_rest(middle):
    scene, sel, _hist, proc, _ctx = _make_env()
    ids = [scene.add(g.make_box((0, 0, 0), 2, 2, 2)).id,
           scene.add(middle(3)).id,
           scene.add(g.make_box((20, 0, 0), 2, 2, 2)).id]
    sel.set(ids)

    proc.run("distribute")
    ghost = proc.preview_for("XAxis")
    assert ghost is not None
    lo, hi = ghost.bounds()
    assert (lo[0], hi[0]) == pytest.approx((0.0, 22.0), abs=1e-5)
    proc.cancel()


def test_each_moved_moves_every_mesh_its_own_way():
    from serpentine3d.core.tessellate import each_moved, tessellate
    a = tessellate(g.make_box((0, 0, 0), 1, 1, 1))
    b = tessellate(g.make_box((0, 0, 0), 2, 2, 2))
    ghost = each_moved([a, b], [(10, 0, 0), (0, 0, 5)])

    def corners(vertices):
        return {tuple(v) for v in np.round(vertices, 4)}

    assert corners(ghost.vertices) == (corners(a.vertices + (10, 0, 0))
                                       | corners(b.vertices + (0, 0, 5)))
    assert len(ghost.triangles) == len(a.triangles) + len(b.triangles)


def test_the_ghost_measures_what_is_drawn():
    # The ghost reads each object's display mesh, quick enough for every
    # move of the mouse: faces, a curve's edges and a point's dot alike.
    from serpentine3d.commands.transform import _drawn_extent
    from serpentine3d.core.tessellate import tessellate
    d = 1.0 / math.sqrt(2.0)
    box = g.make_box((2, 4, 6), 10, 20, 30)
    line = g.make_line((0, 0, 0), (3, 4, 0))
    point = g.make_point((5, 5, 5))
    for shape in (box, line, point):
        assert _drawn_extent(tessellate(shape), (d, d, 0)) == pytest.approx(
            g.extent_along(shape, (d, d, 0)), abs=1e-4)
