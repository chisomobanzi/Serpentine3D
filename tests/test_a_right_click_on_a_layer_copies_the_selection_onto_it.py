"""Right-click a layer and copy what is selected onto it.

The sibling of "Move N objects to Walls": the same menu, the same target (the
row under the pointer), but the originals stay where they are and the copies
land on the layer. Like Move it is always offered so it can be found, greyed
when there is nothing it could do, one undo step, and it leaves the
selection on the originals.

Unlike Move, an object already on the layer can still be copied onto it:
that is a duplicate in place, which is a thing people do.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from serpentine3d.core import geometry as g
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui.layers_panel import LayersPanel


@pytest.fixture
def env():
    if not QApplication.instance():
        QApplication([])
    scene = Scene()
    selection = SelectionManager(scene)
    history = History(scene)
    panel = LayersPanel(scene, history, selection=selection)
    panel.resize(400, 300)
    walls = scene.layers.create("Walls")
    roof = scene.layers.create("Roof")
    a = scene.add(g.make_box((0, 0, 0), 1, 1, 1), name="A", layer_id=walls.id)
    b = scene.add(g.make_box((5, 0, 0), 1, 1, 1), name="B", layer_id=walls.id)
    scene.notify()
    QApplication.processEvents()
    try:
        yield scene, selection, history, panel, walls, roof, a, b
    finally:
        panel.deleteLater()
        QApplication.processEvents()


def _entry(menu):
    hits = [x for x in menu.actions()
            if not x.isSeparator() and x.text().startswith("Copy")]
    assert len(hits) == 1, [x.text() for x in menu.actions()]
    return hits[0]


def test_the_entry_says_what_it_will_do(env):
    _scene, sel, _h, panel, _walls, roof, a, b = env
    sel.set([a.id, b.id])

    entry = _entry(panel._menu_for(roof.id))

    assert entry.text() == "Copy 2 objects to Roof"
    assert entry.isEnabled()


def test_one_object_is_not_plural(env):
    _scene, sel, _h, panel, _walls, roof, a, _b = env
    sel.set([a.id])

    assert _entry(panel._menu_for(roof.id)).text() == "Copy 1 object to Roof"


def test_triggering_it_copies_the_selection_onto_that_layer(env):
    scene, sel, _h, panel, walls, roof, a, b = env
    sel.set([a.id, b.id])

    _entry(panel._menu_for(roof.id)).trigger()

    assert len(scene.all()) == 4
    assert scene.get(a.id).layer_id == walls.id
    assert scene.get(b.id).layer_id == walls.id
    copies = [o for o in scene.all() if o.id not in (a.id, b.id)]
    assert len(copies) == 2
    assert all(c.layer_id == roof.id for c in copies)


def test_the_selection_stays_on_the_originals(env):
    _scene, sel, _h, panel, _walls, roof, a, b = env
    sel.set([a.id, b.id])

    _entry(panel._menu_for(roof.id)).trigger()

    assert sel.ids == [a.id, b.id]


def test_it_is_one_undo_step(env):
    scene, sel, history, panel, _walls, roof, a, b = env
    sel.set([a.id, b.id])
    _entry(panel._menu_for(roof.id)).trigger()

    history.undo()

    assert {o.id for o in scene.all()} == {a.id, b.id}


def test_with_nothing_selected_it_is_there_but_greyed(env):
    _scene, sel, _h, panel, _walls, roof, _a, _b = env
    sel.clear()

    entry = _entry(panel._menu_for(roof.id))

    assert entry.text() == "Copy to layer"
    assert not entry.isEnabled()


def test_copying_onto_the_layer_they_are_on_is_a_duplicate_in_place(env):
    scene, sel, _h, panel, walls, _roof, a, b = env
    sel.set([a.id, b.id])

    entry = _entry(panel._menu_for(walls.id))
    entry.trigger()

    assert entry.isEnabled()
    assert len(scene.all()) == 4
    assert all(o.layer_id == walls.id for o in scene.all())


def test_the_target_is_the_row_under_the_pointer(env):
    scene, sel, _h, panel, _walls, roof, a, _b = env
    sel.set([a.id])

    _entry(panel._menu_for(roof.id)).trigger()

    copy = [o for o in scene.all() if o.id not in (a.id, _b.id)][0]
    assert copy.layer_id == roof.id


def test_a_panel_built_without_a_selection_offers_no_such_entry():
    if not QApplication.instance():
        QApplication([])
    scene = Scene()
    panel = LayersPanel(scene, History(scene))
    roof = scene.layers.create("Roof")
    scene.notify()
    QApplication.processEvents()

    texts = [x.text() for x in panel._menu_for(roof.id).actions()]

    assert not any(t.startswith("Copy") for t in texts)
    panel.deleteLater()
    QApplication.processEvents()
