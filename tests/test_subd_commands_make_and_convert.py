"""The Sub-D commands, run as a person would type them."""

import numpy as np
import pytest

import serpentine3d.commands  # noqa: F401  (registers the commands)
from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core import geometry as g
from serpentine3d.core.history import History
from serpentine3d.core.mesh import mesh_from_brep
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.core.subd import SubDShape


def _proc():
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    return scene, ctx, CommandProcessor(ctx)


def _run(proc, name, *answers):
    proc.run(name)
    for a in answers:
        proc.provide_text(a)
    assert not proc.busy


def test_subdbox_makes_the_box_it_was_given_with_its_counts():
    scene, ctx, proc = _proc()
    proc.run("subdbox")
    proc.provide_text("XCount=3")
    for a in ("0,0,0", "4,2,0", "3"):
        proc.provide_text(a)
    assert not proc.busy
    (obj,) = scene.all()
    assert obj.kind == "subd"
    assert np.allclose(obj.shape.bbox(), ((0, 0, 0), (4, 2, 3)))
    assert obj.shape.n_faces == 2 * (3 * 2 + 2 * 2 + 3 * 2)


@pytest.mark.parametrize("name,answers,faces", [
    ("subdsphere", ("0,0,0", "5"), 24),
    ("subdcylinder", ("0,0,0", "2", "6"), 8 * 2 + 2),
    ("subdcone", ("0,0,0", "2", "6"), 8 + 8 + 1),
    ("subdtorus", ("0,0,0", "5", "1"), 48),
    ("subdplane", ("0,0,0", "4,2,0"), 4),
])
def test_each_primitive_is_made_from_its_prompts(name, answers, faces):
    scene, ctx, proc = _proc()
    _run(proc, name, *answers)
    (obj,) = scene.all()
    assert obj.kind == "subd" and obj.shape.n_faces == faces


def test_an_open_cylinder_for_a_cup():
    scene, ctx, proc = _proc()
    proc.run("subdcylinder")
    proc.provide_text("Caps=No")
    for a in ("0,0,0", "2", "6"):
        proc.provide_text(a)
    (obj,) = scene.all()
    assert obj.shape.n_faces == 16


def test_tosubd_turns_a_mesh_and_a_box_into_cages_in_place():
    scene, ctx, proc = _proc()
    box = scene.add(g.make_box((0, 0, 0), 2, 2, 2), name="Block")
    mesh = scene.add(mesh_from_brep(g.make_box((5, 0, 0), 2, 2, 2)),
                     name="Scan")
    proc.run("tosubd")
    proc.click_object(box.id)
    proc.click_object(mesh.id)
    proc.finish_selection()
    assert not proc.busy
    for oid in (box.id, mesh.id):
        obj = scene.get(oid)
        assert obj.kind == "subd" and obj.shape.n_faces == 6
    assert scene.get(box.id).name == "Block"
    proc.run("undo")
    assert scene.get(box.id).kind == "solid"


def test_the_commands_are_filed_under_subd_in_help():
    from serpentine3d.commands.help_cmd import command_reference
    names = [n for n, _a, _d in command_reference()["SubD"]]
    assert {"subdbox", "subdsphere", "tosubd"} <= set(names)


def test_area_volume_and_printcheck_take_a_subd():
    scene, ctx, proc = _proc()
    _run(proc, "subdsphere", "0,0,0", "5")
    (obj,) = scene.all()
    proc.run("volume")
    proc.click_object(obj.id)
    proc.finish_selection()
    assert not proc.busy
    from serpentine3d.core import printcheck as pc
    report = pc.analyze(obj.shape)
    assert report["watertight"] and report["manifold"]
    sharp = obj.shape.with_creases({e: float("inf")
                                    for e in obj.shape.edge_keys()})
    assert pc.analyze(sharp)["watertight"]
