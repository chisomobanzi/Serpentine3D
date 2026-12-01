"""Tests for CPlane bounding-box alignment helpers and the align command."""

from __future__ import annotations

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


def test_cplane_uv_bounds_top_front_right():
    from serpentine3d.commands.transform import _cplane_uv_bounds

    box = g.make_box((2, 4, 6), 10, 20, 30)
    assert _cplane_uv_bounds(box, PRESETS["top"]()) == pytest.approx(
        (2.0, 12.0, 4.0, 24.0), abs=1e-6)
    assert _cplane_uv_bounds(box, PRESETS["front"]()) == pytest.approx(
        (2.0, 12.0, 6.0, 36.0), abs=1e-6)
    assert _cplane_uv_bounds(box, PRESETS["right"]()) == pytest.approx(
        (4.0, 24.0, 6.0, 36.0), abs=1e-6)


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
