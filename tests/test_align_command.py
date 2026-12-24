"""Tests for CPlane bounding-box alignment helpers and the align command."""

from __future__ import annotations

import math

import numpy as np
import pytest

from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core import geometry as g
from serpentine3d.core.cplane import PRESETS, CPlane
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


@pytest.mark.parametrize("axis,expected", [
    ((1, 0, 0), (2.0, 12.0)),
    ((0, 0, 1), (6.0, 36.0)),
    ((-1, 0, 0), (-12.0, -2.0)),
    ((0, -1, 0), (-24.0, -4.0)),
    ((1 / math.sqrt(2), 1 / math.sqrt(2), 0), (6 / math.sqrt(2), 36 / math.sqrt(2))),
])
def test_exact_extent_along_world_and_turned_axes(axis, expected):
    from serpentine3d.commands.transform import _exact_extent
    o = Scene().add(g.make_box((2, 4, 6), 10, 20, 30))
    assert _exact_extent(o, axis) == pytest.approx(expected, abs=1e-6)


@pytest.mark.parametrize("mode,expected", [
    ("Left", [(0.0, 0.0), (-20.0, 0.0)]),
    ("Right", [(30.0, 0.0), (0.0, 0.0)]),
    ("Bottom", [(0.0, 0.0), (0.0, -30.0)]),
    ("Top", [(0.0, 40.0), (0.0, 0.0)]),
    ("HorizCenter", [(0.0, 20.0), (0.0, -15.0)]),
    ("VertCenter", [(15.0, 0.0), (-10.0, 0.0)]),
    ("Concentric", [(15.0, 20.0), (-10.0, -15.0)]),
])
def test_align_deltas_all_seven_modes_to_selection(mode, expected):
    from serpentine3d.commands.transform import _align_deltas

    bounds = [(0.0, 10.0, 0.0, 10.0), (20.0, 40.0, 30.0, 50.0)]
    deltas = _align_deltas(bounds, mode)
    assert len(deltas) == 2
    for got, exp in zip(deltas, expected):
        assert got == pytest.approx(exp, abs=1e-6)


def test_align_deltas_with_explicit_target_uv():
    from serpentine3d.commands.transform import _align_deltas

    bounds = [(0.0, 10.0, 0.0, 10.0), (20.0, 40.0, 30.0, 50.0)]
    assert _align_deltas(bounds, "Left", target_uv=(50.0, 100.0)) == pytest.approx(
        [(50.0, 0.0), (30.0, 0.0)], abs=1e-6)
    assert _align_deltas(bounds, "Top", target_uv=(50.0, 100.0)) == pytest.approx(
        [(0.0, 90.0), (0.0, 50.0)], abs=1e-6)
    assert _align_deltas(bounds, "Concentric", target_uv=(50.0, 100.0)) == pytest.approx(
        [(45.0, 95.0), (20.0, 60.0)], abs=1e-6)


@pytest.mark.parametrize("mode,box1_lo,box2_lo", [
    ("Left", (0.0, 0.0, 5.0), (0.0, 30.0, 10.0)),
    ("Right", (30.0, 0.0, 5.0), (20.0, 30.0, 10.0)),
    ("Bottom", (0.0, 0.0, 5.0), (20.0, 0.0, 10.0)),
    ("Top", (0.0, 40.0, 5.0), (20.0, 30.0, 10.0)),
    ("HorizCenter", (0.0, 20.0, 5.0), (20.0, 15.0, 10.0)),
    ("VertCenter", (15.0, 0.0, 5.0), (10.0, 30.0, 10.0)),
    ("Concentric", (15.0, 20.0, 5.0), (10.0, 15.0, 10.0)),
])
def test_align_all_modes_to_selection_bounds(mode, box1_lo, box2_lo):
    scene, sel, _hist, proc, _ctx = _make_env()
    b1 = scene.add(g.make_box((0, 0, 5), 10, 10, 4), name="b1")
    b2 = scene.add(g.make_box((20, 30, 10), 20, 20, 6), name="b2")
    sel.set([b1.id, b2.id])

    proc.run("align")
    proc.provide_text(mode)
    proc.provide_text("")

    assert g.bbox(scene.get(b1.id).shape)[0] == pytest.approx(box1_lo, abs=1e-5)
    assert g.bbox(scene.get(b2.id).shape)[0] == pytest.approx(box2_lo, abs=1e-5)


