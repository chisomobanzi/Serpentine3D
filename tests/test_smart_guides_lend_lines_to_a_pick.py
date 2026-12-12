"""Smart guides: points you track while picking, and the lines they lend.

The rules live in core/guides.py, away from Qt, so they are asked here of a
real camera and a construction plane with nothing on screen. A Top view at a
known scale makes every pixel a known distance in the model.
"""

import math

import numpy as np
import pytest

from serpentine3d.core.cplane import CPlane
from serpentine3d.core.guides import (CATCH_PX, GRIP_PX, SmartGuides,
                                      Tracked)
from serpentine3d.ui.camera import Camera

W, H = 800, 600


def _top(distance=100.0):
    cam = Camera()
    cam.set_standard_view("top")
    cam.distance = distance
    cam.target = np.zeros(3)
    return cam


def _pixel(cam, point):
    scr = cam.project(np.asarray([point], float), W, H)[0]
    return float(scr[0]), float(scr[1])


def _per_px(cam):
    """Model units across one pixel, in this view."""
    a = _pixel(cam, (0.0, 0.0, 0.0))
    b = _pixel(cam, (1.0, 0.0, 0.0))
    return 1.0 / abs(b[0] - a[0])


def _resolve(sg, cam, point, base=None, cplane=None, nudge=(0.0, 0.0), **kw):
    px, py = _pixel(cam, point)
    return sg.resolve(cam, W, H, px + nudge[0], py + nudge[1],
                      cplane or CPlane(), base, **kw)


# -- tracked points --------------------------------------------------------

def test_tracking_the_same_point_twice_lets_it_go():
    sg = SmartGuides()
    assert sg.track((1.0, 2.0, 0.0), "end") is True
    assert sg.track((1.0, 2.0, 0.0), "end") is False
    assert sg.tracked == []


def test_only_so_many_points_are_kept_and_the_oldest_goes_first():
    sg = SmartGuides()
    for i in range(7):
        sg.track((float(i), 0.0, 0.0), "end")
    assert len(sg.tracked) == 5
    assert sg.tracked[0].point == (2.0, 0.0, 0.0)


def test_a_point_picked_is_no_longer_tracked_as_well():
    sg = SmartGuides()
    sg.track((1.0, 2.0, 0.0), "end")
    sg.track((3.0, 2.0, 0.0), "mid")
    sg.forget((1.0, 2.0, 0.0))
    assert [t.point for t in sg.tracked] == [(3.0, 2.0, 0.0)]


def test_a_crossing_names_the_last_points_guide_first():
    cam = _top()
    sg = SmartGuides()
    sg.track((30.0, 15.0, 0.0), "center")
    # nearer the tracked guide than the last point's, so it is caught first
    hit = _resolve(sg, cam, (30.0, 0.0, 0.0), base=(0.0, 0.0, 0.0),
                   nudge=(1, -6))
    assert hit.label == "Along X · Y from Center"


def test_clearing_drops_every_tracked_point():
    sg = SmartGuides()
    sg.track((1.0, 2.0, 0.0), "end")
    sg.track((3.0, 2.0, 0.0), "mid")
    sg.clear()
    assert sg.tracked == []


def test_switched_off_nothing_is_offered():
    cam = _top()
    sg = SmartGuides()
    sg.track((10.0, 10.0, 0.0), "center")
    sg.enabled = False
    assert _resolve(sg, cam, (10.0, -20.0, 0.0), nudge=(3, 0)) is None


# -- guides from the last point ---------------------------------------------

def test_near_level_with_the_last_point_the_pick_settles_onto_x():
    cam = _top()
    sg = SmartGuides()
    hit = _resolve(sg, cam, (20.0, 0.0, 0.0), base=(0.0, 0.0, 0.0),
                   nudge=(0, -4))
    assert hit is not None and hit.kind == "guide"
    assert hit.point == pytest.approx((20.0, 0.0, 0.0), abs=_per_px(cam))
    assert hit.point[1] == pytest.approx(0.0)
    assert hit.label == "Along X"


