"""Tracking a point: rest on a snap, or tap Ctrl.

Resting is the gesture every CAD program shares, so it needs no learning;
a tap of Ctrl (Felix's #156) tracks a spot at once, wherever a click would
land, and a double tap clears them all. Ctrl already means other things
while a point is wanted, so most of what can go wrong is a tap heard where
nobody tapped: Ctrl+Z, the Ctrl+click elevator, Ctrl held and let go.
"""

import json

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from serpentine3d.core import geometry as g
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui import ctrl_tap

CTRL = Qt.KeyboardModifier.ControlModifier


def _viewport(base=None, scene=None):
    QApplication.instance() or QApplication([])
    from serpentine3d.ui.viewport import Viewport
    scene = scene or Scene()
    vp = Viewport(scene, SelectionManager(scene))
    vp.resize(800, 600)
    vp.camera.set_standard_view("top")
    vp.camera.distance = 100.0
    vp.camera.target = np.zeros(3)
    vp.set_point_mode(True)
    vp.snap_base = base
    return vp


def _pixel(vp, point):
    scr = vp.camera.project(np.asarray([point], float), vp.width(),
                            vp.height())[0]
    return float(scr[0]), float(scr[1])


def _rest(vp, point, nudge=(2.0, 1.0)):
    """Bring the cursor to rest by a point, and let the rest run out."""
    px, py = _pixel(vp, point)
    pos = QPointF(px + nudge[0], py + nudge[1])
    vp.world_point_at(pos.x(), pos.y())
    vp._note_rest(pos)
    vp._rested()


@pytest.fixture
def no_keys(monkeypatch):
    held = {"mods": Qt.KeyboardModifier.NoModifier}
    monkeypatch.setattr(QApplication, "queryKeyboardModifiers",
                        staticmethod(lambda: held["mods"]))
    return held


def _slanted():
    scene = Scene()
    scene.add(g.make_line((10.0, 5.0, 0.0), (34.0, 23.0, 0.0)), name="l")
    return scene


# -- resting ---------------------------------------------------------------

def test_resting_on_an_end_tracks_it_with_the_way_the_line_carries_on(no_keys):
    vp = _viewport(scene=_slanted())
    _rest(vp, (34.0, 23.0, 0.0))
    [t] = vp.snaps.guides.tracked
    assert t.point == pytest.approx((34.0, 23.0, 0.0))
    assert t.kind == "end"
    assert t.exts[0] == pytest.approx((0.8, 0.6, 0.0))


def test_a_cursor_that_moves_on_before_the_rest_ends_tracks_nothing(no_keys):
    vp = _viewport(scene=_slanted())
    px, py = _pixel(vp, (34.0, 23.0, 0.0))
    vp.world_point_at(px + 2, py)
    vp._note_rest(QPointF(px + 2, py))
    far = QPointF(px + 120, py + 80)
    vp.world_point_at(far.x(), far.y())
    vp._note_rest(far)
    vp._rested()
    assert vp.snaps.guides.tracked == []


def test_resting_on_a_tracked_point_keeps_it(no_keys):
    vp = _viewport(scene=_slanted())
    _rest(vp, (34.0, 23.0, 0.0))
    _rest(vp, (34.0, 23.0, 0.0), nudge=(1.0, 2.0))
    assert len(vp.snaps.guides.tracked) == 1


def test_the_last_point_is_never_tracked_twice(no_keys):
    vp = _viewport(base=(34.0, 23.0, 0.0), scene=_slanted())
    _rest(vp, (34.0, 23.0, 0.0))
    assert vp.snaps.guides.tracked == []


def test_resting_does_nothing_when_switched_off(no_keys):
    vp = _viewport(scene=_slanted())
    vp.snaps.guides.rest = False
    _rest(vp, (34.0, 23.0, 0.0))
    assert vp.snaps.guides.tracked == []


def test_resting_with_alt_held_does_nothing(no_keys):
    vp = _viewport(scene=_slanted())
    no_keys["mods"] = Qt.KeyboardModifier.AltModifier
    _rest(vp, (34.0, 23.0, 0.0))
    assert vp.snaps.guides.tracked == []


def test_resting_on_an_edge_lends_its_direction(no_keys):
    vp = _viewport(base=(-30.0, -20.0, 0.0), scene=_slanted())
    _rest(vp, (16.0, 9.5, 0.0), nudge=(0.0, 0.0))
    assert vp.snaps.guides.borrowed is not None
    d = np.asarray(vp.snaps.guides.borrowed)
    assert abs(np.cross(d, (0.8, 0.6, 0.0))[2]) < 1e-6


