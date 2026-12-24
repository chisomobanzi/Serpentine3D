"""Smart guides on a sheet: on the paper itself, and through a detail.

On bare paper they run in paper millimetres along the page's X and Y, so a
note or a dimension can be lined up with a detail's corner. Inside a detail
they run in the model, on the plane the detail looks at. Tracked points never
cross from one of these to another.
"""

from unittest.mock import MagicMock

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication

from serpentine3d.app import MainWindow
from serpentine3d.core import geometry as g
from serpentine3d.core.layout import DetailView, Layout, detail_project


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    monkeypatch.setattr(QApplication, "queryKeyboardModifiers",
                        staticmethod(lambda: Qt.KeyboardModifier.NoModifier))


@pytest.fixture
def sheet():
    w = MainWindow()
    w.resize(1200, 800)
    lay = Layout(name="Guides on paper")
    w.scene.layouts.append(lay)
    w.switch_space(lay.id)
    w.viewport.resize(900, 650)
    w.viewport.layout_view.fit()
    w.viewport.grid_snap = False
    yield w, lay
    w.processor.cancel()
    w.mark_saved()
    w.close()


def _screen(w, point):
    return w.viewport.layout_view.paper_to_screen(*point[:2])


def _at(w, point, nudge=(0.0, 0.0)):
    sx, sy = _screen(w, point)
    return w.viewport.world_point_at(sx + nudge[0], sy + nudge[1])


def _start_line(w, first):
    w.processor.run("line")
    w.viewport.pointPicked.emit(first)
    QApplication.processEvents()
    # a mouse move over the sheet comes first in use, and says where we are
    w.viewport.snaps.guides.enter(w.viewport._guide_key())


# -- bare paper ----------------------------------------------------------------

def test_near_level_with_the_last_point_on_paper_the_pick_settles_on_x(sheet):
    w, _lay = sheet
    _start_line(w, (50.0, 50.0, 0.0))
    pt = _at(w, (120.0, 50.0, 0.0), nudge=(0, -4))
    assert pt[1] == pytest.approx(50.0)
    assert w.viewport.pick_name() == "Along X"


def test_a_tracked_corner_on_paper_gives_its_crossing(sheet):
    w, _lay = sheet
    _start_line(w, (50.0, 50.0, 0.0))
    w.viewport.snaps.guides.track((130.0, 90.0, 0.0), "end")
    pt = _at(w, (130.0, 50.0, 0.0), nudge=(4, -4))
    assert pt == pytest.approx((130.0, 50.0, 0.0))
    assert w.viewport.pick_name() == "Along X · Y from End"


def test_resting_on_a_sheet_items_corner_tracks_it(sheet):
    w, lay = sheet
    lay.add(g.make_polyline([(80, 60, 0), (160, 60, 0), (160, 120, 0)]))
    w.processor.run("line")
    vp = w.viewport
    sx, sy = _screen(w, (160.0, 120.0, 0.0))
    pos = QPointF(sx + 2, sy + 1)
    vp.world_point_at(pos.x(), pos.y())
    vp._note_rest(pos)
    vp._rested()
    [t] = vp.snaps.guides.tracked
    assert t.point == pytest.approx((160.0, 120.0, 0.0))


def test_a_mouse_resting_on_a_sheet_tracks_what_it_rests_on(sheet):
    """Through the mouse, not the rest timer's own entry point: a sheet
    takes its moves down a path of its own."""
    from PySide6.QtGui import QMouseEvent
    w, lay = sheet
    lay.add(g.make_polyline([(80, 60, 0), (160, 60, 0), (160, 120, 0)]))
    w.processor.run("line")
    vp = w.viewport
    sx, sy = _screen(w, (160.0, 120.0, 0.0))
    pos = QPointF(sx + 2, sy + 1)
    vp.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, pos, pos,
                                  Qt.MouseButton.NoButton,
                                  Qt.MouseButton.NoButton,
                                  Qt.KeyboardModifier.NoModifier))
    assert vp._rest_timer.isActive()
    vp._rest_timer.stop()
    vp._rested()
    assert len(vp.snaps.guides.tracked) == 1


