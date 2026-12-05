"""The capsule names what you hold and offers the commands it can take, in
an order that stays put, so a button is where you left it."""

import numpy as np
import pytest

import serpentine3d.commands  # noqa: F401  registers every command
from serpentine3d.commands.base import (CommandContext, CommandProcessor,
                                        resolve)
from serpentine3d.core import geometry as g
from serpentine3d.core.history import History
from serpentine3d.core.mesh import MeshShape
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui import capsule_model as cm


@pytest.fixture
def env():
    scene = Scene()
    selection = SelectionManager(scene)
    ctx = CommandContext(scene, selection, History(scene))
    proc = CommandProcessor(ctx)
    echoes: list[str] = []
    ctx.add_echo_listener(echoes.append)
    return scene, selection, proc, echoes


def _curve(scene, y=0.0):
    return scene.add(g.make_line((0, y, 0), (10, y, 0)))


def _box(scene, x=0.0):
    return scene.add(g.make_box((x, 0, 0), 10, 10, 10))


def _surface(scene, x=0.0):
    return scene.add(g.planar_face(g.make_rectangle((x, 0, 0),
                                                    (x + 10, 10, 0))))


def _mesh(scene):
    return scene.add(MeshShape(
        np.array([[0.0, 0, 0], [1.0, 0, 0], [0, 1.0, 0]]),
        np.array([[0, 1, 2]], np.uint32)))


def _point(scene):
    return scene.add(g.make_point((1, 2, 3)))


MAKE = {"curve": _curve, "solid": _box, "surface": _surface,
        "mesh": _mesh, "point": _point}


# -- what you hold --

def test_holding_nothing(env):
    _scene, selection, _proc, _ = env
    held = cm.held_from(selection)
    assert held.kind == "nothing" and held.count == 0
    assert held.label == ""


@pytest.mark.parametrize("kind, n, label", [
    ("curve", 1, "1 curve"), ("curve", 2, "2 curves"),
    ("solid", 1, "1 solid"), ("surface", 3, "3 surfaces"),
    ("mesh", 2, "2 meshes"), ("point", 1, "1 point")])
def test_whole_objects_are_counted_by_kind(env, kind, n, label):
    scene, selection, _proc, _ = env
    objs = [MAKE[kind](scene) for _ in range(n)]
    selection.set([o.id for o in objs])
    held = cm.held_from(selection)
    assert (held.kind, held.count, held.label) == (kind, n, label)


def test_two_kinds_at_once_are_objects(env):
    scene, selection, _proc, _ = env
    selection.set([_curve(scene).id, _box(scene).id, _box(scene, 20).id])
    held = cm.held_from(selection)
    assert held.kind == "mixed"
    assert held.kinds == frozenset({"curve", "solid"})
    assert held.label == "3 objects"


def test_picked_edges_are_what_is_held_rather_than_their_solid(env):
    scene, selection, _proc, _ = env
    box = _box(scene)
    selection.set_subobjects([(box.id, "edge", 0), (box.id, "edge", 3)])
    held = cm.held_from(selection)
    assert (held.kind, held.label) == ("edge", "2 edges")


def test_a_picked_face_and_held_control_points(env):
    scene, selection, _proc, _ = env
    box, curve = _box(scene), _curve(scene)
    selection.set_subobjects([(box.id, "face", 2)])
    assert cm.held_from(selection).label == "1 face"
    selection.set_subobjects([(curve.id, "cv", 0), (curve.id, "cv", 1)])
    held = cm.held_from(selection)
    assert (held.kind, held.label) == ("cv", "2 control points")


# -- what it can take --

def _labels(verbs):
    return [v.label for v in verbs]


def test_curves_offer_their_commands_in_one_fixed_order(env):
    scene, selection, _proc, _ = env
    a, b = _curve(scene), _curve(scene, 5)
    selection.set([a.id])
    one = _labels(cm.verbs_for(cm.held_from(selection)))
    selection.set([a.id, b.id])
    two = _labels(cm.verbs_for(cm.held_from(selection)))
    assert one == two, "a button must not move because the count changed"
    assert two[:3] == ["Extrude", "Loft", "Sweep 1 rail"]
    assert len(two) <= 6


def test_a_solid_offers_the_designed_row_with_booleans_folded(env):
    scene, selection, _proc, _ = env
    selection.set([_box(scene).id])
    verbs = cm.verbs_for(cm.held_from(selection))
    assert _labels(verbs) == ["Fillet edges", "Chamfer edges", "Shell",
                              "Boolean", "Section"]
    boolean = verbs[3]
    assert boolean.command == ""
    assert [c.command for c in boolean.children] == [
        "booleanunion", "booleandifference", "booleanintersection",
        "booleansplit"]


def test_holding_nothing_offers_nine_makers(env):
    _scene, selection, _proc, _ = env
    makers = cm.verbs_for(cm.held_from(selection))
    assert [m.command for m in makers] == [
        "line", "polyline", "curve", "circle", "rectangle", "polygon",
        "box", "sphere", "cylinder"]


def test_every_command_the_capsule_names_exists():
    for verb in cm.all_verbs() + cm.all_makers():
        for one in (verb.children or (verb,)):
            assert resolve(one.command) is not None, one.command


def test_more_holds_the_rest_of_what_can_take_it_grouped(env):
    scene, selection, _proc, _ = env
    selection.set([_curve(scene).id])
    held = cm.held_from(selection)
    shown = {v.command for v in cm.verbs_for(held)}
    groups = cm.more_for(held)
    rest = [v.command for _family, verbs in groups for v in verbs]
    assert rest and not shown & set(rest)
    assert "tweencurves" in rest and "planarsrf" in rest
    assert "filletedge" not in rest, "a solid's command is not a curve's"
    assert len(rest) == len(set(rest))


def test_mixed_objects_get_only_what_takes_every_kind_held(env):
    scene, selection, _proc, _ = env
    selection.set([_curve(scene).id, _box(scene).id])
    held = cm.held_from(selection)
    offered = cm.verbs_for(held) + [
        v for _f, vs in cm.more_for(held) for v in vs]
    commands = {v.command for v in offered}
    assert "mirror" in commands and "group" in commands
    assert "loft" not in commands and "filletedge" not in commands


def test_more_for_nothing_held_is_every_maker_by_family(env):
    _scene, selection, _proc, _ = env
    groups = dict(cm.more_for(cm.held_from(selection)))
    assert {"Curves", "Solids"} <= set(groups)
    assert "ellipse" in {v.command for v in groups["Curves"]}
    assert "torus" in {v.command for v in groups["Solids"]}


# -- and the commands agree --

def _offered(kind):
    def held_kind(selection, scene):
        objs = [MAKE[kind](scene), MAKE[kind](scene)]
        selection.set([o.id for o in objs])
    return held_kind


@pytest.mark.parametrize("kind", ["curve", "surface", "solid", "mesh"])
def test_each_offered_command_takes_what_is_held(env, kind):
    """The table is only worth having if the commands agree with it: none
    of them may answer a click with 'none of the selected can be used'."""
    scene, selection, proc, echoes = env
    _offered(kind)(selection, scene)
    held = cm.held_from(selection)
    for verb in cm.verbs_for(held):
        for one in (verb.children or (verb,)):
            _offered(kind)(selection, scene)
            echoes.clear()
            proc.run(one.command)
            said = " ".join(echoes)
            proc.cancel()
            assert "can be used here" not in said, (one.command, said)
