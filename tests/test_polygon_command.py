"""Tests for the Rhino-compatible Polygon (`polygon`) command and geometry."""

from __future__ import annotations

import math

import pytest

from serpentine3d.core import geometry as g


# ============================================================ Geometry layer

def test_make_polygon_inscribed_hexagon():
    shape = g.make_polygon((0, 0, 0), (10, 0, 0), sides=6)
    assert g.is_closed_curve(shape)
    edges = g.edges_of(shape)
    assert len(edges) == 6
    assert all(g.curve_length(e) == pytest.approx(10.0, abs=1e-6)
               for e in edges)
    # Inscribed: every vertex sits at distance 10 from center
    for e in edges:
        p0, _p1 = g.curve_endpoints(e)
        assert math.dist(p0, (0, 0, 0)) == pytest.approx(10.0, abs=1e-6)


def test_make_polygon_circumscribed_square():
    # Apothem = 10 along +X -> square of side 20 from (-10,-10,0) to (10,10,0)
    shape = g.make_polygon((0, 0, 0), (10, 0, 0), sides=4, circumscribed=True)
    assert g.is_closed_curve(shape)
    edges = g.edges_of(shape)
    assert len(edges) == 4
    assert all(g.curve_length(e) == pytest.approx(20.0, abs=1e-6)
               for e in edges)
    mn, mx = g.bbox(shape)
    assert mn == pytest.approx((-10.0, -10.0, 0.0), abs=1e-6)
    assert mx == pytest.approx((10.0, 10.0, 0.0), abs=1e-6)


def test_make_polygon_respects_custom_plane_normal():
    # Front plane: normal=(0, 1, 0), center=(0, 5, 0), corner=(10, 5, 0)
    shape = g.make_polygon((0, 5, 0), (10, 5, 0), sides=6, normal=(0, 1, 0))
    assert g.is_closed_curve(shape)
    mn, mx = g.bbox(shape)
    assert mn[1] == pytest.approx(5.0, abs=1e-6)
    assert mx[1] == pytest.approx(5.0, abs=1e-6)
    assert g.curve_length(shape) == pytest.approx(60.0, abs=1e-6)


def test_make_polygon_edge_builds_from_edge_and_flips():
    square = g.make_polygon_edge((0, 0, 0), (10, 0, 0), sides=4, flip=False)
    assert g.is_closed_curve(square)
    assert len(g.edges_of(square)) == 4
    mn, mx = g.bbox(square)
    assert mn == pytest.approx((0.0, 0.0, 0.0), abs=1e-6)
    assert mx == pytest.approx((10.0, 10.0, 0.0), abs=1e-6)

    flipped = g.make_polygon_edge((0, 0, 0), (10, 0, 0), sides=4, flip=True)
    mn_f, mx_f = g.bbox(flipped)
    assert mn_f == pytest.approx((0.0, -10.0, 0.0), abs=1e-6)
    assert mx_f == pytest.approx((10.0, 0.0, 0.0), abs=1e-6)

    # Custom normal (XZ plane)
    xz_tri = g.make_polygon_edge((0, 0, 0), (10, 0, 0), sides=3,
                                 normal=(0, 1, 0))
    assert len(g.edges_of(xz_tri)) == 3
    mn_xz, mx_xz = g.bbox(xz_tri)
    assert mn_xz[1] == pytest.approx(0.0, abs=1e-6)
    assert mx_xz[1] == pytest.approx(0.0, abs=1e-6)


def test_make_star_polygon_builds_2n_alternating_vertices():
    star = g.make_star_polygon((0, 0, 0), (10, 0, 0), inner_radius=4.0,
                               sides=5)
    assert g.is_closed_curve(star)
    edges = g.edges_of(star)
    assert len(edges) == 10
    radii = [round(math.dist(g.curve_endpoints(e)[0], (0, 0, 0)), 4)
             for e in edges]
    assert radii == [10.0, 4.0] * 5


def test_polygon_builders_reject_invalid_inputs():
    with pytest.raises(g.GeometryError):
        g.make_polygon((0, 0, 0), (10, 0, 0), sides=2)
    with pytest.raises(g.GeometryError):
        g.make_polygon((0, 0, 0), (0, 0, 0), sides=6)
    with pytest.raises(g.GeometryError):
        g.make_polygon_edge((0, 0, 0), (10, 0, 0), sides=2)
    with pytest.raises(g.GeometryError):
        g.make_polygon_edge((5, 5, 0), (5, 5, 0), sides=6)
    with pytest.raises(g.GeometryError):
        g.make_star_polygon((0, 0, 0), (10, 0, 0), inner_radius=0.0, sides=5)
    with pytest.raises(g.GeometryError):
        g.make_star_polygon((0, 0, 0), (10, 0, 0), inner_radius=4.0, sides=2)