def test_a_guide_from_the_last_point_keeps_its_height_as_ortho_does():
    """Ortho keeps the base's depth, and this is a soft ortho: a line
    started on a corner above the plane runs level in every view."""
    cam = _top()
    sg = SmartGuides()
    hit = _resolve(sg, cam, (20.0, 0.0, 0.0), base=(0.0, 0.0, 6.0),
                   nudge=(0, -3))
    assert hit is not None
    assert hit.point[2] == pytest.approx(6.0)


def test_far_from_any_guide_nothing_catches():
    cam = _top()
    sg = SmartGuides()
    assert _resolve(sg, cam, (20.0, 15.0, 0.0), base=(0.0, 0.0, 0.0)) is None


def test_the_last_points_guides_can_be_turned_off():
    cam = _top()
    sg = SmartGuides()
    sg.from_last = False
    assert _resolve(sg, cam, (20.0, 0.0, 0.0), base=(0.0, 0.0, 0.0),
                    nudge=(0, -4)) is None


# -- guides from tracked points ---------------------------------------------

def test_a_tracked_point_lends_its_x_and_y():
    cam = _top()
    sg = SmartGuides()
    sg.track((10.0, 15.0, 0.0), "center")
    hit = _resolve(sg, cam, (10.0, -20.0, 0.0), nudge=(5, 0))
    assert hit is not None
    assert hit.point[0] == pytest.approx(10.0)
    assert hit.label == "Y from Center"


def test_a_guide_from_above_does_not_lift_the_pick_off_the_plane():
    """A line-up changes only the coordinate it shares (#156)."""
    cam = _top()
    sg = SmartGuides()
    sg.track((10.0, 15.0, 8.0), "end")
    hit = _resolve(sg, cam, (10.0, -20.0, 0.0), nudge=(4, 0))
    assert hit is not None
    assert hit.point[0] == pytest.approx(10.0)
    assert hit.point[2] == pytest.approx(0.0)
    assert hit.plumbs, "where the guide comes from is shown"


def test_where_two_guides_cross_is_a_point_of_its_own():
    cam = _top()
    sg = SmartGuides()
    sg.track((30.0, 15.0, 0.0), "center")
    hit = _resolve(sg, cam, (30.0, 0.0, 0.0), base=(0.0, 0.0, 0.0),
                   nudge=(5, -5))
    assert hit is not None and hit.kind == "cross"
    assert hit.point == pytest.approx((30.0, 0.0, 0.0))
    assert hit.label == "Along X · Y from Center"
    assert len(hit.draw) == 2


def test_right_by_the_point_a_guide_comes_from_it_does_not_catch():
    """Next to the last point every direction is as good as level, so a
    guide there would only fight the cursor."""
    cam = _top()
    sg = SmartGuides()
    assert _resolve(sg, cam, (0.0, 0.0, 0.0), base=(0.0, 0.0, 0.0),
                    nudge=(3, -5)) is None


def test_the_tracked_point_itself_is_a_snap_even_with_osnaps_off():
    cam = _top()
    sg = SmartGuides()
    sg.track((30.0, 15.0, 0.0), "point")
    hit = _resolve(sg, cam, (30.0, 15.0, 0.0), nudge=(5, -4))
    assert hit is not None and hit.kind == "tracked"
    assert hit.point == pytest.approx((30.0, 15.0, 0.0))


def test_an_end_carries_on_past_itself():
    cam = _top()
    sg = SmartGuides()
    d = np.array([3.0, 4.0, 0.0]) / 5.0
    sg.track((0.0, 0.0, 0.0), "end", ext=tuple(d))
    on = d * 25.0
    hit = _resolve(sg, cam, tuple(on), nudge=(3, 3))
    assert hit is not None and hit.label == "Extension"
    assert np.cross(np.asarray(hit.point), d)[2] == pytest.approx(0.0, abs=1e-9)
    behind = _resolve(sg, cam, tuple(-on), nudge=(3, 3))
    assert behind is None, "an extension runs one way, past the end"


def test_extensions_can_be_turned_off():
    cam = _top()
    sg = SmartGuides()
    sg.extensions = False
    d = np.array([3.0, 4.0, 0.0]) / 5.0
    sg.track((0.0, 0.0, 0.0), "end", ext=tuple(d))
    assert _resolve(sg, cam, tuple(d * 25.0), nudge=(3, 3)) is None


# -- feel --------------------------------------------------------------------

