"""Tests for make_pyramid, the pyramid command, and the Pyramid toolbar icon."""

from __future__ import annotations

import math
import pytest

from serpentine3d.core import geometry as g


def test_make_pyramid_square_inscribed():
    shape = g.make_pyramid((0, 0, 0), (10, 0, 0), 15.0, sides=4)
    assert g.is_valid(shape)
    assert g.shape_kind(shape) == "solid"
    assert len(g.faces_of(shape)) == 5
    assert g.volume(shape) == pytest.approx(1000.0, rel=1e-4)


def test_make_pyramid_square_circumscribed():
    shape = g.make_pyramid((0, 0, 0), (5, 0, 0), 12.0, sides=4, circumscribed=True)
    assert g.is_valid(shape)
    assert g.shape_kind(shape) == "solid"
    assert len(g.faces_of(shape)) == 5
    assert g.volume(shape) == pytest.approx(400.0, rel=1e-4)


def test_make_pyramid_triangle_and_hexagon():
    tri = g.make_pyramid((0, 0, 0), (10, 0, 0), 12.0, sides=3)
    assert g.is_valid(tri) and g.shape_kind(tri) == "solid"
    assert len(g.faces_of(tri)) == 4
    expected_tri = (3.0 * math.sqrt(3.0) / 4.0 * 100.0) * 12.0 / 3.0
    assert g.volume(tri) == pytest.approx(expected_tri, rel=1e-4)

    hx = g.make_pyramid((0, 0, 0), (10, 0, 0), 20.0, sides=6)
    assert g.is_valid(hx) and g.shape_kind(hx) == "solid"
    assert len(g.faces_of(hx)) == 7
    expected_hx = (3.0 * math.sqrt(3.0) / 2.0 * 100.0) * 20.0 / 3.0
    assert g.volume(hx) == pytest.approx(expected_hx, rel=1e-4)


def test_make_pyramid_from_wire_edge_base():
    base = g.make_polygon_edge((0, 0, 0), (10, 0, 0), sides=4)
    shape = g.make_pyramid_from_wire(base, (5, 5, 12))
    assert g.is_valid(shape)
    assert g.shape_kind(shape) == "solid"
    assert g.volume(shape) == pytest.approx(400.0, rel=1e-4)


def test_make_pyramid_negative_height():
    shape = g.make_pyramid((0, 0, 0), (10, 0, 0), -15.0, sides=4)
    assert g.is_valid(shape)
    assert g.shape_kind(shape) == "solid"
    assert g.volume(shape) == pytest.approx(1000.0, rel=1e-4)
    lo, hi = g.bbox(shape)
    assert lo[2] == pytest.approx(-15.0, abs=1e-3)
    assert hi[2] == pytest.approx(0.0, abs=1e-3)


@pytest.mark.parametrize("kwargs", [
    {"sides": 2},
    {"height": 0.0},
    {"radius_point": (0, 0, 0)},
])
def test_make_pyramid_rejects_degenerate_inputs(kwargs):
    params = {"center": (0, 0, 0), "radius_point": (10, 0, 0), "height": 15.0, **kwargs}
    with pytest.raises(g.GeometryError):
        g.make_pyramid(**params)


def test_make_pyramid_from_wire_rejects_coplanar_apex():
    base = g.make_polygon((0, 0, 0), (10, 0, 0), sides=4)
    with pytest.raises(g.GeometryError):
        g.make_pyramid_from_wire(base, (2, 3, 0))
