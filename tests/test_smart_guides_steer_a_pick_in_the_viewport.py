"""Smart guides inside a pick: where they sit among the snaps and holds.

Real geometry wins, then the guides, then the plane; a held direction keeps
the cursor on its line and only takes stops from them. Alt turns snaps and
guides off while it is held.
"""

from unittest.mock import MagicMock

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager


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


@pytest.fixture
def no_keys(monkeypatch):
    held = {"mods": Qt.KeyboardModifier.NoModifier}
    monkeypatch.setattr(QApplication, "queryKeyboardModifiers",
                        staticmethod(lambda: held["mods"]))
    return held


def test_near_level_with_the_last_point_the_pick_lands_on_the_guide(no_keys):
    vp = _viewport(base=(0.0, 0.0, 0.0))
    px, py = _pixel(vp, (20.0, 0.0, 0.0))
    pt = vp.world_point_at(px, py - 4)
    assert pt[1] == pytest.approx(0.0)
    assert vp._active_snap[1] == "guide"
    assert vp.pick_name() == "Along X"


def test_an_object_snap_in_reach_beats_a_guide(no_keys):
    from serpentine3d.core import geometry as g
    scene = Scene()
    scene.add(g.make_line((20.0, 1.0, 0.0), (40.0, 12.0, 0.0)), name="l")
    vp = _viewport(base=(0.0, 0.0, 0.0), scene=scene)
    px, py = _pixel(vp, (20.0, 0.0, 0.0))
    pt = vp.world_point_at(px, py)
    assert pt == pytest.approx((20.0, 1.0, 0.0))
    assert vp._active_snap[1] == "end"
    assert vp.pick_name() == "End"


def test_where_a_guide_crosses_another_the_pick_takes_the_corner(no_keys):
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.snaps.guides.track((30.0, 15.0, 0.0), "center")
    px, py = _pixel(vp, (30.0, 0.0, 0.0))
    assert vp.world_point_at(px + 4, py - 4) == pytest.approx((30.0, 0.0, 0.0))
    assert vp.pick_name() == "Along X · Y from Center"


def test_holding_alt_turns_snaps_and_guides_off(no_keys):
    from serpentine3d.core import geometry as g
    scene = Scene()
    scene.add(g.make_line((20.0, 1.0, 0.0), (40.0, 12.0, 0.0)), name="l")
    vp = _viewport(base=(0.0, 0.0, 0.0), scene=scene)
    px, py = _pixel(vp, (20.0, 0.0, 0.0))
    no_keys["mods"] = Qt.KeyboardModifier.AltModifier
    pt = vp.world_point_at(px, py - 4)
    assert pt[1] != pytest.approx(0.0) and pt[1] != pytest.approx(1.0)
    assert vp._active_snap is None
    assert vp.pick_name() == ""


def test_switched_off_the_pick_goes_where_it_always_went(no_keys):
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.snaps.guides.enabled = False
    px, py = _pixel(vp, (20.0, 0.0, 0.0))
    assert vp.world_point_at(px, py - 4)[1] != pytest.approx(0.0)


def test_a_tracked_point_gives_the_elevator_its_height(no_keys):
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.camera.set_standard_view("front")
    vp.point_axis = ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    vp.snaps.guides.track((3.0, 0.0, 7.0), "end")
    px, py = _pixel(vp, (0.0, 0.0, 7.0))
    assert vp.world_point_at(px + 3, py - 2) == pytest.approx((0.0, 0.0, 7.0))
    assert vp.pick_name() == "Level with End"


def test_ortho_stops_level_with_a_tracked_point(no_keys):
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.ortho = True
    vp.snaps.guides.track((30.0, 12.0, 0.0), "mid")
    px, py = _pixel(vp, (30.0, 0.0, 0.0))
    assert vp.world_point_at(px + 4, py - 3) == pytest.approx((30.0, 0.0, 0.0))
    assert vp.pick_name() == "Level with Mid"


def test_every_pane_sees_the_guide_the_cursor_is_on(no_keys):
    top = _viewport(base=(0.0, 0.0, 0.0))
    other = _viewport(base=(0.0, 0.0, 0.0), scene=top.scene)
    other.snaps = top.snaps
    px, py = _pixel(top, (20.0, 0.0, 0.0))
    top.world_point_at(px, py - 4)
    assert other.snaps.guides.live is not None
    assert other.snaps.guides.live.label == "Along X"


