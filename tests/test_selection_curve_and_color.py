"""Tests for selclosedcrv, selopencrv, and selcolor selection commands."""

from __future__ import annotations

import pytest

from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core import geometry as g
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager


@pytest.fixture
def env():
    import serpentine3d.commands  # noqa: F401
    scene = Scene()
    sel = SelectionManager(scene)
    ctx = CommandContext(scene, sel, History(scene))
    return scene, sel, CommandProcessor(ctx), ctx


def _populate_curves(scene: Scene):
    open_objs = [
        scene.add(g.make_line((0, 0, 0), (10, 0, 0)), name="line"),
        scene.add(g.make_arc_3pt((0, 0, 0), (5, 5, 0), (10, 0, 0)), name="arc"),
        scene.add(g.make_polyline([(0, 0, 0), (5, 0, 0), (5, 5, 0)], closed=False), name="open_pl"),
        scene.add(g.make_interp_curve([(0, 0, 0), (5, 2, 0), (10, 0, 0)], closed=False), name="open_interp"),
    ]
    closed_objs = [
        scene.add(g.make_circle((0, 0, 0), 5), name="circle"),
        scene.add(g.make_rectangle((0, 0, 0), (10, 5, 0)), name="rect"),
        scene.add(g.make_polyline([(0, 0, 0), (5, 0, 0), (5, 5, 0)], closed=True), name="closed_pl"),
        scene.add(g.make_interp_curve([(0, 0, 0), (5, 5, 0), (10, 0, 0)], closed=True), name="closed_interp"),
    ]
    solid = scene.add(g.make_box((0, 0, 0), 4, 4, 4), name="box")
    return open_objs, closed_objs, solid


def test_selclosedcrv_selects_only_closed_curves(env):
    scene, sel, proc, _ctx = env
    _open_objs, closed_objs, _solid = _populate_curves(scene)
    proc.run("selclosedcrv")
    assert set(sel.ids) == {o.id for o in closed_objs}


def test_selopencrv_selects_only_open_curves(env):
    scene, sel, proc, _ctx = env
    open_objs, _closed_objs, _solid = _populate_curves(scene)
    proc.run("selopencrv")
    assert set(sel.ids) == {o.id for o in open_objs}


def test_curve_closure_aliases(env):
    scene, sel, proc, _ctx = env
    open_objs, closed_objs, _solid = _populate_curves(scene)

    proc.run("selclosedcurves")
    assert set(sel.ids) == {o.id for o in closed_objs}

    proc.run("selopencurves")
    assert set(sel.ids) == {o.id for o in open_objs}


def test_selclosedcrv_and_selopencrv_skip_hidden_and_locked(env):
    scene, sel, proc, _ctx = env
    open_vis = scene.add(g.make_line((0, 0, 0), (5, 0, 0)), name="open_vis")
    closed_vis = scene.add(g.make_circle((0, 0, 0), 3), name="closed_vis")

    open_hidden = scene.add(g.make_line((0, 2, 0), (5, 2, 0)), name="open_hidden")
    scene.update(open_hidden.id, visible=False)
    closed_locked = scene.add(g.make_circle((10, 0, 0), 3), name="closed_locked")
    scene.update(closed_locked.id, locked=True)

    hidden_layer = scene.layers.create("HiddenLayer")
    scene.layers.set_visible(hidden_layer.id, False)
    scene.add(g.make_line((0, 4, 0), (5, 4, 0)), name="open_hidden_layer", layer_id=hidden_layer.id)
    scene.add(g.make_circle((20, 0, 0), 3), name="closed_hidden_layer", layer_id=hidden_layer.id)

    locked_layer = scene.layers.create("LockedLayer")
    scene.layers.set_locked(locked_layer.id, True)
    scene.add(g.make_line((0, 6, 0), (5, 6, 0)), name="open_locked_layer", layer_id=locked_layer.id)
    scene.add(g.make_circle((30, 0, 0), 3), name="closed_locked_layer", layer_id=locked_layer.id)

    proc.run("selclosedcrv")
    assert sel.ids == [closed_vis.id]

    proc.run("selopencrv")
    assert sel.ids == [open_vis.id]


def test_selcolor_uses_preselected_object(env):
    scene, sel, proc, _ctx = env
    red1 = scene.add(g.make_box((0, 0, 0), 2, 2, 2), name="red1")
    red2 = scene.add(g.make_circle((10, 0, 0), 3), name="red2")
    blue = scene.add(g.make_box((20, 0, 0), 2, 2, 2), name="blue")
    scene.update(red1.id, color=(1.0, 0.0, 0.0))
    scene.update(red2.id, color=(1.0, 0.0, 0.0))
    scene.update(blue.id, color=(0.0, 0.0, 1.0))

    sel.set([red1.id])
    proc.run("selcolor")
    assert set(sel.ids) == {red1.id, red2.id}


