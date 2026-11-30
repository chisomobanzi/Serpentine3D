"""Bringing the rest back leaves what was selected selected.

Hide, lock or isolate what is in the way, pick what was behind it, then
bring the rest back: the pick is the point of it, so it stays picked, a held
face or edge as much as a whole object. `show` kept whole objects (#199);
`unlockall`, `unisolate` and `showindetail` let go of everything, and `show`
of a held face or edge, being commands that change the model, which let go
of the selection when they end. None of them asks for a selection, so the
pick was never theirs to spend.
"""

import pytest

from serpentine3d.core import geometry as g
from serpentine3d.core.layout import DetailView, Layout
from serpentine3d.scripting import Document

WAYS = [("hide", "show"), ("hide", "unhide"), ("lock", "unlockall"),
        ("lock", "unlock"), ("isolate", "unisolate")]


def _scene():
    doc = Document()
    box = doc.add(g.make_box((0, 0, 0), 10, 10, 10), name="Box")
    curve = doc.add(g.make_line((1, 1, 1), (9, 9, 9)), name="Curve")
    other = doc.add(g.make_box((20, 0, 0), 5, 5, 5), name="Other")
    return doc, box, curve, other


def _put_the_box_away(doc, how, box, curve, other):
    if how == "isolate":
        doc.selection.set([curve.id, other.id])
    else:
        doc.selection.set([box.id])
    doc.run(how)


def _away(box):
    return not box.visible or box.locked


@pytest.mark.parametrize("away, back", WAYS)
def test_the_object_picked_stays_picked(away, back):
    doc, box, curve, other = _scene()
    _put_the_box_away(doc, away, box, curve, other)
    doc.selection.set([curve.id])
    doc.run(back)
    assert not _away(doc.scene.get(box.id))
    assert doc.selection.ids == [curve.id]


@pytest.mark.parametrize("away, back", WAYS)
def test_a_held_face_stays_held(away, back):
    doc, box, curve, other = _scene()
    _put_the_box_away(doc, away, box, curve, other)
    doc.selection.clear()
    doc.selection.set_subobjects([(other.id, "face", 2)])
    doc.run(back)
    assert doc.selection.ids == []
    assert doc.selection.subobjects == [(other.id, "face", 2)]


@pytest.mark.parametrize("away, back", WAYS)
def test_a_held_edge_stays_held_beside_a_picked_object(away, back):
    doc, box, curve, other = _scene()
    _put_the_box_away(doc, away, box, curve, other)
    doc.selection.set([curve.id])
    doc.selection.set_subobjects([(other.id, "edge", 3)])
    doc.run(back)
    assert doc.selection.ids == [curve.id]
    assert doc.selection.subobjects == [(other.id, "edge", 3)]


@pytest.mark.parametrize("away, back", WAYS)
def test_nothing_picked_picks_nothing(away, back):
    doc, box, curve, other = _scene()
    _put_the_box_away(doc, away, box, curve, other)
    doc.selection.clear()
    doc.run(back)
    assert doc.selection.ids == []
    assert doc.selection.subobjects == []


@pytest.mark.parametrize("away, back", WAYS)
def test_undo_puts_it_away_again(away, back):
    doc, box, curve, other = _scene()
    _put_the_box_away(doc, away, box, curve, other)
    doc.selection.set([curve.id])
    doc.run(back)
    doc.history.undo()
    assert _away(doc.scene.get(box.id))


# -- inside a detail on a sheet ----------------------------------------------

@pytest.fixture
def detail(env):
    """A sheet's detail with the box hidden in it, the command inside it."""
    from tests.conftest import StubViewport

    scene, sel, hist, ctx, proc = env
    box = scene.add(g.make_box((0, 0, 0), 10, 10, 10), name="Box")
    curve = scene.add(g.make_line((1, 1, 1), (9, 9, 9)), name="Curve")
    other = scene.add(g.make_box((20, 0, 0), 5, 5, 5), name="Other")
    view = DetailView()
    lay = Layout(name="Sheet")
    lay.details.append(view)
    scene.layouts.append(lay)

    class Pane(StubViewport):
        def update(self):
            pass

    pane = Pane("sheet")
    pane.layout_view.entered_detail = view.id
    pane.layout_view._entered = lambda: view
    ctx.viewport = pane
    sel.set([box.id])
    proc.run("hideindetail")
    assert view.hidden_objects == [box.id]
    return env, view, box, curve, other


def test_showindetail_leaves_the_object_picked_picked(detail):
    (scene, sel, hist, ctx, proc), view, box, curve, other = detail
    sel.set([curve.id])
    proc.run("showindetail")
    assert view.hidden_objects == []
    assert sel.ids == [curve.id]


def test_showindetail_leaves_a_held_face_held(detail):
    (scene, sel, hist, ctx, proc), view, box, curve, other = detail
    sel.clear()
    sel.set_subobjects([(other.id, "face", 2)])
    proc.run("showindetail")
    assert sel.subobjects == [(other.id, "face", 2)]


def test_showindetail_with_nothing_picked_picks_nothing(detail):
    (scene, sel, hist, ctx, proc), view, box, curve, other = detail
    sel.clear()
    proc.run("showindetail")
    assert sel.ids == []
    assert sel.subobjects == []


def test_undo_hides_it_in_the_detail_again(detail):
    (scene, sel, hist, ctx, proc), view, box, curve, other = detail
    sel.set([curve.id])
    proc.run("showindetail")
    hist.undo()
    again = next(d for d in scene.layouts[0].details if d.id == view.id)
    assert again.hidden_objects == [box.id]
