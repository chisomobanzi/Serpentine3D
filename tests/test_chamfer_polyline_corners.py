"""Chamfer rounds/bevels corners inside a rectangle, star, or polyline,
and ChamferCorners bevels every sharp vertex of a polyline at once.
"""

from __future__ import annotations

import math

import pytest

from serpentine3d.core import geometry as g


# ============================================================ Geometry layer

def test_chamfer_curves_supports_separate_lines_and_polyline_arms():
    a = g.make_line((0.0, 0.0, 0.0), (10.0, 0.0, 0.0))
    b = g.make_line((10.0, 0.0, 0.0), (10.0, 10.0, 0.0))
    ea, bevel, eb = g.chamfer_curves(a, b, 2.0, 4.0)
    joined = g.join_curves([ea, bevel, eb])
    assert g.curve_length(joined) == pytest.approx(
        10.0 - 2.0 + 10.0 - 4.0 + math.hypot(2.0, 4.0), rel=1e-4)

    # Multi-segment open polyline arm + single line
    poly = g.make_polyline([
        (0.0, -5.0, 0.0), (0.0, 0.0, 0.0), (10.0, 0.0, 0.0),
    ])
    ea2, bevel2, eb2 = g.chamfer_curves(
        poly, b, 2.0, near_a=(8.0, 0.0, 0.0), near_b=(10.0, 2.0, 0.0))
    joined2 = g.join_curves([ea2, bevel2, eb2])
    assert len(g.edges_of(joined2)) == 4
    assert g.curve_length(joined2) == pytest.approx(
        5.0 + 10.0 + 10.0 - 4.0 + math.sqrt(8.0), rel=1e-4)


def test_chamfer_polyline_corner_symmetric_and_asymmetric_on_rectangle():
    rect = g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0))
    joined, bevel = g.chamfer_polyline_corner(
        rect, 2.0, near_a=(8.0, 0.0, 0.0), near_b=(10.0, 2.0, 0.0))
    assert g.is_closed_curve(joined)
    assert len(g.edges_of(joined)) == 5
    assert g.curve_length(bevel) == pytest.approx(math.sqrt(8.0), rel=1e-4)
    assert g.curve_length(joined) == pytest.approx(
        40.0 - 4.0 + math.sqrt(8.0), rel=1e-4)

    # Asymmetric distances (d1=2 along first pick, d2=4 along second pick)
    joined_asym, bevel_asym = g.chamfer_polyline_corner(
        rect, 2.0, 4.0, near_a=(8.0, 0.0, 0.0), near_b=(10.0, 2.0, 0.0))
    assert g.is_closed_curve(joined_asym)
    assert len(g.edges_of(joined_asym)) == 5
    assert g.curve_length(bevel_asym) == pytest.approx(
        math.hypot(2.0, 4.0), rel=1e-4)
    assert g.curve_length(joined_asym) == pytest.approx(
        40.0 - 6.0 + math.hypot(2.0, 4.0), rel=1e-4)


def test_chamfer_polyline_corner_sequential_and_open_polyline():
    rect = g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0))
    c1, _ = g.chamfer_polyline_corner(
        rect, 2.0, near_a=(8.0, 0.0, 0.0), near_b=(10.0, 2.0, 0.0))
    c2, _ = g.chamfer_polyline_corner(
        c1, 2.0, near_a=(10.0, 8.0, 0.0), near_b=(8.0, 10.0, 0.0))
    assert g.is_closed_curve(c2)
    assert len(g.edges_of(c2)) == 6
    assert g.curve_length(c2) == pytest.approx(
        40.0 - 8.0 + 2.0 * math.sqrt(8.0), rel=1e-4)

    # Open polyline
    poly = g.make_polyline([
        (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (20.0, 10.0, 0.0),
    ])
    open_cham, _ = g.chamfer_polyline_corner(
        poly, 2.0, near_a=(8.0, 0.0, 0.0), near_b=(10.0, 2.0, 0.0))
    assert not g.is_closed_curve(open_cham)
    assert len(g.edges_of(open_cham)) == 4
    assert g.curve_length(open_cham) == pytest.approx(
        30.0 - 4.0 + math.sqrt(8.0), rel=1e-4)


def test_chamfer_polyline_corner_rejects_same_or_non_adjacent_segments():
    rect = g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0))
    with pytest.raises(g.GeometryError):
        g.chamfer_polyline_corner(
            rect, 2.0, near_a=(3.0, 0.0, 0.0), near_b=(7.0, 0.0, 0.0))
    with pytest.raises(g.GeometryError):
        g.chamfer_polyline_corner(
            rect, 2.0, near_a=(5.0, 0.0, 0.0), near_b=(5.0, 10.0, 0.0))


def test_chamfer_corners_closed_and_open_polylines():
    rect = g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0))
    beveled = g.chamfer_corners(rect, 2.0)
    assert g.is_closed_curve(beveled)
    assert len(g.edges_of(beveled)) == 8
    assert g.curve_length(beveled) == pytest.approx(
        40.0 - 16.0 + 4.0 * math.sqrt(8.0), rel=1e-4)

    # Regular hexagon
    hex_shape = g.make_polyline(
        [(10.0 * math.cos(i * math.pi / 3.0),
          10.0 * math.sin(i * math.pi / 3.0), 0.0)
         for i in range(6)],
        closed=True,
    )
    hex_bev = g.chamfer_corners(hex_shape, 1.0)
    assert g.is_closed_curve(hex_bev)
    assert len(g.edges_of(hex_bev)) == 12

    # Open polyline
    poly = g.make_polyline([
        (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (20.0, 10.0, 0.0),
    ])
    open_bev = g.chamfer_corners(poly, 2.0)
    assert not g.is_closed_curve(open_bev)
    assert len(g.edges_of(open_bev)) == 5
    assert g.curve_length(open_bev) == pytest.approx(
        30.0 - 8.0 + 2.0 * math.sqrt(8.0), rel=1e-4)

    # Invalid distance / overlap rejection
    with pytest.raises(g.GeometryError):
        g.chamfer_corners(rect, 0.0)
    with pytest.raises(g.GeometryError):
        g.chamfer_corners(rect, 6.0)