def test_align_to_explicit_target_point():
    scene, sel, _hist, proc, _ctx = _make_env()
    b1 = scene.add(g.make_box((0, 0, 0), 10, 10, 4), name="b1")
    b2 = scene.add(g.make_box((20, 30, 0), 20, 20, 6), name="b2")
    sel.set([b1.id, b2.id])

    proc.run("align")
    proc.provide_text("Left")
    proc.provide_text("50,0,0")
    assert g.bbox(scene.get(b1.id).shape)[0][0] == pytest.approx(50.0, abs=1e-5)
    assert g.bbox(scene.get(b2.id).shape)[0][0] == pytest.approx(50.0, abs=1e-5)

    proc.run("align")
    proc.provide_text("Concentric")
    proc.provide_text("20,30,0")
    mn1, mx1 = g.bbox(scene.get(b1.id).shape)
    mn2, mx2 = g.bbox(scene.get(b2.id).shape)
    assert ((mn1[0] + mx1[0]) / 2, (mn1[1] + mx1[1]) / 2) == pytest.approx((20.0, 30.0), abs=1e-5)
    assert ((mn2[0] + mx2[0]) / 2, (mn2[1] + mx2[1]) / 2) == pytest.approx((20.0, 30.0), abs=1e-5)


def test_align_on_front_cplane():
    scene, sel, _hist, proc, _ctx = _make_env(cplane=PRESETS["front"]())
    b1 = scene.add(g.make_box((0, 5, 0), 10, 4, 10), name="b1")
    b2 = scene.add(g.make_box((20, 12, 30), 10, 4, 20), name="b2")
    sel.set([b1.id, b2.id])

    proc.run("align")
    proc.provide_text("Top")
    proc.provide_text("")
    mn1, mx1 = g.bbox(scene.get(b1.id).shape)
    mn2, mx2 = g.bbox(scene.get(b2.id).shape)
    assert mx1[2] == pytest.approx(50.0, abs=1e-5)
    assert mx2[2] == pytest.approx(50.0, abs=1e-5)
    assert mn1[1] == pytest.approx(5.0, abs=1e-5)
    assert mn2[1] == pytest.approx(12.0, abs=1e-5)

    proc.run("align")
    proc.provide_text("Left")
    proc.provide_text("")
    assert g.bbox(scene.get(b1.id).shape)[0][0] == pytest.approx(0.0, abs=1e-5)
    assert g.bbox(scene.get(b2.id).shape)[0][0] == pytest.approx(0.0, abs=1e-5)
    assert g.bbox(scene.get(b2.id).shape)[0][1] == pytest.approx(12.0, abs=1e-5)


def test_align_batches_notifications_and_keeps_selection():
    scene, sel, _hist, proc, _ctx = _make_env()
    boxes = [scene.add(g.make_box((i * 15.0, i * 5.0, 0), 5, 5, 5)) for i in range(15)]
    sel.set([b.id for b in boxes])
    calls = []
    scene.add_listener(lambda: calls.append(1), kinds=("objects",))

    proc.run("align")
    proc.provide_text("Left")
    proc.provide_text("")

    assert len(calls) == 1
    assert set(sel.ids) == {b.id for b in boxes}
    assert all(g.bbox(scene.get(b.id).shape)[0][0] == pytest.approx(0.0, abs=1e-5) for b in boxes)


def test_align_is_single_undo_step():
    scene, sel, hist, proc, _ctx = _make_env()
    b1 = scene.add(g.make_box((0, 0, 5), 10, 10, 4))
    b2 = scene.add(g.make_box((20, 30, 10), 20, 20, 6))
    orig1, orig2 = g.bbox(b1.shape), g.bbox(b2.shape)
    sel.set([b1.id, b2.id])

    proc.run("align")
    proc.provide_text("Concentric")
    proc.provide_text("")
    hist.undo()

    assert g.bbox(scene.get(b1.id).shape)[0] == pytest.approx(orig1[0], abs=1e-5)
    assert g.bbox(scene.get(b2.id).shape)[0] == pytest.approx(orig2[0], abs=1e-5)


def _turned_plane():
    d = 1.0 / math.sqrt(2.0)
    return CPlane(origin=(100, 50, 0), normal=(0, 0, 1), xdir=(d, d, 0))


def _square_on(cp, u, v, w, h):
    """A box w by h lying square on `cp` with its corner at (u, v)."""
    box = g.make_box((u, v, 0), w, h, 1)
    turned = g.rotate(box, (0, 0, 0), (0, 0, 1), 45)
    return g.translate(turned, tuple(cp.origin))


