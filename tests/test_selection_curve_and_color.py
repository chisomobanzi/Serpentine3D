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
