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


# ============================================================ Command flows

def _proc():
    import serpentine3d.commands  # noqa: F401
    from serpentine3d.commands.base import CommandContext, CommandProcessor
    from serpentine3d.core.history import History
    from serpentine3d.core.scene import Scene
    from serpentine3d.core.selection import SelectionManager
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    proc = CommandProcessor(ctx)
    return scene, ctx, proc


def test_polygon_offers_its_mode_once_as_a_chip():
    """Inscribed or Circumscribed is the Mode chip's value, as in Rhino:
    the same two words again beside it would be a second way to say it."""
    _scene, _ctx, proc = _proc()
    proc.run("polygon")

    assert dict(proc.option_chips())["Mode"] == "Inscribed"
    assert proc.keyword_chips() == ["Edge", "Star"]
    proc.provide_text("m=Circumscribed")
    assert dict(proc.option_chips())["Mode"] == "Circumscribed"
    proc.cancel()


def test_polygon_default_inscribed_point_radius_diameter_and_math():
    scene, _ctx, proc = _proc()

    # Point pick: 6 sides inscribed radius 10
    assert proc.run("polygon")
    assert dict(proc.option_chips()) == {"NumSides": "6", "Mode": "Inscribed"}
    proc.provide_text("0,0,0")
    proc.provide_text("10,0,0")
    assert not proc.busy
    hex1 = scene.all()[-1]
    assert len(g.edges_of(hex1.shape)) == 6
    assert g.curve_length(hex1.shape) == pytest.approx(60.0, abs=1e-6)

    # Alias 'pg' + typed radius 15
    assert proc.run("pg")
    proc.provide_text("0,0,0")
    proc.provide_text("15")
    assert g.curve_length(scene.all()[-1].shape) == pytest.approx(90.0, abs=1e-6)

    # Diameter=20 -> radius 10 -> circumference 60
    proc.run("polygon")
    proc.provide_text("0,0,0")
    proc.provide_text("d=20")
    assert g.curve_length(scene.all()[-1].shape) == pytest.approx(60.0, abs=1e-6)

    # Switch back via r=1cm+5mm -> radius 15mm -> circumference 90mm
    proc.run("polygon")
    proc.provide_text("0,0,0")
    proc.provide_text("r=1cm+5mm")
    assert g.curve_length(scene.all()[-1].shape) == pytest.approx(90.0, abs=1e-6)


def test_polygon_numsides_and_mode_options_and_session_stickiness():
    scene, ctx, proc = _proc()
    said = []
    ctx.add_echo_listener(said.append)

    # Set NumSides=8 and Mode=Circumscribed via prefixes and math
    proc.run("polygon")
    proc.provide_text("n=16/2")
    proc.provide_text("m=Circumscribed")
    assert dict(proc.option_chips()) == {"NumSides": "8", "Mode": "Circumscribed"}
    proc.provide_text("0,0,0")
    proc.provide_text("10,0,0")
    oct_circ = scene.all()[-1]
    assert len(g.edges_of(oct_circ.shape)) == 8
    # Circumscribed octagon apothem 10 -> side = 20 * tan(pi/8)
    expected_side = 20.0 * math.tan(math.pi / 8.0)
    assert g.curve_length(oct_circ.shape) == pytest.approx(
        8.0 * expected_side, abs=1e-5)

    # Next run remembers NumSides=8 and Mode=Circumscribed
    proc.run("polygon")
    assert dict(proc.option_chips()) == {"NumSides": "8", "Mode": "Circumscribed"}
    # Refuses NumSides < 3 cleanly without overwriting the current value
    proc.provide_text("n=2")
    assert dict(proc.option_chips())["NumSides"] == "8"
    assert any("at least 3" in line for line in said), said
    # Keyword NumSides at first prompt -> IntReq
    proc.provide_text("NumSides")
    proc.provide_text("5")
    assert dict(proc.option_chips())["NumSides"] == "5"
    # Mode back to Inscribed
    proc.provide_text("m=Inscribed")
    assert dict(proc.option_chips())["Mode"] == "Inscribed"
    proc.provide_text("0,0,0")
    # Change NumSides while at the radius prompt
    proc.provide_text("n=4")
    assert dict(proc.option_chips())["NumSides"] == "4"
    proc.provide_text("10,0,0")
    sq = scene.all()[-1]
    assert len(g.edges_of(sq.shape)) == 4

    # Fresh session context opens on factory defaults
    _s2, _c2, fresh_proc = _proc()
    fresh_proc.run("polygon")
    assert dict(fresh_proc.option_chips()) == {
        "NumSides": "6", "Mode": "Inscribed"
    }
    fresh_proc.cancel()


