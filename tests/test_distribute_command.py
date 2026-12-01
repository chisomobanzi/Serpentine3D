"""Tests for bounding-box distribution helpers and the distribute command."""

from __future__ import annotations

import math
import pytest

from serpentine3d.core import geometry as g


def test_axis_interval_cardinal_and_diagonal():
    from serpentine3d.commands.transform import _axis_interval

    box = g.make_box((2, 4, 6), 10, 20, 30)
    assert _axis_interval(box, (1.0, 0.0, 0.0)) == pytest.approx((2.0, 12.0), abs=1e-6)
    assert _axis_interval(box, (0.0, 1.0, 0.0)) == pytest.approx((4.0, 24.0), abs=1e-6)
    assert _axis_interval(box, (0.0, 0.0, 1.0)) == pytest.approx((6.0, 36.0), abs=1e-6)
    d = 1.0 / math.sqrt(2.0)
    assert _axis_interval(box, (d, d, 0.0)) == pytest.approx(
        ((2.0 + 4.0) * d, (12.0 + 24.0) * d), abs=1e-6)


def test_distribute_shifts_gap_unequal_widths():
    from serpentine3d.commands.transform import _distribute_shifts

    intervals = [(0.0, 20.0), (22.0, 26.0), (44.0, 50.0)]
    assert _distribute_shifts(intervals, mode="Gap") == pytest.approx(
        [0.0, 8.0, 0.0], abs=1e-6)


def test_distribute_shifts_centers_unequal_widths():
    from serpentine3d.commands.transform import _distribute_shifts

    intervals = [(0.0, 20.0), (22.0, 26.0), (44.0, 50.0)]
    assert _distribute_shifts(intervals, mode="Centers") == pytest.approx(
        [0.0, 4.5, 0.0], abs=1e-6)


def test_distribute_shifts_unsorted_order():
    from serpentine3d.commands.transform import _distribute_shifts

    intervals = [(44.0, 50.0), (0.0, 20.0), (22.0, 26.0)]
    assert _distribute_shifts(intervals, mode="Gap") == pytest.approx(
        [0.0, 0.0, 8.0], abs=1e-6)


def test_distribute_shifts_overlapping_negative_gap():
    from serpentine3d.commands.transform import _distribute_shifts

    intervals = [(0.0, 20.0), (2.0, 18.0), (10.0, 30.0)]
    assert _distribute_shifts(intervals, mode="Gap") == pytest.approx(
        [0.0, 5.0, 0.0], abs=1e-6)


@pytest.mark.parametrize("intervals", [
    [],
    [(0.0, 10.0)],
    [(0.0, 10.0), (20.0, 30.0)],
])
def test_distribute_shifts_fewer_than_three(intervals):
    from serpentine3d.commands.transform import _distribute_shifts

    assert _distribute_shifts(intervals) == [0.0] * len(intervals)
