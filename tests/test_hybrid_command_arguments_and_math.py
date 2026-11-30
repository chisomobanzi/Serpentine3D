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


# ======================================= Part 2: parameter=value & Session Sticky

def _obj_size(obj):
    lo, hi = obj.bbox()
    return tuple(round(float(b - a), 4) for a, b in zip(lo, hi))


def _ghost_size(vp):
    import numpy as np
    tris, segs = vp._ghost_geometry()
    pts = [arr for arr in (tris, segs) if arr is not None and len(arr)]
    assert pts, "expected ghost geometry"
    all_pts = np.concatenate(pts, axis=0)
    return tuple(round(float(b - a), 4)
                 for a, b in zip(all_pts.min(axis=0), all_pts.max(axis=0)))


def test_radial_parameter_equals_value_works_in_one_step():
    import serpentine3d.commands  # noqa: F401
    from serpentine3d.commands.base import CommandProcessor
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    proc = CommandProcessor(ctx)

    # Diameter=20 on circle
    proc.run("circle")
    proc.provide_text("0,0,0")
    proc.provide_text("Diameter=20")
    assert not proc.busy
    assert _obj_size(scene.all()[-1])[:2] == pytest.approx((20.0, 20.0), abs=1e-2)

    # Short prefix + math expression: d=25/2 (diameter 12.5)
    proc.run("circle")
    proc.provide_text("0,0,0")
    proc.provide_text("d=25/2")
    assert not proc.busy
    assert _obj_size(scene.all()[-1])[:2] == pytest.approx((12.5, 12.5), abs=1e-2)

    # Radius with mixed units: r=2cm+5mm (radius 25 -> diameter 50)
    proc.run("sphere")
    proc.provide_text("0,0,0")
    proc.provide_text("r=2cm+5mm")
    assert not proc.busy
    assert _obj_size(scene.all()[-1]) == pytest.approx((50.0, 50.0, 50.0), abs=1e-2)

    # Cylinder with d=20
    proc.run("cylinder")
    proc.provide_text("0,0,0")
    proc.provide_text("d=20")
    proc.provide_text("10")
    assert _obj_size(scene.all()[-1]) == pytest.approx((20.0, 20.0, 10.0), abs=1e-2)


def test_radial_parameter_equals_value_locks_live_preview_and_click(
        tmp_path, monkeypatch):
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    from serpentine3d.app import MainWindow
    w = MainWindow()
    w.resize(1200, 800)
    w.set_view_layout("single")
    try:
        w.run_command("circle")
        w._on_point_picked((0.0, 0.0, 0.0))
        w.command_line.input.setText("d=20")
        w._live_preview("d=20")
        w._on_mouse_world((90.0, 40.0, 0.0))
        assert _ghost_size(w.viewport)[:2] == pytest.approx((20.0, 20.0), abs=1e-2)

        w._on_point_picked((90.0, 40.0, 0.0))
        assert not w.processor.busy
        assert _obj_size(w.scene.all()[-1])[:2] == pytest.approx((20.0, 20.0), abs=1e-2)
    finally:
        w.processor.cancel()
        w.mark_saved()
        w.close()


def test_prefix_parameter_assignments_on_fillet_curve_and_extrude():
    import serpentine3d.commands  # noqa: F401
    from serpentine3d.commands.base import CommandProcessor
    from serpentine3d.core import geometry as g
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    proc = CommandProcessor(ctx)

    # Fillet: r=4/2, t=No
    a = scene.add(g.make_line((0.0, 0.0, 0.0), (10.0, 0.0, 0.0)))
    b = scene.add(g.make_line((10.0, 0.0, 0.0), (10.0, 10.0, 0.0)))
    proc.run("fillet")
    proc.provide_text("r=4/2")
    proc.provide_text("t=No")
    assert dict(proc.option_chips()) == {"Radius": "2", "Trim": "No"}
    proc.click_object(a.id, at=(9.0, 0.0, 0.0))
    proc.click_object(b.id, at=(10.0, 1.0, 0.0))
    assert len(scene.all()) == 3

    # Curve: Degree=4/2 chip and d=2 prefix
    proc.run("curve")
    assert dict(proc.option_chips())["Degree"] == "3"
    proc.provide_text("d=4/2")
    assert dict(proc.option_chips())["Degree"] == "2"
    for pt in ("0,0", "5,5", "10,0", "15,5"):
        proc.provide_text(pt)
    proc.provide_text("")
    assert g.curve_degree(scene.all()[-1].shape) == 2

    # Extrude: c=No, b=Yes
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)))
    proc.run("extrude")
    proc.provide([rect])
    proc.provide_text("c=No")
    proc.provide_text("b=Yes")
    assert dict(proc.option_chips()) == {"Cap": "No", "BothSides": "Yes"}
    proc.provide_text("5")
    assert _obj_size(scene.all()[-1])[2] == pytest.approx(10.0, abs=1e-3)