def test_a_guide_catches_close_and_lets_go_further_out():
    cam = _top()
    sg = SmartGuides()
    base = (0.0, 0.0, 0.0)
    far = CATCH_PX + 2.0
    assert _resolve(sg, cam, (20.0, 0.0, 0.0), base=base,
                    nudge=(0, -far)) is None
    assert _resolve(sg, cam, (20.0, 0.0, 0.0), base=base,
                    nudge=(0, -(CATCH_PX - 1))) is not None
    # once held, it holds out to the grip
    assert _resolve(sg, cam, (20.0, 0.0, 0.0), base=base,
                    nudge=(0, -far)) is not None
    assert _resolve(sg, cam, (20.0, 0.0, 0.0), base=base,
                    nudge=(0, -(GRIP_PX + 2))) is None


def test_the_reach_is_in_pixels_at_any_zoom():
    for distance in (10.0, 1000.0):
        cam = _top(distance)
        sg = SmartGuides()
        x = 0.2 * distance
        hit = _resolve(sg, cam, (x, 0.0, 0.0), base=(0.0, 0.0, 0.0),
                       nudge=(0, -4))
        assert hit is not None, distance


def test_a_guide_seen_end_on_is_not_offered():
    """Looking along it, a few pixels of guide cover half the model."""
    cam = Camera()
    cam.set_standard_view("front")
    cam.projection = "perspective"
    cam.elevation = math.radians(4.0)
    cam.distance = 100.0
    sg = SmartGuides()
    base = (0.0, 0.0, 0.0)
    guides = [g for g in sg.guides(CPlane(), base) if g.kind == "y"]
    assert guides
    hit = _resolve(sg, cam, (0.0, 40.0, 0.0), base=base, nudge=(2, 0))
    assert hit is None or hit.label != "Along Y"


def test_a_guide_steps_along_the_grid_when_grid_snap_is_on():
    cam = _top()
    sg = SmartGuides()
    sg.track((10.0, 15.0, 0.0), "center")
    hit = _resolve(sg, cam, (10.0, -20.3, 0.0), nudge=(4, 0), grid_step=1.0)
    assert hit.point == pytest.approx((10.0, -20.0, 0.0))


# -- a held direction --------------------------------------------------------

def test_the_elevator_stops_level_with_a_tracked_point():
    cam = Camera()
    cam.distance = 100.0
    sg = SmartGuides()
    sg.track((30.0, 10.0, 7.0), "end")
    base = np.array([0.0, 0.0, 0.0])
    up = np.array([0.0, 0.0, 1.0])
    at = base + up * 7.05
    px, py = _pixel(cam, tuple(at))
    hit = sg.stop_on(cam, W, H, px, py, base, up, at)
    assert hit is not None and hit.kind == "stop"
    assert hit.point == pytest.approx((0.0, 0.0, 7.0))
    assert hit.label == "Level with End"


def test_a_held_direction_far_from_any_stop_is_left_alone():
    cam = Camera()
    cam.distance = 100.0
    sg = SmartGuides()
    sg.track((30.0, 10.0, 7.0), "end")
    base = np.zeros(3)
    up = np.array([0.0, 0.0, 1.0])
    at = up * 20.0
    px, py = _pixel(cam, tuple(at))
    assert sg.stop_on(cam, W, H, px, py, base, up, at) is None


# -- what a typed number measures --------------------------------------------

def test_on_a_tracked_points_guide_a_typed_length_runs_from_that_point():
    cam = _top()
    sg = SmartGuides()
    sg.track((10.0, 15.0, 0.0), "end")
    hit = _resolve(sg, cam, (25.0, 15.0, 0.0), base=(0.0, 0.0, 0.0),
                   nudge=(0, 4))
    assert hit is not None and hit.label == "X from End"
    origin, direction = hit.along
    assert origin == pytest.approx((10.0, 15.0, 0.0))
    assert direction == pytest.approx((1.0, 0.0, 0.0))
    assert hit.measure == "from End"


def test_on_the_last_points_guide_a_typed_length_is_the_legs():
    cam = _top()
    sg = SmartGuides()
    hit = _resolve(sg, cam, (-20.0, 0.0, 0.0), base=(0.0, 0.0, 0.0),
                   nudge=(0, 4))
    origin, direction = hit.along
    assert origin == pytest.approx((0.0, 0.0, 0.0))
    assert direction == pytest.approx((-1.0, 0.0, 0.0))
    assert hit.measure == ""


