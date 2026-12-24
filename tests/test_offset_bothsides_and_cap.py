"""Tests for Offset curve BothSides=No/Yes and Cap=None/Flat/Round options."""

from __future__ import annotations

import math

import pytest

from serpentine3d.core import geometry as g


# ============================================================ Geometry layer

def test_offset_curve_ribbon_single_side_and_both_sides_uncapped():
    line = g.make_line((0.0, 0.0, 0.0), (10.0, 0.0, 0.0))

    one = g.offset_curve_ribbon(line, 2.0, both_sides=False, cap="None")
    assert len(one) == 1
    assert g.curve_length(one[0]) == pytest.approx(10.0, abs=1e-6)

    two = g.offset_curve_ribbon(line, 2.0, both_sides=True, cap="None")
    assert len(two) == 2
    assert all(not g.is_closed_curve(c) for c in two)
    ys = sorted(g.bbox(c)[0][1] for c in two)
    assert ys == pytest.approx([-2.0, 2.0], abs=1e-6)


def test_offset_curve_ribbon_flat_caps_line_and_polyline():
    line = g.make_line((0.0, 0.0, 0.0), (10.0, 0.0, 0.0))

    # BothSides + Flat cap -> closed 10x4 rectangle centered on line
    [closed_both] = g.offset_curve_ribbon(
        line, 2.0, both_sides=True, cap="Flat")
    assert g.is_closed_curve(closed_both)
    assert len(g.edges_of(closed_both)) == 4
    assert g.curve_length(closed_both) == pytest.approx(28.0, abs=1e-5)
    mn, mx = g.bbox(closed_both)
    assert mn == pytest.approx((0.0, -2.0, 0.0), abs=1e-5)
    assert mx == pytest.approx((10.0, 2.0, 0.0), abs=1e-5)

    # Single side + Flat cap -> closed ribbon between original line and offset
    [closed_one] = g.offset_curve_ribbon(
        line, 3.0, both_sides=False, cap="Flat")
    assert g.is_closed_curve(closed_one)
    assert g.curve_length(closed_one) == pytest.approx(26.0, abs=1e-5)

    # Open L-shaped polyline + BothSides + Flat cap -> closed wall loop
    poly = g.make_polyline([
        (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0),
    ])
    [wall] = g.offset_curve_ribbon(poly, 1.0, both_sides=True, cap="Flat")
    assert g.is_closed_curve(wall)


def test_offset_curve_ribbon_round_caps_bulge_outward():
    line = g.make_line((0.0, 0.0, 0.0), (10.0, 0.0, 0.0))
    [slot] = g.offset_curve_ribbon(line, 2.0, both_sides=True, cap="Round")
    assert g.is_closed_curve(slot)
    assert len(g.edges_of(slot)) == 4
    assert g.curve_length(slot) == pytest.approx(
        20.0 + 4.0 * math.pi, rel=1e-4)
    mn, mx = g.bbox(slot)
    assert mn == pytest.approx((-2.0, -2.0, 0.0), abs=1e-4)
    assert mx == pytest.approx((12.0, 2.0, 0.0), abs=1e-4)

    poly = g.make_polyline([
        (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0),
    ])
    [slot_poly] = g.offset_curve_ribbon(
        poly, 1.0, both_sides=True, cap="Round")
    assert g.is_closed_curve(slot_poly)


def test_offset_curve_ribbon_closed_curve_ignores_cap():
    rect = g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0))
    res = g.offset_curve_ribbon(rect, 1.0, both_sides=True, cap="Flat")
    assert len(res) == 2
    assert all(g.is_closed_curve(c) for c in res)
    lengths = sorted(g.curve_length(c) for c in res)
    assert lengths == pytest.approx([32.0, 48.0], abs=1e-4)


# ============================================================ Command flow

def test_offset_command_bothsides_uncapped_and_caps(env):
    scene, sel, _hist, _ctx, proc = env
    line = scene.add(g.make_line((0.0, 0.0, 0.0), (10.0, 0.0, 0.0)))

    # 1. BothSides=Yes, Cap=None -> creates two offset curves and selects them
    proc.run("offset")
    assert dict(proc.option_chips()) == {"BothSides": "No", "Cap": "None"}
    proc.click_object(line.id)
    proc.provide_text("b=Yes")
    assert dict(proc.option_chips())["BothSides"] == "Yes"
    proc.provide_text("2")
    assert not proc.busy
    made = [o for o in scene.all() if o.id != line.id]
    assert len(made) == 2
    assert set(sel.ids) == {o.id for o in made}

    # 2. BothSides=Yes, Cap=Flat -> closed 10x4 rectangle wall profile
    sel.clear()
    proc.run("offset")
    proc.provide_text("b=Yes")
    proc.provide_text("c=Flat")
    proc.click_object(line.id)
    proc.provide_text("2")
    assert not proc.busy
    wall = scene.all()[-1]
    assert g.is_closed_curve(wall.shape)
    assert g.curve_length(wall.shape) == pytest.approx(28.0, abs=1e-4)

    # 3. BothSides=Yes, Cap=Round -> closed slot loop (preview + commit)
    sel.clear()
    proc.run("offset")
    proc.click_object(line.id)
    proc.provide_text("b=Yes")
    proc.provide_text("c=Round")
    assert dict(proc.option_chips()) == {"BothSides": "Yes", "Cap": "Round"}
    ghost = proc.preview_for((5.0, 2.0, 0.0))
    assert ghost is not None
    assert g.is_closed_curve(ghost)
    proc.provide_text("2")
    slot = scene.all()[-1]
    assert g.is_closed_curve(slot.shape)
    assert g.curve_length(slot.shape) == pytest.approx(
        20.0 + 4.0 * math.pi, rel=1e-4)


@pytest.mark.parametrize("name, normal, xdir, click, side", [
    ("Top", (0, 0, 1), (1, 0, 0), "5,3,0", (0.0, 3.0, 0.0)),
    ("Front", (0, -1, 0), (1, 0, 0), "5,0,3", (0.0, 0.0, 3.0)),
    ("Right", (1, 0, 0), (0, 1, 0), "0,5,-3", (0.0, 0.0, -3.0)),
], ids=["top", "front", "right"])
def test_a_straight_line_offsets_toward_the_click_on_any_cplane(
        env, name, normal, xdir, click, side):
    """A line has no plane of its own, so the construction plane says which
    way is sideways: on Front, a click above the line offsets it upward."""
    from serpentine3d.core.cplane import CPlane
    from tests.conftest import StubViewport

    scene, _sel, _hist, ctx, proc = env
    ctx.viewport = StubViewport("model")
    ctx.viewport.cplane = CPlane(normal=normal, xdir=xdir, name=name)
    start, end = (0.0, 0.0, 0.0), tuple(10.0 * c for c in xdir)
    line = scene.add(g.make_line(start, end))
    proc.run("offset")
    proc.click_object(line.id)
    proc.provide_text(click)
    made = [o for o in scene.all() if o.id != line.id]
    assert len(made) == 1
    assert sorted(g.curve_endpoints(made[0].shape)) == pytest.approx(sorted(
        tuple(p + s for p, s in zip(q, side)) for q in (start, end)), abs=1e-6)
