"""The capsule floats over the panes, one for all of them, at the bottom
of the whole viewing area: makers when nothing is held, commands for what
is held, the running command's question, and a sliver while any view
moves."""

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

from serpentine3d.core import geometry as g


@pytest.fixture
def windows(tmp_path, monkeypatch, _qapp):
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    monkeypatch.setenv("SERP3D_AUTOSAVE_DIR", str(tmp_path / "autosave"))
    opened = []

    def open_window():
        from serpentine3d.app import MainWindow

        window = MainWindow()
        opened.append(window)
        window.resize(1400, 900)
        window.show()
        window.viewport.resize(1000, 640)
        _qapp.processEvents()
        window.capsule.refresh_now()
        return window

    yield open_window
    for window in opened:
        window.processor.cancel()
        window.mark_saved()
        window.close()


def _settle(window):
    QApplication.processEvents()
    window.capsule.refresh_now()


def _named(window, name):
    return [w for w in window.capsule.widget.findChildren(QAbstractButton)
            + window.capsule.widget.findChildren(QLabel)
            if w.objectName() == name and not w.isHidden()]


def _texts(window, name):
    return [w.accessibleName() or w.text() for w in _named(window, name)]


def _click(window, name, text):
    hits = [w for w in _named(window, name)
            if (w.accessibleName() or w.text()) == text]
    assert hits, f"no {name} {text!r} in {_texts(window, name)}"
    hits[0].click()
    _settle(window)


def _in_area(window, pane) -> QRect:
    return QRect(pane.mapTo(window.viewport_area, QPoint(0, 0)), pane.size())


def _panes(window) -> QRect:
    """Where the panes draw, all of them together, in the viewing area."""
    frame = QRect()
    for pane in window.all_viewports():
        frame = frame.united(_in_area(window, pane))
    return frame


def _sits_bottom_centre(window):
    capsule = window.capsule.widget
    assert capsule.parent() is window.viewport_area and capsule.isVisible()
    frame = _panes(window)
    middle = capsule.geometry().center().x()
    assert abs(middle - frame.center().x()) <= 3, "the middle of them all"
    assert 0 <= frame.bottom() - capsule.geometry().bottom() < 40


def test_in_one_view_it_floats_bottom_centre(windows):
    window = windows()
    window.command_line.run_command("1view")
    _settle(window)
    _sits_bottom_centre(window)


def test_in_four_views_it_sits_once_below_them_all(windows):
    """Not at the foot of the pane you happen to work in, which in four
    views is the middle of the window."""
    window = windows()
    window.command_line.run_command("4view")
    _settle(window)
    assert len(window.all_viewports()) == 4
    _sits_bottom_centre(window)
    own = _in_area(window, window.active_viewport)
    capsule = window.capsule.widget.geometry()
    assert not own.contains(capsule), "below all four, not inside one"


def test_holding_nothing_it_offers_the_nine_makers(windows):
    window = windows()
    assert _texts(window, "capsuleMaker") == [
        "Line", "Polyline", "Curve", "Circle", "Rectangle", "Polygon",
        "Box", "Sphere", "Cylinder"]
    _click(window, "capsuleMaker", "Circle")
    assert window.processor.active.name == "circle"


def test_holding_curves_it_names_them_and_offers_their_commands(windows):
    window = windows()
    a = window.scene.add(g.make_line((0, 0, 0), (10, 0, 0)))
    b = window.scene.add(g.make_line((0, 10, 2), (10, 10, 2)))
    window.selection.set([a.id, b.id])
    _settle(window)
    assert _texts(window, "capsuleHeld") == ["2 curves"]
    verbs = _texts(window, "capsuleVerb")
    assert verbs[:3] == ["Extrude", "Loft", "Sweep 1 rail"]
    before = len(window.scene.objects)
    _click(window, "capsuleVerb", "Loft")
    assert len(window.scene.objects) == before + 1, "the held pair lofted"
    assert window.scene.all()[-1].kind == "surface"


def test_a_running_command_shows_its_question_and_takes_answers(windows):
    window = windows()
    box = window.scene.add(g.make_box((0, 0, 0), 10, 10, 10))
    window.selection.set_subobjects([(box.id, "edge", 0)])
    _settle(window)
    _click(window, "capsuleVerb", "Fillet edges")
    assert _texts(window, "capsuleTitle") == ["Fillet edges"]
    assert _texts(window, "capsuleAnswer") == ["No", "Yes"]
    _click(window, "capsuleAnswer", "No")
    assert "radius" in window.processor.request.prompt.lower()
    assert _named(window, "capsuleField"), "a value box for the radius"
    assert _texts(window, "capsuleAccept") == ["OK"]
    _click(window, "capsuleCancel", "Cancel")
    assert not window.processor.busy