def test_session_sticky_options_persist_across_runs_of_one_session():
    import serpentine3d.commands  # noqa: F401
    from serpentine3d.commands.base import CommandProcessor
    from serpentine3d.core import geometry as g
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    proc = CommandProcessor(ctx)

    # Radial mode sticks to Diameter across circle runs
    proc.run("circle")
    proc.provide_text("0,0,0")
    proc.provide_text("Diameter")
    proc.provide_text("20")

    proc.run("circle")
    proc.provide_text("0,0,0")
    assert "Diameter" in proc.prompt_text()
    proc.provide_text("30")
    assert _obj_size(scene.all()[-1])[:2] == pytest.approx((30.0, 30.0), abs=1e-2)

    # Extrude BothSides sticks
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)))
    proc.run("extrude")
    proc.provide([rect])
    proc.provide_text("b=Yes")
    proc.provide_text("4")

    proc.run("extrude")
    proc.provide([rect])
    assert dict(proc.option_chips())["BothSides"] == "Yes"
    proc.cancel()

    # Another session (window or Document) opens on the factory defaults
    other = CommandProcessor(
        CommandContext(scene, SelectionManager(scene), History(scene)))
    other.run("circle")
    other.provide_text("0,0,0")
    assert "Radius" in other.prompt_text()
    other.cancel()
    proc.run("circle")
    proc.provide_text("0,0,0")
    assert "Diameter" in proc.prompt_text()
    proc.cancel()


# ===================================== Part 3: Click-to-Edit Numeric Option Chips

def test_clicking_numeric_option_chip_prefills_and_toggle_chip_cycles(
        tmp_path, monkeypatch):
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    from serpentine3d.app import MainWindow
    from serpentine3d.core import geometry as g
    w = MainWindow()
    w.resize(1200, 800)
    try:
        # Fillet: numeric chip pre-fills "Radius=0" with "0" selected;
        # toggle chip cycles
        w.run_command("fillet")
        w.command_line.optionClicked.emit("Radius")
        assert w.command_line.input.text() == "Radius=0"
        assert w.command_line.input.selectedText() == "0"

        # Typing replacement value and submitting sets Radius=5
        w.command_line.input.insert("10/2")
        w.command_line.submit_input()
        assert dict(w.processor.option_chips())["Radius"] == "5"

        # Toggle chip cycles immediately without touching input box
        w.command_line.optionClicked.emit("Trim")
        assert dict(w.processor.option_chips())["Trim"] == "No"
        assert w.command_line.input.text() == ""
        w.processor.cancel()

        # Curve: numeric chip pre-fills "Degree=3" with "3" selected
        w.run_command("curve")
        w.command_line.optionClicked.emit("Degree")
        assert w.command_line.input.text() == "Degree=3"
        assert w.command_line.input.selectedText() == "3"
        w.command_line.input.clear()
        w.processor.cancel()

        # Extrude: BothSides toggle chip cycles immediately
        rect = w.scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)))
        w.run_command("extrude")
        w.processor.provide([rect])
        w.command_line.optionClicked.emit("BothSides")
        assert dict(w.processor.option_chips())["BothSides"] == "Yes"
        assert w.command_line.input.text() == ""
    finally:
        w.processor.cancel()
        w.mark_saved()
        w.close()


# ================================================ Part 4: Where they stop

def test_a_radius_shortcut_is_not_a_point_where_diameter_means_something_else():
    """Ellipse's first prompt offers Diameter (draw from an axis), and asks
    for a center: `d=20` there is not a center 10 along the X axis."""
    from serpentine3d.scripting import Document

    doc = Document()
    for typed in ("d=20", "r=5", "Diameter=20"):
        doc._proc.run("ellipse")
        doc._proc.provide_text(typed)
        assert doc._proc.prompt_text().startswith("Center of ellipse"), typed
        assert doc._ctx.last_point is None, typed
        doc._proc.cancel()


def test_a_script_is_not_steered_by_options_chosen_in_another_document():
    """Options stick for the session of one window or Document: a script in
    a new Document asks for radius 10 and gets radius 10, whatever another
    one chose before it."""
    from serpentine3d.scripting import Document

    first = Document()
    first.run("circle", ["0,0,0", "Diameter", "20"])
    first.run("circle", ["0,0,0", "10"])
    assert _obj_size(first.scene.all()[-1])[0] == pytest.approx(10.0)

    second = Document()
    second.run("circle", ["0,0,0", "10"])
    assert _obj_size(second.scene.all()[-1])[0] == pytest.approx(20.0)


@pytest.mark.parametrize("command", ["move", "copy"])
def test_vertical_opens_on_no_however_the_last_run_ended(command):
    import serpentine3d.commands  # noqa: F401
    from serpentine3d.commands.base import CommandProcessor
    from serpentine3d.core import geometry as g
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    proc = CommandProcessor(ctx)
    box = scene.add(g.make_box((0, 0, 0), 10, 10, 10))
    proc.run(command)
    proc.provide([box])
    proc.set_option("Vertical")
    assert dict(proc.option_chips())["Vertical"] == "Yes"
    proc.cancel()
    proc.run(command)
    proc.provide([box])
    assert dict(proc.option_chips())["Vertical"] == "No"
    proc.cancel()


@pytest.mark.parametrize("text", ["1+" * 5000 + "1", "-" * 20000 + "1"],
                         ids=["5000 additions", "20000 minus signs"])
def test_an_expression_too_deep_to_read_is_refused_not_raised(text):
    from serpentine3d.utils.math_expr import eval_number_expr

    assert eval_number_expr(text) is None
    assert parse_length(text, "mm") is None


def test_a_curve_degree_below_one_is_refused_from_the_chip_as_at_its_prompt():
    import serpentine3d.commands  # noqa: F401
    from serpentine3d.commands.base import CommandProcessor
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    proc = CommandProcessor(ctx)
    said = []
    ctx.add_echo_listener(said.append)
    proc.run("curve")
    proc.provide_text("Degree=0")
    assert dict(proc.option_chips())["Degree"] == "3"
    assert any("at least 1" in line for line in said), said
    proc.cancel()