def test_selcolor_interactive_pick(env):
    scene, sel, proc, _ctx = env
    red1 = scene.add(g.make_box((0, 0, 0), 2, 2, 2), name="red1")
    red2 = scene.add(g.make_circle((10, 0, 0), 3), name="red2")
    blue = scene.add(g.make_box((20, 0, 0), 2, 2, 2), name="blue")
    scene.update(red1.id, color=(1.0, 0.0, 0.0))
    scene.update(red2.id, color=(1.0, 0.0, 0.0))
    scene.update(blue.id, color=(0.0, 0.0, 1.0))

    sel.clear()
    proc.run("selcolor")
    proc.click_object(red1.id)
    proc.finish_selection()
    assert set(sel.ids) == {red1.id, red2.id}


def test_selcolor_matches_object_color_with_layer_color(env):
    scene, sel, proc, _ctx = env
    red_layer = scene.layers.create("RedLayer", color=(1.0, 0.0, 0.0))
    by_obj = scene.add(g.make_box((0, 0, 0), 2, 2, 2), name="by_obj")
    scene.update(by_obj.id, color=(1.0, 0.0, 0.0))
    by_layer = scene.add(g.make_box((10, 0, 0), 2, 2, 2), name="by_layer", layer_id=red_layer.id)
    other = scene.add(g.make_box((20, 0, 0), 2, 2, 2), name="other")

    sel.set([by_obj.id])
    proc.run("selcolor")
    assert set(sel.ids) == {by_obj.id, by_layer.id}
    assert other.id not in sel.ids


def test_selcolor_multiple_preselected_colors(env):
    scene, sel, proc, _ctx = env
    r1 = scene.add(g.make_box((0, 0, 0), 2, 2, 2), name="r1")
    r2 = scene.add(g.make_box((5, 0, 0), 2, 2, 2), name="r2")
    b1 = scene.add(g.make_box((10, 0, 0), 2, 2, 2), name="b1")
    b2 = scene.add(g.make_box((15, 0, 0), 2, 2, 2), name="b2")
    gr = scene.add(g.make_box((20, 0, 0), 2, 2, 2), name="gr")
    for obj, col in [
        (r1, (1.0, 0.0, 0.0)), (r2, (1.0, 0.0, 0.0)),
        (b1, (0.0, 0.0, 1.0)), (b2, (0.0, 0.0, 1.0)),
        (gr, (0.0, 1.0, 0.0)),
    ]:
        scene.update(obj.id, color=col)

    sel.set([r1.id, b1.id])
    proc.run("selcolor")
    assert set(sel.ids) == {r1.id, r2.id, b1.id, b2.id}


def test_selcolor_8bit_float_tolerance(env):
    scene, sel, proc, _ctx = env
    a = scene.add(g.make_box((0, 0, 0), 2, 2, 2), name="a")
    b = scene.add(g.make_box((5, 0, 0), 2, 2, 2), name="b")
    scene.update(a.id, color=(128 / 255.0, 0.0, 0.0))
    scene.update(b.id, color=(0.502, 0.0, 0.0))

    sel.set([a.id])
    proc.run("selcolor")
    assert set(sel.ids) == {a.id, b.id}


def test_selcolor_skips_hidden_and_locked(env):
    scene, sel, proc, _ctx = env
    vis = scene.add(g.make_box((0, 0, 0), 2, 2, 2), name="vis")
    hid = scene.add(g.make_box((5, 0, 0), 2, 2, 2), name="hid")
    lck = scene.add(g.make_box((10, 0, 0), 2, 2, 2), name="lck")
    for obj in (vis, hid, lck):
        scene.update(obj.id, color=(1.0, 0.0, 0.0))
    scene.update(hid.id, visible=False)
    scene.update(lck.id, locked=True)

    sel.set([vis.id])
    proc.run("selcolor")
    assert sel.ids == [vis.id]


def test_curve_closure_reads_every_piece_of_a_compound(env):
    scene, sel, proc, _ctx = env
    circle = g.make_circle((0, 0, 0), 5)
    both_sides = scene.add(g.make_compound(g.offset_curve_ribbon(
        circle, 1.0, both_sides=True)), name="both_sides")
    rings = scene.add(g.make_compound([
        g.make_circle((20, 0, 0), 3),
        g.make_compound([g.make_rectangle((30, 0, 0), (35, 5, 0))]),
    ]), name="rings")
    mixed = scene.add(g.make_compound([
        g.make_circle((50, 0, 0), 3),
        g.make_line((60, 0, 0), (65, 0, 0)),
    ]), name="mixed")

    proc.run("selclosedcrv")
    assert set(sel.ids) == {both_sides.id, rings.id}
    proc.run("selopencrv")
    assert sel.ids == [mixed.id]


def test_curve_closure_leaves_out_text_and_block_instances(env):
    from serpentine3d.core.text_object import TextShape

    scene, sel, proc, _ctx = env
    scene.add(TextShape("TEXT", 5.0), name="label")
    circle = scene.add(g.make_circle((0, 0, 0), 3), name="circle")
    line = scene.add(g.make_line((10, 0, 0), (15, 0, 0)), name="line")
    proc.run("block")
    proc.click_object(circle.id)
    proc.click_object(line.id)
    proc.finish_selection()
    proc.provide_text("Parts")
    instance = next(o for o in scene.all() if o.block_id)
    assert instance.kind == "curve"

    proc.run("selclosedcrv")
    assert sel.ids == []
    proc.run("selopencrv")
    assert sel.ids == []