# -- phase two: borrowed directions and angle steps --------------------------

def test_an_edge_you_rested_on_lends_its_direction_from_the_last_point():
    cam = _top()
    sg = SmartGuides()
    d = np.array([4.0, 3.0, 0.0]) / 5.0
    sg.borrow(tuple(d))
    on = d * 30.0
    hit = _resolve(sg, cam, tuple(on), base=(0.0, 0.0, 0.0), nudge=(2, 3))
    assert hit is not None and hit.label == "Parallel"
    perp = np.array([-d[1], d[0], 0.0]) * 30.0
    hit = _resolve(sg, cam, tuple(perp), base=(0.0, 0.0, 0.0), nudge=(2, 3))
    assert hit is not None and hit.label == "Perpendicular"


def test_edges_meeting_at_the_last_point_lend_theirs_unasked():
    cam = _top()
    sg = SmartGuides()
    d = np.array([4.0, 3.0, 0.0]) / 5.0
    hit = _resolve(sg, cam, tuple(d * 30.0), base=(0.0, 0.0, 0.0),
                   nudge=(2, 3), meeting=(tuple(d),))
    assert hit is not None and hit.label == "Parallel"


def test_parallels_can_be_turned_off():
    cam = _top()
    sg = SmartGuides()
    sg.parallels = False
    d = np.array([4.0, 3.0, 0.0]) / 5.0
    sg.borrow(tuple(d))
    assert _resolve(sg, cam, tuple(d * 30.0), base=(0.0, 0.0, 0.0),
                    nudge=(2, 3)) is None


def test_angle_steps_are_off_until_asked_for():
    cam = _top()
    sg = SmartGuides()
    a = math.radians(30.0)
    on = (30.0 * math.cos(a), 30.0 * math.sin(a), 0.0)
    assert _resolve(sg, cam, on, base=(0.0, 0.0, 0.0), nudge=(2, 2)) is None
    sg.angle_step = 15
    hit = _resolve(sg, cam, on, base=(0.0, 0.0, 0.0), nudge=(2, 2))
    assert hit is not None and hit.label == "30°"


def test_a_guide_meeting_a_curve_is_a_snap():
    """The viewport hands in the edges near the cursor, on screen."""
    cam = _top()
    sg = SmartGuides()
    sg.track((10.0, 15.0, 0.0), "end")
    # a slanted edge crossing the X guide at x = 22
    a3, b3 = np.array([18.0, 11.0, 0.0]), np.array([26.0, 19.0, 0.0])
    sa = cam.project(a3[None], W, H)[0]
    sb = cam.project(b3[None], W, H)[0]
    edges = lambda radius: [(sa, sb)]
    hit = _resolve(sg, cam, (22.0, 15.0, 0.0), nudge=(3, 3), edges_near=edges)
    assert hit is not None and hit.kind == "curve"
    assert hit.point == pytest.approx((22.0, 15.0, 0.0), abs=1e-6)
    assert hit.label == "X from End · on curve"


def test_tracked_points_round_trip_as_plain_values():
    t = Tracked((1.0, 2.0, 3.0), "end", ((1.0, 0.0, 0.0),))
    assert t.point == (1.0, 2.0, 3.0) and t.kind == "end"


def test_a_corner_carries_on_along_each_edge_that_ends_there():
    cam = _top()
    sg = SmartGuides()
    a = np.array([3.0, 4.0, 0.0]) / 5.0
    b = np.array([4.0, -3.0, 0.0]) / 5.0
    sg.track((0.0, 0.0, 0.0), "end", ext=(tuple(a), tuple(b)))
    for d in (a, b):
        hit = _resolve(sg, cam, tuple(d * 25.0), nudge=(2, 2))
        assert hit is not None and hit.label == "Extension"


def test_an_end_carrying_on_along_an_axis_adds_no_second_line():
    sg = SmartGuides()
    sg.track((0.0, 0.0, 0.0), "end", ext=(1.0, 0.0, 0.0))
    assert [g.kind for g in sg.guides(CPlane(), None)] == ["x", "y"]
