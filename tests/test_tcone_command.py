"""Tests for make_cone edge cases, the tcone command, and Cone/TCone icons."""

import math
import pytest

from serpentine3d.core import geometry as g


def _frustum_volume(r1: float, r2: float, h: float) -> float:
    return math.pi * h * (r1 * r1 + r1 * r2 + r2 * r2) / 3.0


def test_make_cone_frustum_volume():
    shape = g.make_cone((0, 0, 0), 10.0, 5.0, 20.0)
    assert g.volume(shape) == pytest.approx(_frustum_volume(10.0, 5.0, 20.0), rel=1e-4)


def test_make_cone_equal_radii_falls_back_to_cylinder():
    shape = g.make_cone((0, 0, 0), 10.0, 10.0, 20.0)
    assert g.volume(shape) == pytest.approx(math.pi * 100.0 * 20.0, rel=1e-4)


@pytest.mark.parametrize("r1,r2,h", [
    (-1.0, 5.0, 10.0),
    (5.0, -1.0, 10.0),
    (0.0, 0.0, 10.0),
    (10.0, 5.0, 0.0),
])
def test_make_cone_rejects_degenerate_inputs(r1, r2, h):
    with pytest.raises(g.GeometryError):
        g.make_cone((0, 0, 0), r1, r2, h)