def test_the_rest_ring_shows_while_the_cursor_waits(no_keys):
    vp = _viewport(scene=_slanted())
    px, py = _pixel(vp, (34.0, 23.0, 0.0))
    vp.world_point_at(px + 2, py)
    vp._note_rest(QPointF(px + 2, py))
    assert vp._rest_ring.waiting
    vp._rested()
    assert not vp._rest_ring.waiting


# -- tapping Ctrl ------------------------------------------------------------

def test_a_tap_tracks_where_a_click_would_land(no_keys):
    vp = _viewport()
    px, py = _pixel(vp, (5.0, 3.0, 0.0))
    click = vp.world_point_at(px, py)
    assert vp.tap_guide(px, py)
    assert vp.snaps.guides.tracked[0].point == pytest.approx(click)


def test_a_second_tap_on_a_tracked_point_lets_it_go(no_keys):
    vp = _viewport()
    vp.snaps.guides.track((5.0, 3.0, 0.0))
    px, py = _pixel(vp, (5.0, 3.0, 0.0))
    assert vp.tap_guide(px + 4, py)
    assert vp.snaps.guides.tracked == []


def test_no_tap_without_a_point_being_picked(no_keys):
    vp = _viewport()
    vp.set_point_mode(False)
    assert not vp.tap_guide(400, 300)
    assert vp.snaps.guides.tracked == []


def test_switched_off_a_tap_does_nothing(no_keys):
    vp = _viewport()
    vp.snaps.guides.enabled = False
    assert not vp.tap_guide(400, 300)


@pytest.fixture
def window(tmp_path, monkeypatch):
    from serpentine3d import app as app_module
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({}), encoding="utf-8")
    monkeypatch.setenv("SERP3D_CONFIG", str(path))
    win = app_module.MainWindow()
    win.set_view_layout("single")
    win.show()
    win.activateWindow()
    QApplication.processEvents()

    # the cursor of the offscreen platform stays where the test left it
    class Cursor:
        at = win.viewport.mapToGlobal(QPoint(400, 300))

        @classmethod
        def pos(cls):
            return cls.at

    monkeypatch.setattr(app_module, "QCursor", Cursor)
    win.cursor_for_test = Cursor
    yield win
    win.processor.cancel()
    win.mark_saved()
    win.close()
    QApplication.processEvents()


def _tap(widget):
    QTest.keyPress(widget, Qt.Key.Key_Control, CTRL)
    QTest.keyRelease(widget, Qt.Key.Key_Control)


def test_a_tap_is_heard_with_the_command_line_holding_the_keyboard(window):
    window.run_command("polyline")
    window.command_line.focus()
    _tap(window.command_line.input)
    assert len(window.viewport.snaps.guides.tracked) == 1


def test_a_double_tap_clears_every_tracked_point(window):
    window.run_command("polyline")
    vp = window.viewport
    vp.snaps.guides.track((1.0, 2.0, 0.0))
    vp.snaps.guides.track((3.0, 4.0, 0.0))
    _tap(vp)
    _tap(vp)
    assert vp.snaps.guides.tracked == []


def test_a_tap_with_no_command_running_does_nothing(window):
    _tap(window.viewport)
    assert window.viewport.snaps.guides.tracked == []


def test_the_tap_filter_is_on_only_while_a_point_is_wanted(window):
    """#156 left one filter per window on the whole application for good,
    and a test run that builds thousands of windows ran 60 times slower."""
    assert not window._ctrl_tap_on
    window.run_command("polyline")
    assert window._ctrl_tap_on
    window.processor.cancel()
    assert not window._ctrl_tap_on


def test_a_tap_over_a_panel_is_nobodys(window):
    window.run_command("polyline")
    window.cursor_for_test.at = window.viewport.mapToGlobal(QPoint(-40, -40))
    _tap(window.viewport)
    assert window.viewport.snaps.guides.tracked == []


def test_a_key_pressed_with_ctrl_is_not_a_tap(window):
    window.run_command("polyline")
    vp = window.viewport
    QTest.keyPress(vp, Qt.Key.Key_Control, CTRL)
    QTest.keyClick(vp, Qt.Key.Key_K, CTRL)
    QTest.keyRelease(vp, Qt.Key.Key_Control)
    assert vp.snaps.guides.tracked == []


def test_the_elevator_click_is_not_a_tap(window):
    window.run_command("polyline")
    vp = window.viewport
    QTest.keyPress(vp, Qt.Key.Key_Control, CTRL)
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, CTRL, QPoint(400, 300))
    QTest.keyRelease(vp, Qt.Key.Key_Control)
    assert vp.snaps.guides.tracked == []
    assert vp.dir_lock is not None


