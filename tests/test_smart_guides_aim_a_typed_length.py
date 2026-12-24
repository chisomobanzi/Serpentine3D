"""A typed length along a smart guide.

On a guide from the last point, a number is the leg's length as it always
was: the aim comes from the snapped cursor. On a tracked point's guide it is
measured from that point, which is how AutoCAD starts a line 20 past a
corner with no construction line. Numbers typed through the API are aimed
by no cursor, so guides keep out of them.
"""

from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication

from serpentine3d.commands.base import CommandContext, PointReq, parse_value
from serpentine3d.commands.typed_measure import resolve_typed_constraint
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    monkeypatch.setattr(QApplication, "queryKeyboardModifiers",
                        staticmethod(lambda: Qt.KeyboardModifier.NoModifier))


def _viewport(base=None):
    QApplication.instance() or QApplication([])
    from serpentine3d.ui.viewport import Viewport
    scene = Scene()
    vp = Viewport(scene, SelectionManager(scene))
    vp.resize(800, 600)
    vp.camera.set_standard_view("top")
    vp.camera.distance = 100.0
    vp.camera.target = np.zeros(3)
    vp.set_point_mode(True)
    vp.snap_base = base
    return vp


def _ctx(vp, headless=False):
    window = None
    if headless:
        window = SimpleNamespace(processor=SimpleNamespace(headless=True),
                                 all_viewports=lambda: [vp])
    return CommandContext(vp.scene, SelectionManager(vp.scene),
                          History(vp.scene), viewport=vp, window=window)


def _cursor(vp, point, nudge=(0.0, 4.0)):
    scr = vp.camera.project(np.asarray([point], float), vp.width(),
                            vp.height())[0]
    vp._last_mouse = QPointF(float(scr[0]) + nudge[0],
                             float(scr[1]) + nudge[1])
    return vp._last_mouse


def test_on_a_tracked_guide_a_number_runs_from_the_tracked_point():
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.snaps.guides.track((10.0, 15.0, 0.0), "end")
    _cursor(vp, (25.0, 15.0, 0.0))
    ok, pt = parse_value(PointReq("Next point", rubber_from=(0.0, 0.0, 0.0)),
                         "40", _ctx(vp))
    assert ok and pt == pytest.approx((50.0, 15.0, 0.0))


def test_a_first_point_starts_a_typed_distance_past_a_tracked_corner():
    vp = _viewport(base=None)
    vp.snaps.guides.track((10.0, 15.0, 0.0), "end")
    _cursor(vp, (25.0, 15.0, 0.0))
    ok, pt = parse_value(PointReq("Start of line"), "20", _ctx(vp))
    assert ok and pt == pytest.approx((30.0, 15.0, 0.0))


def test_the_live_preview_keeps_the_point_the_guide_gave():
    """The preview re-aims a typed length from the base towards the cursor;
    from a tracked point that would move it off the guide."""
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.snaps.guides.track((10.0, 15.0, 0.0), "end")
    at = _cursor(vp, (25.0, 15.0, 0.0))
    cursor = vp.world_point_at(at.x(), at.y())
    req = PointReq("Next point", rubber_from=(0.0, 0.0, 0.0))
    got = resolve_typed_constraint(req, "40", _ctx(vp), cursor=cursor)
    assert got is not None
    assert got.commit_value == pytest.approx((50.0, 15.0, 0.0))
    assert got.preview_value == pytest.approx((50.0, 15.0, 0.0))


def test_on_the_last_points_guide_a_number_is_still_the_legs_length():
    vp = _viewport(base=(0.0, 0.0, 0.0))
    _cursor(vp, (25.0, 0.0, 0.0))
    ok, pt = parse_value(PointReq("Next point", rubber_from=(0.0, 0.0, 0.0)),
                         "40", _ctx(vp))
    assert ok and pt == pytest.approx((40.0, 0.0, 0.0))


def test_a_number_typed_through_the_api_ignores_the_guides():
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.snaps.guides.track((10.0, 15.0, 0.0), "end")
    _cursor(vp, (25.0, 15.0, 0.0))
    ok, pt = parse_value(PointReq("Next point", rubber_from=(0.0, 0.0, 0.0)),
                         "40", _ctx(vp, headless=True))
    assert ok
    assert np.linalg.norm(pt) == pytest.approx(40.0)
    assert pt[1] != pytest.approx(15.0)
