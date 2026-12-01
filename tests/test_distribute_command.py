"""Tests for bounding-box distribution helpers and the distribute command."""

from __future__ import annotations

import math
import pytest

from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core import geometry as g
from serpentine3d.core.cplane import PRESETS
from serpentine3d.core.history import History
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


def test_axis_interval_cardinal_and_diagonal():
    from serpentine3d.commands.transform import _axis_interval

    box = g.make_box((2, 4, 6), 10, 20, 30)
    assert _axis_interval(box, (1.0, 0.0, 0.0)) == pytest.approx((2.0, 12.0), abs=1e-6)
    assert _axis_interval(box, (0.0, 1.0, 0.0)) == pytest.approx((4.0, 24.0), abs=1e-6)
    assert _axis_interval(box, (0.0, 0.0, 1.0)) == pytest.approx((6.0, 36.0), abs=1e-6)
    d = 1.0 / math.sqrt(2.0)
    assert _axis_interval(box, (d, d, 0.0)) == pytest.approx(
        ((2.0 + 4.0) * d, (12.0 + 24.0) * d), abs=1e-6)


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
    proc.provide_text("Centers")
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
