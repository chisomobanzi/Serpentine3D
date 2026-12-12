"""The capsule sits at the bottom of the panes, or on their left, right or
top edge: dragged there, or chosen under View › Capsule › Position. On a
side it stands upright, a column rather than a row, and its menus open
away from the edge it is on. The edges are those of all the panes
together, not of whichever one you work in."""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

from serpentine3d.core import geometry as g
from serpentine3d.ui.capsule import nearest_edge

EDGES = ["Bottom", "Left", "Right", "Top"]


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
        _settle(window)
        return window

    yield open_window
    for window in opened:
        window.processor.cancel()
        window.mark_saved()
        window.close()


def _settle(window):
    QApplication.processEvents()
    window.capsule.refresh_now()
    window.capsule.finish_animation()


def _put(window, label):
    action, = [a for a in window.capsule.edge_actions if a.text() == label]
    action.trigger()
    _settle(window)


def _named(window, name):
    return [w for w in window.capsule.widget.findChildren(QAbstractButton)
            + window.capsule.widget.findChildren(QLabel)
            if w.objectName() == name and not w.isHidden()]


def _at(widget, ancestor):
    return widget.mapTo(ancestor, QPoint(0, 0))


def _pill(window):
    """Where the pill is drawn, in the panes' frame (see `_panes`)."""
    capsule = window.capsule
    return capsule.pill.translated(
        QPointF(capsule.widget.pos() - _panes(window).topLeft()))


def _panes(window) -> QRect:
    """Where the panes draw, all of them together, in the viewing area:
    below their title bars, so a capsule on top does not sit on them."""
    area = window.viewport_area
    frame = QRect()
    for pane in window.all_viewports():
        frame = frame.united(QRect(pane.mapTo(area, QPoint(0, 0)),
                                   pane.size()))
    return frame


def test_view_capsule_has_a_position_for_each_edge(windows):
    window = windows()
    where = window._capsule_position_menu
    assert where.title() == "Position"
    assert where.menuAction() in window._capsule_menu.actions()
    assert [a.text() for a in where.actions()] == EDGES
    assert [a.text() for a in where.actions() if a.isChecked()] == ["Bottom"]


def test_on_the_left_it_stands_upright_at_the_middle_of_the_edge(windows):
    window = windows()
    _put(window, "Left")
    pane = _panes(window)
    pill = _pill(window)
    assert pill.height() > pill.width(), "a column, not a row"
    assert 0 < pill.left() <= 20, "against the left edge"
    assert abs(pill.center().y() - pane.height() / 2) <= 3
    checked = [a.text() for a in window.capsule.edge_actions
               if a.isChecked()]
    assert checked == ["Left"]
    assert windows().capsule.edge == "left", "the choice is kept"


def test_on_the_right_it_keeps_to_the_right_edge(windows):
    window = windows()
    _put(window, "Right")
    pane = _panes(window)
    pill = _pill(window)
    assert pill.height() > pill.width()
    assert 0 < pane.width() - pill.right() <= 20
    assert abs(pill.center().y() - pane.height() / 2) <= 3


def test_at_the_top_it_is_a_row_again(windows):
    window = windows()
    _put(window, "Top")
    pane = _panes(window)
    pill = _pill(window)
    assert pill.width() > pill.height()
    assert 0 < pill.top() <= 20, "below the panes' title bars"
    assert abs(pill.center().x() - pane.width() / 2) <= 3


def test_upright_it_lists_the_commands_one_under_another(windows):
    window = windows()
    a = window.scene.add(g.make_line((0, 0, 0), (10, 0, 0)))
    b = window.scene.add(g.make_line((0, 5, 0), (10, 5, 0)))
    window.selection.set([a.id, b.id])
    _put(window, "Left")
    capsule = window.capsule.widget
    verbs = _named(window, "capsuleVerb")
    assert len(verbs) >= 3
    tops = [_at(v, capsule).y() for v in verbs]
    assert tops == sorted(tops) and len(set(tops)) == len(tops)
    widths = {v.width() for v in verbs}
    assert len(widths) == 1, "one column, every button as wide"
    label, = _named(window, "capsuleHeld")
    assert _at(label, capsule).y() < tops[0], "what you hold heads it"
    middle = _at(verbs[0], capsule).x() + verbs[0].width() / 2
    for name in ("capsulePlus", "capsuleMore"):
        icon, = _named(window, name)
        assert abs(_at(icon, capsule).x() + icon.width() / 2 - middle) <= 1, (
            f"{name} in the middle of the column")
    loft, = [v for v in verbs if v.text() == "Loft"]
    loft.click()
    _settle(window)
    assert any(o.kind == "surface" for o in window.scene.objects.values())