def test_left_on_a_turned_cplane_lines_up_the_true_edges():
    # One box 1 high and one 6 high, square on a CPlane turned 45 degrees.
    # Measured by the world boxes around them, Left left their own left
    # edges 2.5 apart.
    cp = _turned_plane()
    xdir = tuple(cp.xdir)
    scene, sel, _hist, proc, _ctx = _make_env(cp)
    a = scene.add(_square_on(cp, 0, 0, 4, 1))
    b = scene.add(_square_on(cp, 10, 10, 4, 6))
    before = g.extent_along(a.shape, xdir)
    sel.set([a.id, b.id])

    proc.run("align")
    proc.provide_text("Left")
    proc.provide_text("")
    assert g.extent_along(scene.get(a.id).shape, xdir) == pytest.approx(before, abs=1e-5)
    assert g.extent_along(scene.get(b.id).shape, xdir)[0] == pytest.approx(before[0], abs=1e-5)


def test_a_picked_point_on_a_turned_cplane_away_from_the_origin():
    cp = _turned_plane()
    xdir, ydir = tuple(cp.xdir), tuple(cp.ydir)
    scene, sel, _hist, proc, _ctx = _make_env(cp)
    a = scene.add(_square_on(cp, 0, 0, 4, 1))
    b = scene.add(_square_on(cp, 10, 10, 4, 6))
    sel.set([a.id, b.id])
    target = cp.to_world(30, -5)

    proc.run("align")
    proc.provide_text("Concentric")
    proc.provide(target)
    for o in (a, b):
        shape = scene.get(o.id).shape
        u0, u1 = g.extent_along(shape, xdir)
        v0, v1 = g.extent_along(shape, ydir)
        assert ((u0 + u1) / 2, (v0 + v1) / 2) == pytest.approx(
            (np.dot(target, xdir), np.dot(target, ydir)), abs=1e-5)


def test_a_group_moves_as_one():
    scene, sel, _hist, proc, _ctx = _make_env()
    a = scene.add(g.make_box((0, 0, 0), 2, 2, 2))
    b1 = scene.add(g.make_box((10, 5, 0), 2, 2, 2))
    b2 = scene.add(g.make_box((14, 9, 0), 2, 2, 2))
    scene.update_many([b1.id, b2.id], group_id="pair")
    sel.set([a.id, b1.id, b2.id])

    proc.run("align")
    lo, hi = proc.preview_for("Left").bounds()
    assert (lo[0], hi[0]) == pytest.approx((0.0, 6.0), abs=1e-5)
    proc.provide_text("Left")
    proc.provide_text("")
    assert _lo(scene, a) == pytest.approx((0.0, 0.0, 0.0), abs=1e-5)
    assert _lo(scene, b1) == pytest.approx((0.0, 5.0, 0.0), abs=1e-5)
    assert _lo(scene, b2) == pytest.approx((4.0, 9.0, 0.0), abs=1e-5)


def _picture(x):
    return PictureShape(dict(origin=[x, 0, 0], u=[2, 0, 0], v=[0, 2, 0],
                             path="x.png"))


def _mesh(x):
    return MeshShape(np.array([[x, 0., 0], [x + 2, 0, 0], [x + 2, 2, 0]]),
                     np.array([[0, 1, 2]], np.uint32))


@pytest.mark.parametrize("other", [_picture, _mesh], ids=["picture", "mesh"])
def test_the_ghost_shows_a_picture_or_mesh_with_the_rest(other):
    scene, sel, _hist, proc, _ctx = _make_env()
    ids = [scene.add(g.make_box((0, 0, 0), 2, 2, 2)).id,
           scene.add(other(30)).id]
    sel.set(ids)

    proc.run("align")
    lo, hi = proc.preview_for("Left").bounds()
    assert (lo[0], hi[0]) == pytest.approx((0.0, 2.0), abs=1e-5)
    proc.provide_text("Left")
    lo, hi = proc.preview_for((-10.0, 0.0, 0.0)).bounds()
    assert (lo[0], hi[0]) == pytest.approx((-10.0, -8.0), abs=1e-5)
    proc.cancel()


def test_nothing_is_measured_exactly_until_the_move(monkeypatch):
    # A hundred filleted boxes took half a second to reach the first prompt,
    # every one measured up front. The ghost reads what is drawn; the exact
    # measure waits for the move itself.
    scene, sel, _hist, proc, _ctx = _make_env(_turned_plane())
    ids = [scene.add(g.make_box((i * 4.0, 0, 0), 2, 2, 2)).id for i in range(3)]
    for i in ids:
        scene.get(i).mesh
    sel.set(ids)
    measured = []
    for name in ("bbox", "extent_along"):
        def _counted(*args, _real=getattr(g, name), _name=name):
            measured.append(_name)
            return _real(*args)
        monkeypatch.setattr(g, name, _counted)

    proc.run("align")
    proc.preview_for("Left")
    proc.provide_text("Left")
    proc.preview_for((5.0, 5.0, 0.0))
    assert measured == []
    proc.provide_text("")
    assert "extent_along" in measured