def test_polygon_edge_mode_and_flip():
    scene, _ctx, proc = _proc()

    proc.run("polygon")
    proc.provide_text("n=4")
    proc.provide_text("Edge")
    proc.provide_text("0,0,0")
    proc.provide_text("10")
    sq = scene.all()[-1]
    mn, mx = g.bbox(sq.shape)
    assert mn == pytest.approx((0.0, 0.0, 0.0), abs=1e-6)
    assert mx == pytest.approx((10.0, 10.0, 0.0), abs=1e-6)

    # Flip=Yes mirrors edge build to -Y side
    proc.run("polygon")
    proc.provide_text("Edge")
    proc.provide_text("0,0,0")
    proc.provide_text("f=Yes")
    proc.provide_text("n=4")
    proc.provide_text("10,0,0")
    sq_f = scene.all()[-1]
    mn_f, mx_f = g.bbox(sq_f.shape)
    assert mn_f == pytest.approx((0.0, -10.0, 0.0), abs=1e-6)
    assert mx_f == pytest.approx((10.0, 0.0, 0.0), abs=1e-6)


def test_polygon_star_mode():
    scene, _ctx, proc = _proc()

    proc.run("polygon")
    proc.provide_text("n=5")
    proc.provide_text("Star")
    proc.provide_text("0,0,0")
    proc.provide_text("10,0,0")
    proc.provide_text("4")
    star = scene.all()[-1]
    edges = g.edges_of(star.shape)
    assert len(edges) == 10
    radii = [round(math.dist(g.curve_endpoints(e)[0], (0, 0, 0)), 4)
             for e in edges]
    assert radii == [10.0, 4.0] * 5


def test_polygon_numsides_chip_click_to_edit_in_mainwindow(tmp_path, monkeypatch):
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    from serpentine3d.app import MainWindow
    w = MainWindow()
    w.resize(1200, 800)
    try:
        w.run_command("polygon")
        w.command_line.optionClicked.emit("NumSides")
        assert w.command_line.input.text() == "NumSides=6"
        assert w.command_line.input.selectedText() == "6"
        w.command_line.input.insert("8")
        w.command_line.submit_input()
        assert dict(w.processor.option_chips())["NumSides"] == "8"
    finally:
        w.processor.cancel()
        w.mark_saved()
        w.close()


# ===================================================== UI, Icon, Rhino Map

def test_polygon_toolbar_button_icon_and_rhino_alias_mapping(
        tmp_path, monkeypatch):
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    from PySide6.QtWidgets import QToolBar, QToolButton
    from serpentine3d.app import MainWindow
    from serpentine3d.ui.icons import command_icon
    from serpentine3d.utils.config import RHINO_COMMAND_MAP

    assert RHINO_COMMAND_MAP.get("polygon") == "polygon"
    w = MainWindow()
    try:
        icon = command_icon("polygon")
        assert icon is not None and not icon.isNull()
        bar = w.findChild(QToolBar, "toolPalette")
        buttons = bar.findChildren(QToolButton)
        assert any("(polygon)" in b.toolTip() for b in buttons)
    finally:
        w.processor.cancel()
        w.mark_saved()
        w.close()