def test_ctrl_held_and_let_go_is_not_a_tap(window, monkeypatch):
    monkeypatch.setattr(ctrl_tap, "TAP_SECONDS", 0.0)
    window.run_command("polyline")
    _tap(window.viewport)
    assert window.viewport.snaps.guides.tracked == []


def test_shift_and_ctrl_together_are_not_a_tap(window):
    window.run_command("polyline")
    vp = window.viewport
    both = CTRL | Qt.KeyboardModifier.ShiftModifier
    QTest.keyPress(vp, Qt.Key.Key_Control, both)
    QTest.keyRelease(vp, Qt.Key.Key_Control, Qt.KeyboardModifier.ShiftModifier)
    assert vp.snaps.guides.tracked == []


def test_shift_changes_the_pick_without_the_mouse_moving(window, monkeypatch):
    """Shift flips ortho and Alt frees the pick; both used to wait for the
    next mouse move before the drawing showed it."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent
    held = {"mods": Qt.KeyboardModifier.NoModifier}
    monkeypatch.setattr(QApplication, "queryKeyboardModifiers",
                        staticmethod(lambda: held["mods"]))
    vp = window.viewport
    vp.camera.set_standard_view("top")
    vp.camera.target = np.zeros(3)
    vp.camera.distance = 100.0
    vp.ortho = False
    window.run_command("line")
    vp.pointPicked.emit((0.0, 0.0, 0.0))
    QApplication.processEvents()
    px, py = _pixel(vp, (30.0, 20.0, 0.0))
    pos = QPointF(px, py)
    vp.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, pos, pos,
                                  Qt.MouseButton.NoButton,
                                  Qt.MouseButton.NoButton,
                                  Qt.KeyboardModifier.NoModifier))
    window.cursor_for_test.at = vp.mapToGlobal(QPoint(int(px), int(py)))
    assert vp._preview_data[-1][1] == pytest.approx(20.0, abs=0.5)
    held["mods"] = Qt.KeyboardModifier.ShiftModifier
    QTest.keyPress(vp, Qt.Key.Key_Shift, Qt.KeyboardModifier.ShiftModifier)
    assert vp._preview_data[-1][1] == pytest.approx(0.0)


# -- how long one lasts --------------------------------------------------------

def test_tracked_points_last_as_long_as_the_command(window):
    vp = window.viewport
    window.run_command("line")
    _tap(vp)
    vp.pointPicked.emit((-20.0, 0.0, 0.0))
    QApplication.processEvents()
    assert len(vp.snaps.guides.tracked) == 1, "gone between two points"
    vp.pointPicked.emit((-20.0, 9.0, 0.0))
    QApplication.processEvents()
    assert not window.processor.busy
    assert vp.snaps.guides.tracked == []


def test_a_tracked_point_that_is_picked_stops_being_tracked(window):
    vp = window.viewport
    window.run_command("polyline")
    vp.snaps.guides.track((-20.0, 0.0, 0.0), "end")
    vp.snaps.guides.track((30.0, 5.0, 0.0), "end")
    vp.pointPicked.emit((-20.0, 0.0, 0.0))
    QApplication.processEvents()
    assert [t.point for t in vp.snaps.guides.tracked] == [(30.0, 5.0, 0.0)]


def test_cancelling_the_command_clears_them(window):
    vp = window.viewport
    window.run_command("polyline")
    _tap(vp)
    window.processor.cancel()
    assert vp.snaps.guides.tracked == []


def test_a_rectangles_width_lines_up_after_its_length_is_typed(window):
    """A typed length leaves the width held to one axis: tracked points
    must still give it stops, or a width can't be matched to anything."""
    vp = window.viewport
    vp.camera.set_standard_view("top")
    vp.camera.target = np.zeros(3)
    vp.camera.distance = 100.0
    window.run_command("rectangle")
    vp.pointPicked.emit((0.0, 0.0, 0.0))
    QApplication.processEvents()
    vp.snaps.guides.track((-5.0, 6.0, 0.0))
    window.processor.provide_text("10")
    QApplication.processEvents()
    assert vp.point_axis is not None and len(vp.snaps.guides.tracked) == 1

    px, py = _pixel(vp, (2.0, 6.0, 0.0))
    point = vp.world_point_at(px + 3, py + 3)
    assert point[1] == pytest.approx(6.0)
    vp.pointPicked.emit(point)
    QApplication.processEvents()
    assert not window.processor.busy
    rect = window.scene.all()[-1]
    _lo, hi = g.bbox(rect.shape)
    assert hi[1] == pytest.approx(6.0)