def test_the_value_box_offers_your_last_radius(windows):
    window = windows()
    for typed in ("2.5", None):
        box = window.scene.add(g.make_box((0, 0, 0), 10, 10, 10))
        window.selection.set_subobjects([(box.id, "edge", 0)])
        _settle(window)
        _click(window, "capsuleVerb", "Fillet edges")
        _click(window, "capsuleAnswer", "No")
        field, = _named(window, "capsuleField")
        if typed is not None:
            assert field.text() == "1" and not field.property("remembered")
            window.command_line.input.setText(typed)
            window.command_line.submit_input()
            _settle(window)
            assert not window.processor.busy
    assert field.text() == "2.5"
    assert field.property("remembered"), "warmer: it is yours"
    assert "last value" in field.toolTip()
    _click(window, "capsuleAccept", "OK")
    assert not window.processor.busy


def test_typing_shows_in_the_capsule_where_you_are_looking(windows):
    window = windows()
    window.command_line.run_command("circle")
    _settle(window)
    window.command_line.input.setText("5,5,0")
    _settle(window)
    field, = _named(window, "capsuleField")
    assert field.text() == "5,5,0"


def test_it_stays_put_whichever_pane_you_work_in(windows):
    window = windows()
    window.command_line.run_command("4view")
    _settle(window)
    for pane in window.all_viewports():
        # at the foot of them all, whichever is active; not to the pixel,
        # since the panels beside the panes can take a few pixels more
        # or less for another pane, and the capsule keeps to the middle
        window._set_active_viewport(pane)
        _settle(window)
        _sits_bottom_centre(window)
    other = next(vp for vp in window.all_viewports()
                 if vp is not window.viewport)
    other.parentWidget().close()            # a pane shut with its x
    _settle(window)
    _sits_bottom_centre(window)
    window.command_line.run_command("1view")
    _settle(window)
    _sits_bottom_centre(window)


def test_it_shrinks_while_the_view_moves_and_comes_back(windows):
    window = windows()
    window.capsule.set_mode("auto")      # "Shrinks while you orbit"
    window.capsule.finish_animation()
    full = window.capsule.widget.height()
    window.active_viewport.cameraMoved.emit()
    window.capsule.finish_animation()
    assert window.capsule.widget.height() < full / 3
    window.capsule.settle_now()
    window.capsule.finish_animation()
    assert window.capsule.widget.height() == full


def test_turning_any_pane_makes_way_not_just_the_active_one(windows):
    """It may sit over any of them, so any of them turning moves it."""
    window = windows()
    window.command_line.run_command("4view")
    _settle(window)
    window.capsule.set_mode("auto")
    window.capsule.finish_animation()
    full = window.capsule.widget.height()
    for pane in window.all_viewports():
        if pane is window.active_viewport:
            continue
        pane.cameraMoved.emit()
        window.capsule.finish_animation()
        assert window.capsule.widget.height() < full / 3
        window.capsule.settle_now()
        window.capsule.finish_animation()
        assert window.capsule.widget.height() == full


def test_more_is_a_short_menu_of_families(windows):
    """Sixty commands in one list is the strip again, sideways: ⋯ shows
    the families, each opening its own list."""
    window = windows()
    box = window.scene.add(g.make_box((0, 0, 0), 10, 10, 10))
    window.selection.set([box.id])
    _settle(window)
    menu = window.capsule._more_menu(window.capsule._held)
    top = [a for a in menu.actions() if not a.isSeparator()]
    assert len(top) <= 9
    families = [a.text() for a in top if a.menu() is not None
                and a.text() != "Boolean"]
    assert families[:2] == ["Surfaces and solids", "Transform"]
    transform, = [a.menu() for a in top if a.text() == "Transform"]
    assert "Mirror" in [a.text() for a in transform.actions()]
    assert top[-1].text() == "Library…"


def test_on_a_sheet_it_steps_aside_until_a_command_runs(windows):
    """Bare paper takes text, dimensions and hatches, not boxes: the
    makers would only be refused there. A running command still shows."""
    from serpentine3d.core.layout import Layout
    window = windows()
    window.scene.layouts = [Layout(name="Plan", paper_w=420.0,
                                   paper_h=297.0)]
    window.scene.notify()
    window.switch_space(window.scene.layouts[0].id)
    _settle(window)
    assert window.ctx.on_bare_paper()
    capsule = window.capsule.widget
    assert capsule is None or not capsule.isVisible()
    window.command_line.run_command("text")
    _settle(window)
    assert window.capsule.widget.isVisible()
    assert _texts(window, "capsuleTitle") == ["Text"]
    window.processor.cancel()
    window.switch_space("model")
    _settle(window)
    assert window.capsule.widget.isVisible()
