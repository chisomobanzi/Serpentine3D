"""While a command runs, the capsule carries its question: the prompt, a
value box with the default waiting in it, the options and answers as
chips, and Done when Enter would finish something."""

import pytest

import serpentine3d.commands  # noqa: F401  registers every command
from serpentine3d.commands.base import (CommandContext, CommandProcessor,
                                        OptionReq)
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
    return scene, selection, CommandProcessor(ctx)


def test_nothing_running_has_no_view(env):
    _scene, _sel, proc = env
    assert cm.running_from(proc) is None


def test_a_point_prompt_takes_typing_and_offers_its_words(env):
    _scene, _sel, proc = env
    proc.run("circle")
    view = cm.running_from(proc)
    assert view.title == "Circle"
    assert view.field == "point"
    assert "<" not in view.prompt and "(" not in view.prompt, (
        "the words and default go in chips and the box, not the sentence")
    assert view.accept == ""


def test_a_polyline_with_points_down_can_be_finished(env):
    _scene, _sel, proc = env
    proc.run("polyline")
    proc.provide_text("0,0,0")
    proc.provide_text("10,0,0")
    view = cm.running_from(proc)
    assert view.accept == "Done"


def test_held_edges_fillet_asks_chain_then_radius(env):
    scene, selection, proc = env
    box = scene.add(g.make_box((0, 0, 0), 10, 10, 10))
    selection.set_subobjects([(box.id, "edge", 0)])
    proc.run("filletedge")
    view = cm.running_from(proc)
    assert view.title == "Fillet edges"
    assert view.answers == ("No", "Yes") and view.default_answer == "No"
    assert view.field == "" and view.accept == ""

    proc.provide_text("No")
    view = cm.running_from(proc)
    assert view.prompt == "Fillet radius", (
        "the typing help in brackets goes to the tooltip, not the pill")
    assert "u:r" in view.detail
    assert view.field == "text"
    assert view.placeholder == "1", "the value Enter would use"
    assert view.accept == "OK"


def test_a_selection_prompt_counts_and_finishes(env):
    scene, _sel, proc = env
    a = scene.add(g.make_line((0, 0, 0), (10, 0, 0)))
    b = scene.add(g.make_line((0, 5, 0), (10, 5, 0)))
    proc.run("loft")
    view = cm.running_from(proc)
    assert view.field == "" and view.accept == ""
    assert ("Style", "Normal") in view.options
    proc.click_object(a.id)
    assert cm.running_from(proc).accept == "", "loft wants two"
    proc.click_object(b.id)
    view = cm.running_from(proc)
    assert view.picked == 2
    assert view.accept == "Done"


def test_a_number_default_reads_without_a_trailing_zero(env):
    scene, selection, proc = env
    curve = scene.add(g.make_line((0, 0, 0), (10, 0, 0)))
    selection.set([curve.id])
    proc.run("revolve")
    proc.provide_text("0,0,0")
    proc.provide_text("0,10,0")
    view = cm.running_from(proc)
    assert view.field == "number"
    assert view.placeholder == "360"
    assert view.accept == "OK"


def test_a_question_with_a_window_of_its_own_is_answered_there(env):
    """A path has its file chooser, typography its editor: a minimised
    capsule has nothing to open for. A point or a number it does."""
    _scene, _sel, proc = env
    proc.run("pictureframe")
    if isinstance(proc.request, OptionReq):
        proc.provide_text("Add")
    assert cm.running_from(proc) is not None
    assert cm.answered_elsewhere(proc), proc.request
    proc.cancel()
    proc.run("circle")
    assert not cm.answered_elsewhere(proc)
    proc.cancel()
    assert not cm.answered_elsewhere(proc), "nothing running asks nothing"
