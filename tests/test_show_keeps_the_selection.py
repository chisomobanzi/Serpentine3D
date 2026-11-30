"""Show leaves what was selected selected.

Hide the box to get at the curve inside it, pick the curve, show the box
again: the curve is still picked, as in Rhino. Show used to drop it, being
a command that changes the model, and those let go of the selection when
they end.
"""

from serpentine3d.core import geometry as g
from serpentine3d.scripting import Document


def _scene():
    doc = Document()
    box = doc.add(g.make_box((0, 0, 0), 10, 10, 10), name="Box")
    curve = doc.add(g.make_line((1, 1, 1), (9, 9, 9)), name="Curve")
    return doc, box, curve


def test_the_curve_picked_while_the_box_was_hidden_stays_picked():
    doc, box, curve = _scene()
    doc.selection.set([box.id])
    doc.run("hide")
    doc.selection.set([curve.id])
    doc.run("show")
    assert doc.scene.get(box.id).visible
    assert doc.selection.ids == [curve.id]


def test_show_with_nothing_picked_picks_nothing():
    doc, box, _curve = _scene()
    doc.selection.set([box.id])
    doc.run("hide")
    doc.selection.clear()
    doc.run("show")
    assert doc.selection.ids == []


def test_unhide_is_the_same():
    doc, box, curve = _scene()
    doc.selection.set([box.id])
    doc.run("hide")
    doc.selection.set([curve.id])
    doc.run("unhide")
    assert doc.selection.ids == [curve.id]


def test_undo_still_hides_it_again():
    doc, box, curve = _scene()
    doc.selection.set([box.id])
    doc.run("hide")
    doc.selection.set([curve.id])
    doc.run("show")
    doc.history.undo()
    assert not doc.scene.get(box.id).visible