def test_the_guide_goes_once_the_cursor_is_off_it(no_keys):
    vp = _viewport(base=(0.0, 0.0, 0.0))
    px, py = _pixel(vp, (20.0, 0.0, 0.0))
    vp.world_point_at(px, py - 4)
    vp.world_point_at(px, py - 60)
    assert vp.snaps.guides.live is None
    assert vp.pick_name() == ""


def test_a_typed_length_on_a_tracked_guide_runs_from_that_point(no_keys):
    """The aim a typed number follows comes from the guide: 40 along X from
    the corner you tracked, not 40 from the last point."""
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.snaps.guides.track((10.0, 15.0, 0.0), "end")
    px, py = _pixel(vp, (25.0, 15.0, 0.0))
    from PySide6.QtCore import QPointF
    vp._last_mouse = QPointF(px, py + 4)
    origin, direction = vp.aim_direction()
    assert origin == pytest.approx((10.0, 15.0, 0.0))
    assert direction == pytest.approx((1.0, 0.0, 0.0))


def test_the_first_point_can_be_typed_from_a_tracked_point(no_keys):
    """AutoCAD's best trick: start 20 to the right of that corner, with no
    construction line and no base point yet."""
    vp = _viewport(base=None)
    vp.snaps.guides.track((10.0, 15.0, 0.0), "end")
    px, py = _pixel(vp, (25.0, 15.0, 0.0))
    from PySide6.QtCore import QPointF
    vp._last_mouse = QPointF(px, py + 4)
    origin, direction = vp.aim_direction()
    assert origin == pytest.approx((10.0, 15.0, 0.0))


def test_the_name_label_follows_the_snap_with_no_leg_drawn(no_keys):
    from serpentine3d.core import geometry as g
    scene = Scene()
    scene.add(g.make_line((20.0, 1.0, 0.0), (40.0, 12.0, 0.0)), name="l")
    vp = _viewport(base=None, scene=scene)
    vp.set_readout_visible(True)
    px, py = _pixel(vp, (20.0, 1.0, 0.0))
    vp._show_pick(vp.world_point_at(px + 2, py))
    assert not vp._pick_label.isHidden()
    assert vp._pick_label.text() == "End"
    vp._show_pick(vp.world_point_at(px + 200, py + 100))
    assert vp._pick_label.isHidden()


def test_a_tracked_guide_says_how_far_from_its_point(no_keys):
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.set_readout_visible(True)
    vp.snaps.guides.track((10.0, 15.0, 0.0), "end")
    px, py = _pixel(vp, (25.0, 15.0, 0.0))
    vp._show_pick(vp.world_point_at(px, py + 4))
    assert vp._pick_label.text() == "X from End · " + vp.scene.format_length(15.0)


def test_tracked_points_and_the_live_guide_are_drawn(no_keys, monkeypatch):
    """Asked of the drawing code, since the tests may have no OpenGL."""
    from serpentine3d.ui import viewport as module
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.snaps.guides.track((30.0, 15.0, 0.0), "center")
    px, py = _pixel(vp, (30.0, 0.0, 0.0))
    vp.world_point_at(px + 4, py - 4)

    colours = []
    monkeypatch.setattr(module, "GL", MagicMock())
    monkeypatch.setattr(vp, "_preview", MagicMock())
    monkeypatch.setattr(vp, "_draw_lines",
                        lambda buf, mvp, colour, width: colours.append(colour))
    vp._draw_preview(None)
    from serpentine3d.ui import theme
    drawn = {tuple(c[:3]) for c in colours}
    assert tuple(theme.GRID_AXIS_X[:3]) in drawn      # the last point's X
    assert tuple(theme.GRID_AXIS_Y[:3]) in drawn      # the centre's Y
    assert tuple(theme.TRACKED_POINT[:3]) in drawn    # the centre's cross


def test_a_guide_is_drawn_dashed_and_runs_on_past_the_cursor():
    from serpentine3d.ui.viewport import _dashes
    segs = _dashes(np.zeros(3), np.array([10.0, 0.0, 0.0]), 1.0, 0.5, 2.0)
    assert len(segs) > 4
    assert segs.reshape(-1, 3)[:, 0].max() == pytest.approx(12.0, abs=1.0)


def test_nothing_is_drawn_for_guides_outside_a_pick():
    vp = _viewport(base=(0.0, 0.0, 0.0))
    vp.snaps.guides.track((30.0, 15.0, 0.0), "center")
    vp.set_point_mode(False)
    assert vp._guides_to_draw() == ((), None)
