"""The capsule offers a Sub-D's own tools: a held Sub-D face is extruded,
inset and bridged, not pushed and pulled like a solid's, and a Sub-D in
hand turns smooth or boxy, reflects, thickens or becomes NURBS (#75)."""

import serpentine3d.commands  # noqa: F401  registers every command
from serpentine3d.core import geometry as g
from serpentine3d.core import subd_build as sb
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui import capsule_model as cm


def _commands(held):
    return [v.command for v in cm.verbs_for(held)]


def test_a_held_subd_face_offers_subd_tools_and_a_solids_does_not():
    scene = Scene()
    sd = scene.add(sb.box((0, 0, 0), (2, 2, 2), (1, 1, 1)))
    bx = scene.add(g.make_box((5, 0, 0), 1, 1, 1))
    sel = SelectionManager(scene)
    sel.set_subobjects([(sd.id, "face", 0)])
    held = cm.held_from(sel)
    assert held.label == "1 Sub-D face"
    assert "extrudesubd" in _commands(held)
    assert "pushpull" not in _commands(held)
    sel.set_subobjects([(bx.id, "face", 0)])
    assert "pushpull" in _commands(cm.held_from(sel))


def test_held_subd_edges_and_vertices_have_their_own_tools():
    scene = Scene()
    sd = scene.add(sb.box((0, 0, 0), (2, 2, 2), (1, 1, 1)))
    sel = SelectionManager(scene)
    sel.set_subobjects([(sd.id, "edge", 0), (sd.id, "edge", 1)])
    assert {"insertedge", "bevel"} <= set(_commands(cm.held_from(sel)))
    sel.set_subobjects([(sd.id, "vertex", 3)])
    held = cm.held_from(sel)
    assert held.label == "1 Sub-D vertex"
    assert "crease" in _commands(held)


def test_a_subd_in_hand_offers_its_own_row():
    scene = Scene()
    sd = scene.add(sb.sphere((0, 0, 0), 2.0))
    sel = SelectionManager(scene)
    sel.set([sd.id])
    held = cm.held_from(sel)
    assert held.label == "1 Sub-D"
    row = _commands(held)
    assert row[:4] == ["subddisplaytoggle", "reflect", "offsetsubd",
                       "tonurbs"]
    more = [v.command for _f, verbs in cm.more_for(held) for v in verbs]
    assert "area" in more and "volume" in more


def test_plus_offers_the_subd_primitives():
    families = dict(cm.more_for(cm.Held("nothing", 0)))
    assert [m.command for m in families[cm.MAKE_SUBD]][:2] == [
        "subdbox", "subdsphere"]
