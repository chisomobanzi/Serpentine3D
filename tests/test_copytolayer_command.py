"""copytolayer: duplicate the selection onto a layer, leaving the originals."""

from __future__ import annotations

import pytest

from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core import geometry as g
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager

MANY = 20


@pytest.fixture
def env():
    import serpentine3d.commands  # noqa: F401
    scene = Scene()
    sel = SelectionManager(scene)
    ctx = CommandContext(scene, sel, History(scene))
    return scene, CommandProcessor(ctx), ctx


def _boxes(scene, n=2):
    return [scene.add(g.make_box((i * 20.0, 0.0, 0.0), 10.0, 10.0, 10.0))
            for i in range(n)]


def _copy_to(proc, objs, layer_name):
    proc.run("copytolayer")
    for o in objs:
        proc.click_object(o.id)
    proc.finish_selection()
    proc.provide_text(layer_name)


def test_copies_land_on_an_existing_layer_and_originals_stay(env):
    scene, proc, _ctx = env
    boxes = _boxes(scene)
    walls = scene.layers.create("Walls")
    original_layers = {b.id: b.layer_id for b in boxes}
    _copy_to(proc, boxes, "Walls")
    assert len(scene.all()) == 4
    for b in boxes:
        assert scene.get(b.id).layer_id == original_layers[b.id]
    copies = [o for o in scene.all() if o.id not in original_layers]
    assert len(copies) == 2
    assert all(c.layer_id == walls.id for c in copies)


def test_a_missing_layer_is_created_for_the_copies(env):
    scene, proc, _ctx = env
    boxes = _boxes(scene, 1)
    _copy_to(proc, boxes, "Fresh")
    fresh = scene.layers.find_by_name("Fresh")
    assert fresh is not None
    copies = [o for o in scene.all() if o.id != boxes[0].id]
    assert [c.layer_id for c in copies] == [fresh.id]


def test_copies_keep_the_look_of_their_source(env):
    scene, proc, _ctx = env
    box = _boxes(scene, 1)[0]
    scene.update(box.id, color="#ff0000", print_width=0.5,
                 user_text={"k": "v"})
    _copy_to(proc, [box], "Walls")
    copy = [o for o in scene.all() if o.id != box.id][0]
    assert copy.color == "#ff0000"
    assert copy.print_width == 0.5
    assert copy.user_text == {"k": "v"}


def test_copies_do_not_share_geometry_with_the_original(env):
    scene, proc, _ctx = env
    box = _boxes(scene, 1)[0]
    _copy_to(proc, [box], "Walls")
    copy = [o for o in scene.all() if o.id != box.id][0]
    assert copy.shape is not box.shape


def test_a_blank_layer_name_copies_nothing(env):
    scene, proc, _ctx = env
    boxes = _boxes(scene)
    _copy_to(proc, boxes, "   ")
    assert len(scene.all()) == 2


def test_copying_many_wakes_the_listeners_once(env):
    scene, proc, _ctx = env
    boxes = _boxes(scene, MANY)
    scene.layers.create("Walls")
    calls = []
    scene.add_listener(lambda: calls.append(1), kinds=("objects",))
    _copy_to(proc, boxes, "Walls")
    assert len(scene.all()) == 2 * MANY
    assert len(calls) == 1, f"woke the listeners {len(calls)} times"


def test_scene_copy_to_layer_returns_the_new_objects(env):
    scene, _proc, _ctx = env
    boxes = _boxes(scene)
    walls = scene.layers.create("Walls")
    copies = scene.copy_to_layer([b.id for b in boxes], walls.id)
    assert len(copies) == 2
    assert {c.id for c in copies}.isdisjoint(b.id for b in boxes)
    assert all(c.layer_id == walls.id for c in copies)
    assert all(scene.get(b.id).layer_id != walls.id for b in boxes)


def test_the_originals_stay_selected_as_after_copy(env):
    scene, proc, ctx = env
    boxes = _boxes(scene)
    _copy_to(proc, boxes, "Copies")
    assert set(ctx.selection.ids) == {b.id for b in boxes}