def test_upright_a_running_command_stacks_its_question(windows):
    window = windows()
    _put(window, "Right")
    box = window.scene.add(g.make_box((0, 0, 0), 10, 10, 10))
    window.selection.set_subobjects([(box.id, "edge", 0)])
    _settle(window)
    window.command_line.run_command("filletedge")
    _settle(window)
    window.processor.provide_text("No")
    _settle(window)
    capsule = window.capsule.widget
    title, = _named(window, "capsuleTitle")
    field, = _named(window, "capsuleField")
    accept, = _named(window, "capsuleAccept")
    ys = [_at(w, capsule).y() for w in (title, field, accept)]
    assert ys == sorted(ys) and len(set(ys)) == 3, "one under another"
    prompt, = _named(window, "capsulePrompt")
    assert prompt.text() == "Fillet radius" and prompt.wordWrap()
    accept.click()
    _settle(window)
    assert not window.processor.busy


def test_a_short_side_puts_what_does_not_fit_under_more(windows):
    window = windows()
    box = window.scene.add(g.make_box((0, 0, 0), 10, 10, 10))
    window.selection.set([box.id])
    _put(window, "Left")
    window.viewport_area.setMaximumHeight(320)   # a short window's panes
    _settle(window)
    pane = _panes(window)
    assert pane.height() <= 320
    assert window.capsule.widget.height() <= pane.height()
    assert window.capsule._overflow, "the rest wait under ⋯"
    assert _named(window, "capsuleMore")


def test_a_sliver_on_a_side_is_upright_too(windows):
    window = windows()
    _put(window, "Left")
    window.capsule.collapse()
    window.capsule.finish_animation()
    pill = _pill(window)
    assert pill.height() > pill.width() * 4


def test_menus_open_away_from_the_edge(windows):
    window = windows()
    capsule = window.capsule
    box = window.scene.add(g.make_box((0, 0, 0), 10, 10, 10))
    window.selection.set([box.id])
    size = QSize(200, 300)
    for label, check in (
            ("Left", lambda at, r: at.x() > r.right()),
            ("Right", lambda at, r: at.x() + size.width() < r.left()),
            ("Top", lambda at, r: at.y() > r.bottom()),
            ("Bottom", lambda at, r: at.y() + size.height() < r.top())):
        _put(window, label)
        more, = _named(window, "capsuleMore")
        r = more.rect().translated(more.mapToGlobal(QPoint(0, 0)))
        assert check(capsule._popup_at(more, size), r), label


def _mouse(widget, kind, global_at, buttons):
    local = QPointF(widget.mapFromGlobal(global_at))
    QApplication.sendEvent(widget, QMouseEvent(
        kind, local, QPointF(global_at), Qt.MouseButton.LeftButton, buttons,
        Qt.KeyboardModifier.NoModifier))


def _drag(window, to_in_panes):
    capsule = window.capsule.widget
    start = capsule.mapToGlobal(capsule.rect().center())
    end = window.viewport_area.mapToGlobal(
        to_in_panes + _panes(window).topLeft())
    left = Qt.MouseButton.LeftButton
    _mouse(capsule, QEvent.Type.MouseButtonPress, start, left)
    middle = (start + end) / 2
    _mouse(capsule, QEvent.Type.MouseMove, middle, left)
    _mouse(capsule, QEvent.Type.MouseMove, end, left)
    _mouse(capsule, QEvent.Type.MouseButtonRelease, end,
           Qt.MouseButton.NoButton)
    _settle(window)


def test_dragging_it_to_an_edge_puts_it_there(windows):
    """Edges of all the panes: in four views, a drop near the middle of the
    window is near no edge of theirs, however near one of the active pane's
    it is."""
    window = windows()
    pane = _panes(window)
    w, h = pane.width(), pane.height()
    for to, edge in ((QPoint(15, h // 2), "left"),
                     (QPoint(w - 15, h // 3), "right"),
                     (QPoint(w // 2, 10), "top"),
                     (QPoint(w // 3, h - 10), "bottom")):
        _drag(window, to)
        assert window.capsule.edge == edge
    assert [a.text() for a in window.capsule.edge_actions
            if a.isChecked()] == ["Bottom"]


def test_the_nearest_edge_is_where_the_mouse_lets_go():
    assert nearest_edge(1000, 600, 40, 300) == "left"
    assert nearest_edge(1000, 600, 960, 100) == "right"
    assert nearest_edge(1000, 600, 500, 30) == "top"
    assert nearest_edge(1000, 600, 300, 580) == "bottom"
