"""Tests for make_tube, the tube command, and the Tube toolbar icon."""

import math
import pytest

from serpentine3d.core import geometry as g


def _tube_volume(r_outer: float, r_inner: float, h: float) -> float:
    return math.pi * (r_outer * r_outer - r_inner * r_inner) * h


def test_make_tube_volume_and_bbox():
    shape = g.make_tube((0, 0, 0), 10.0, 6.0, 20.0)
    assert g.volume(shape) == pytest.approx(_tube_volume(10.0, 6.0, 20.0), rel=1e-4)
    lo, hi = g.bbox(shape)
    assert (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) == pytest.approx(
        (20.0, 20.0, 20.0), abs=1e-3
    )


def test_make_tube_swaps_radii_if_inner_exceeds_outer():
    shape = g.make_tube((0, 0, 0), 6.0, 10.0, 20.0)
    assert g.volume(shape) == pytest.approx(_tube_volume(10.0, 6.0, 20.0), rel=1e-4)


@pytest.mark.parametrize("r1,r2,h", [
    (10.0, 10.0, 20.0),
    (10.0, 0.0, 20.0),
    (0.0, 10.0, 20.0),
    (-2.0, 5.0, 20.0),
    (10.0, 5.0, 0.0),
])
def test_make_tube_rejects_degenerate_inputs(r1, r2, h):
    with pytest.raises(g.GeometryError):
        g.make_tube((0, 0, 0), r1, r2, h)
