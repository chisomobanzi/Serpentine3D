"""A number asked for again opens on the one given last time, as Rhino's
prompts do: fillet at 2.5 once and the next fillet offers 2.5, and Enter
takes it. Kept for as long as the window or Document runs, like the
options, and only where the question is the same one: a default the
command worked out afresh (the size of what is held) stands."""

import pytest

import serpentine3d.commands  # noqa: F401  registers every command
from serpentine3d.commands import session_options as so
from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core import geometry as g
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui import capsule_model as cm


@pytest.fixture
def env():
    scene = Scene()
    selection = SelectionManager(scene)
    ctx = CommandContext(scene, selection, History(scene))
    ctx.echoes = []
    ctx.add_echo_listener(ctx.echoes.append)
    return scene, selection, CommandProcessor(ctx)


def _fillet_one_edge(scene, selection, proc, radius_text):
    box = scene.add(g.make_box((0, 0, 0), 10, 10, 10))
    selection.set_subobjects([(box.id, "edge", 0)])
    proc.run("filletedge")
    proc.provide_text("No")
    shown = proc.prompt_text()
    view = cm.running_from(proc)
    proc.provide_text(radius_text)
    return shown, view


def test_fillet_radius_opens_on_the_last_one(env):
    scene, selection, proc = env
    first, view = _fillet_one_edge(scene, selection, proc, "2.5")
    assert first.endswith("<1>") and view.placeholder == "1"
    assert not view.remembered
    again, view = _fillet_one_edge(scene, selection, proc, "")
    assert again.endswith("<2.5>"), again
    assert view.placeholder == "2.5"
    assert view.remembered, "the capsule marks it as yours"
    assert any("Filleted 1 edge" in m for m in proc.ctx.echoes), (
        "Enter took the remembered radius")


def test_a_dragged_distance_remembers_the_number_typed(env):
    """'Fillet radius for all edges (click, or type a number)' has no
    default of its own; once a number is typed it has one."""
    scene, selection, proc = env
    box = scene.add(g.make_box((0, 0, 0), 10, 10, 10))
    selection.set([box.id])
    proc.run("filletedge")
    assert "<" not in proc.prompt_text()
    proc.provide_text("1.5")
    other = scene.add(g.make_box((40, 0, 0), 10, 10, 10))
    selection.set([other.id])
    proc.run("filletedge")
    assert proc.prompt_text().endswith("<1.5>"), proc.prompt_text()
    assert cm.running_from(proc).placeholder == "1.5"
    proc.provide_text("")
    assert not proc.busy
    assert any("r=1.5" in m for m in proc.ctx.echoes)


def test_extrude_distance_reads_as_a_number_and_is_remembered(env):
    scene, selection, proc = env
    circle = scene.add(g.make_circle((0, 0, 0), 5))
    selection.set([circle.id])
    proc.run("extrude")
    assert proc.prompt_text().endswith("<10>"), (
        "the distance it offers, not the point it lands on")
    proc.provide_text("4")
    other = scene.add(g.make_circle((30, 0, 0), 5))
    selection.set([other.id])
    proc.run("extrude")
    assert proc.prompt_text().endswith("<4>"), proc.prompt_text()


def test_plain_numbers_are_remembered(env):
    scene, selection, proc = env
    curve = scene.add(g.make_line((0, 0, 0), (10, 0, 0)))
    for angle, expected in (("90", "360"), ("", "90")):
        selection.set([curve.id])
        proc.run("revolve")
        proc.provide_text("0,0,0")
        proc.provide_text("0,10,0")
        assert cm.running_from(proc).placeholder == expected
        proc.provide_text(angle)


def test_a_default_worked_out_afresh_stands():
    """Only the same question gets the old answer: when the command
    offers something different from last time, it knows something new."""
    ctx = CommandContext(Scene(), None, None)
    so.remember_value(ctx, "scale", "Factor", 1.0, 2.0)
    assert so.recall_value(ctx, "scale", "Factor", 1.0) == 2.0
    assert so.recall_value(ctx, "scale", "Factor", 3.0) is None
    assert so.recall_value(ctx, "scale", "Other", 1.0) is None


def test_each_document_keeps_its_own(env):
    scene, selection, proc = env
    _fillet_one_edge(scene, selection, proc, "3")
    other_scene = Scene()
    other_sel = SelectionManager(other_scene)
    other = CommandProcessor(CommandContext(other_scene, other_sel,
                                            History(other_scene)))
    shown, _view = _fillet_one_edge(other_scene, other_sel, other, "")
    assert shown.endswith("<1>")


def test_names_are_not_remembered(env):
    """A text prompt is a name or a note unless it says otherwise: the
    last object's name is no answer for the next one."""
    scene, selection, proc = env
    a = scene.add(g.make_box((0, 0, 0), 1, 1, 1))
    selection.set([a.id])
    proc.run("rename")
    proc.provide_text("Lid")
    b = scene.add(g.make_box((5, 0, 0), 1, 1, 1))
    selection.set([b.id])
    proc.run("rename")
    assert "Lid" not in proc.prompt_text()


def test_enter_alone_still_finishes_a_run_of_points(env):
    """A prompt where Enter means 'done' is never given a number."""
    _scene, _sel, proc = env
    proc.run("polyline")
    proc.provide_text("0,0,0")
    proc.provide_text("10,0,0")
    proc.provide_text("")
    assert not proc.busy
