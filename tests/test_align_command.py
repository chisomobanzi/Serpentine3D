"""Tests for CPlane bounding-box alignment helpers and the align command."""

from __future__ import annotations

import pytest

from serpentine3d.core import geometry as g
from serpentine3d.core.cplane import PRESETS


def test_cplane_uv_bounds_top_front_right():
    from serpentine3d.commands.transform import _cplane_uv_bounds

    box = g.make_box((2, 4, 6), 10, 20, 30)
    assert _cplane_uv_bounds(box, PRESETS["top"]()) == pytest.approx(
        (2.0, 12.0, 4.0, 24.0), abs=1e-6)
    assert _cplane_uv_bounds(box, PRESETS["front"]()) == pytest.approx(
        (2.0, 12.0, 6.0, 36.0), abs=1e-6)
    assert _cplane_uv_bounds(box, PRESETS["right"]()) == pytest.approx(
        (4.0, 24.0, 6.0, 36.0), abs=1e-6)


@pytest.mark.parametrize("mode,expected", [
    ("Left", [(0.0, 0.0), (-20.0, 0.0)]),
    ("Right", [(30.0, 0.0), (0.0, 0.0)]),
    ("Bottom", [(0.0, 0.0), (0.0, -30.0)]),
    ("Top", [(0.0, 40.0), (0.0, 0.0)]),
    ("HorizCenter", [(0.0, 20.0), (0.0, -15.0)]),
    ("VertCenter", [(15.0, 0.0), (-10.0, 0.0)]),
    ("Concentric", [(15.0, 20.0), (-10.0, -15.0)]),
])
def test_align_deltas_all_seven_modes_to_selection(mode, expected):
    from serpentine3d.commands.transform import _align_deltas

    bounds = [(0.0, 10.0, 0.0, 10.0), (20.0, 40.0, 30.0, 50.0)]
    deltas = _align_deltas(bounds, mode)
    assert len(deltas) == 2
    for got, exp in zip(deltas, expected):
        assert got == pytest.approx(exp, abs=1e-6)


def test_align_deltas_with_explicit_target_uv():
    from serpentine3d.commands.transform import _align_deltas

    bounds = [(0.0, 10.0, 0.0, 10.0), (20.0, 40.0, 30.0, 50.0)]
    assert _align_deltas(bounds, "Left", target_uv=(50.0, 100.0)) == pytest.approx(
        [(50.0, 0.0), (30.0, 0.0)], abs=1e-6)
    assert _align_deltas(bounds, "Top", target_uv=(50.0, 100.0)) == pytest.approx(
        [(0.0, 90.0), (0.0, 50.0)], abs=1e-6)
    assert _align_deltas(bounds, "Concentric", target_uv=(50.0, 100.0)) == pytest.approx(
        [(45.0, 95.0), (20.0, 60.0)], abs=1e-6)
