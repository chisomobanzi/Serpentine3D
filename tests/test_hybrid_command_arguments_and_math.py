"""Hybrid command arguments, session-sticky options, and math/unit expressions.

Numeric, length, coordinate, and parameter=value inputs accept safe
arithmetic (+, -, *, /, parentheses), fractions, pi/sqrt, and mixed units
(e.g. 25/2, 2cm+5mm, 10+5,20/2). Options can be clicked to cycle or edit
inline, typed as parameter=value in one step, and remembered across runs.
"""

from __future__ import annotations

import math

import pytest

from serpentine3d.commands.base import (
    CommandContext,
    IntReq,
    LengthReq,
    NumberReq,
    PointReq,
    parse_point,
    parse_value,
)
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.utils.units import parse_length


# =========================================================== Part 1: Math & Units

def test_eval_number_expr_evaluates_arithmetic_fractions_and_math():
    from serpentine3d.utils.math_expr import eval_number_expr

    assert eval_number_expr("25/2") == pytest.approx(12.5)
    assert eval_number_expr("10 + 5 * 2") == pytest.approx(20.0)
    assert eval_number_expr("(10 + 20) / 3") == pytest.approx(10.0)
    assert eval_number_expr("-5 + 2.5") == pytest.approx(-2.5)
    assert eval_number_expr("2 * pi") == pytest.approx(2.0 * math.pi)
    assert eval_number_expr("sqrt(144)") == pytest.approx(12.0)

    # Unsafe or invalid expressions return None
    assert eval_number_expr("") is None
    assert eval_number_expr("1/0") is None
    assert eval_number_expr("sqrt(-1)") is None
    assert eval_number_expr("__import__('os').system('echo hi')") is None
    assert eval_number_expr("2 ** 3") is None


def test_eval_length_expr_and_parse_length_handle_mixed_units_and_fractions():
    from serpentine3d.utils.math_expr import eval_length_expr

    assert eval_length_expr("25/2", "mm") == pytest.approx(12.5)
    assert eval_length_expr("25/2mm", "mm") == pytest.approx(12.5)
    assert eval_length_expr("25/2mm", "cm") == pytest.approx(1.25)
    assert eval_length_expr("2cm + 5mm", "mm") == pytest.approx(25.0)
    assert eval_length_expr("1in - 5.4mm", "mm") == pytest.approx(20.0)
    assert eval_length_expr("(10cm + 50mm) / 3", "mm") == pytest.approx(50.0)
    assert eval_length_expr('3\'6" + 2"', "in") == pytest.approx(44.0)

    # parse_length delegates expressions seamlessly
    assert parse_length("2cm+5mm", "mm") == pytest.approx(25.0)
    assert parse_length("3/8in", "in") == pytest.approx(0.375)
    assert parse_length("2*pi", "mm") == pytest.approx(2.0 * math.pi)
    assert parse_length('3\'-6 1/2"', "in") == pytest.approx(42.5)


def test_coordinates_and_requests_accept_math_and_unit_expressions():
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))

    pt = parse_point("10+5,20/2,2*3", units="mm")
    assert pt == pytest.approx((15.0, 10.0, 6.0))

    rel = parse_point("@2cm+5mm,10/2", last_point=(5.0, 5.0, 0.0), units="mm")
    assert rel == pytest.approx((30.0, 10.0, 0.0))

    polar = parse_point("20/2<90/2", last_point=(0.0, 0.0, 0.0), units="mm")
    assert polar == pytest.approx((10.0 * math.cos(math.radians(45.0)),
                                  10.0 * math.sin(math.radians(45.0)), 0.0))

    ok_n, val_n = parse_value(NumberReq("Angle"), "360/4", ctx)
    assert ok_n and val_n == pytest.approx(90.0)

    ok_l, val_l = parse_value(LengthReq("Height"), "2cm+5mm", ctx)
    assert ok_l and val_l == pytest.approx(25.0)

    ok_i, val_i = parse_value(IntReq("Degree"), "6/2", ctx)
    assert ok_i and val_i == 3 and isinstance(val_i, int)

    ok_bad_i, _ = parse_value(IntReq("Degree"), "5/2", ctx)
    assert not ok_bad_i

    ok_p, val_p = parse_value(
        PointReq("Radius", number_from=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))),
        "2cm+5mm",
        ctx,
    )
    assert ok_p and val_p == pytest.approx((25.0, 0.0, 0.0))