def test_a_ctrl_tap_on_paper_tracks_the_spot(sheet):
    w, _lay = sheet
    w.processor.run("line")
    sx, sy = _screen(w, (70.0, 40.0, 0.0))
    assert w.viewport.tap_guide(sx, sy)
    assert w.viewport.snaps.guides.tracked[0].point[:2] == pytest.approx(
        (70.0, 40.0), abs=0.5)


def test_a_held_direction_on_paper_stops_level_with_a_tracked_point(sheet):
    w, _lay = sheet
    _start_line(w, (50.0, 50.0, 0.0))
    vp = w.viewport
    vp.ortho = True
    vp.snaps.guides.track((110.0, 80.0, 0.0), "mid")
    pt = _at(w, (110.0, 50.0, 0.0), nudge=(3, -2))
    assert pt == pytest.approx((110.0, 50.0, 0.0))
    assert vp.pick_name() == "Level with Mid"


def test_the_guide_on_paper_is_drawn_in_paper_millimetres(sheet, monkeypatch):
    from serpentine3d.ui import viewport as module
    w, _lay = sheet
    _start_line(w, (50.0, 50.0, 0.0))
    vp = w.viewport
    vp.snaps.guides.track((130.0, 90.0, 0.0), "end")
    _at(w, (130.0, 50.0, 0.0), nudge=(4, -4))
    tracked, live = vp._guides_to_draw()
    assert live is not None and len(tracked) == 1
    drawn = []
    monkeypatch.setattr(module, "GL", MagicMock())
    monkeypatch.setattr(vp, "_preview", MagicMock(
        update=lambda pts: drawn.append(np.asarray(pts))))
    colours = []
    monkeypatch.setattr(vp, "_draw_lines",
                        lambda buf, mvp, colour, width: colours.append(colour))
    monkeypatch.setattr(module, "rebased",
                        lambda pts, anchor: np.asarray(pts, float))
    vp._draw_smart_guides(None, tracked, live)
    pts = np.concatenate(drawn)
    # dashes along y = 50 from the last point, in millimetres on the page
    assert np.isclose(pts[:, 1], 50.0).sum() > 4
    assert pts[:, 0].max() < 200.0
    # a tracked point's cross in ink, which a pale sheet can show
    from serpentine3d.ui import theme
    assert theme.TRACKED_POINT_PAPER in colours
    assert theme.TRACKED_POINT not in colours


# -- through a detail ----------------------------------------------------------

def test_inside_a_detail_the_guides_run_in_the_model(sheet):
    w, lay = sheet
    detail = DetailView(x=40.0, y=40.0, w=160.0, h=120.0, scale_denom=2.0,
                        target=[0.0, 0.0, 0.0])
    lay.details.append(detail)
    vp = w.viewport
    w.processor.run("line")
    vp.layout_view.entered_detail = detail.id
    vp.pointPicked.emit((0.0, 0.0, 0.0))
    QApplication.processEvents()
    assert vp._drawing_through() is detail
    paper = detail_project(detail, (60.0, 0.0, 0.0))
    sx, sy = vp.layout_view.paper_to_screen(*paper)
    pt = vp.world_point_at(sx, sy - 4)
    assert pt[1] == pytest.approx(0.0)
    assert pt[0] == pytest.approx(60.0, abs=2.0)
    assert vp.pick_name() == "Along X"


def test_tracked_points_never_cross_between_the_model_and_a_sheet(sheet):
    w, lay = sheet
    vp = w.viewport
    w.processor.run("line")
    vp.snaps.guides.track((1000.0, 2000.0, 0.0), "end")
    vp.snaps.guides.space = "model"        # tracked while in the model
    _at(w, (120.0, 60.0, 0.0))
    assert vp.snaps.guides.tracked == []
