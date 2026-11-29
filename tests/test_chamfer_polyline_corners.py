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


# ============================================================ Command flows

def test_chamfer_command_bevels_rectangle_corner_symmetric_and_asymmetric(env):
    scene, _sel, _hist, _ctx, proc = env
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)),
                     name="Rect")

    proc.run("chamfer")
    proc.click_object(rect.id, at=(8.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(10.0, 2.0, 0.0))
    proc.provide_text("2")

    assert not proc.busy
    curves = [o for o in scene.all() if o.kind == "curve"]
    assert len(curves) == 1
    assert g.is_closed_curve(curves[0].shape)
    assert len(g.edges_of(curves[0].shape)) == 5
    assert g.curve_length(curves[0].shape) == pytest.approx(
        40.0 - 4.0 + math.sqrt(8.0), rel=1e-4)

    # Second corner with asymmetric distances 2,4
    proc.run("chamfer")
    proc.click_object(curves[0].id, at=(10.0, 8.0, 0.0))
    proc.click_object(curves[0].id, at=(8.0, 10.0, 0.0))
    proc.provide_text("2,4")

    assert not proc.busy
    curves = [o for o in scene.all() if o.kind == "curve"]
    assert len(curves) == 1
    assert len(g.edges_of(curves[0].shape)) == 6
    assert g.curve_length(curves[0].shape) == pytest.approx(
        40.0 - 4.0 + math.sqrt(8.0) - 6.0 + math.hypot(2.0, 4.0), rel=1e-4)


def test_chamfer_with_trim_no_adds_standalone_bevel_segment(env):
    scene, _sel, _hist, _ctx, proc = env
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)),
                     name="Rect")

    proc.run("chamfer")
    proc.provide_text("t=No")
    assert dict(proc.option_chips())["Trim"] == "No"
    proc.click_object(rect.id, at=(8.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(10.0, 2.0, 0.0))
    proc.provide_text("2")

    assert not proc.busy
    curves = [o for o in scene.all() if o.kind == "curve"]
    assert len(curves) == 2
    assert len(g.edges_of(scene.get(rect.id).shape)) == 4
    bevel = next(o for o in curves if o.id != rect.id)
    assert g.curve_length(bevel.shape) == pytest.approx(
        math.sqrt(8.0), rel=1e-4)


def test_chamfer_command_refuses_same_or_non_adjacent_sides(env):
    scene, _sel, _hist, ctx, proc = env
    said = []
    ctx.add_echo_listener(said.append)
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)))

    proc.run("chamfer")
    proc.click_object(rect.id, at=(3.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(7.0, 0.0, 0.0))
    proc.provide_text("2")
    assert any("cannot be chamfered with itself" in m for m in said)
    assert len(g.edges_of(scene.get(rect.id).shape)) == 4

    said.clear()
    proc.run("chamfer")
    proc.click_object(rect.id, at=(5.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(5.0, 10.0, 0.0))
    proc.provide_text("2")
    assert any("do not meet at a corner" in m for m in said)
    assert len(g.edges_of(scene.get(rect.id).shape)) == 4


def test_chamfer_delegates_solid_to_chamferedge(env):
    scene, sel, _hist, _ctx, proc = env
    box = scene.add(g.make_box((0.0, 0.0, 0.0), 10.0, 10.0, 10.0))
    sel.set([box.id])

    proc.run("chamfer")
    assert proc.busy
    assert "Chamfer" in proc.prompt_text() or "distance" in proc.prompt_text().lower()
    proc.cancel()


def test_chamfercorners_command_and_rhino_alias_map(env):
    from serpentine3d.utils.config import RHINO_COMMAND_MAP

    assert RHINO_COMMAND_MAP.get("chamfer") == "chamfer"
    assert RHINO_COMMAND_MAP.get("chamfercorners") == "chamfercorners"
    assert RHINO_COMMAND_MAP.get("filletcorners") == "filletcorners"

    scene, _sel, _hist, _ctx, proc = env
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)),
                     name="Rect")
    proc.run("chamfercorners")
    proc.click_object(rect.id)
    proc.provide_text("2")

    assert not proc.busy
    res = scene.all()[-1]
    assert g.is_closed_curve(res.shape)
    assert len(g.edges_of(res.shape)) == 8
    assert g.curve_length(res.shape) == pytest.approx(
        40.0 - 16.0 + 4.0 * math.sqrt(8.0), rel=1e-4)


def test_chamfer_distance_as_long_as_a_side_uses_it_up(env):
    scene, _sel, _hist, _ctx, proc = env
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 4.0, 0.0)))

    proc.run("chamfer")
    proc.click_object(rect.id, at=(8.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(10.0, 2.0, 0.0))
    proc.provide_text("4")

    [c] = [o for o in scene.all() if o.kind == "curve"]
    lengths = sorted(g.curve_length(e) for e in g.edges_of(c.shape))
    assert lengths == pytest.approx([4.0, math.hypot(4.0, 4.0), 6.0, 10.0],
                                    abs=1e-4)
    assert g.is_closed_curve(c.shape)


def test_chamfer_line_used_up_by_distance_leaves_only_bevel_on_other(env):
    scene, _sel, _hist, _ctx, proc = env
    bottom = scene.add(g.make_line((0.0, 0.0, 0.0), (10.0, 0.0, 0.0)))
    right = scene.add(g.make_line((10.0, 0.0, 0.0), (10.0, 4.0, 0.0)))

    proc.run("chamfer")
    proc.click_object(bottom.id, at=(8.0, 0.0, 0.0))
    proc.click_object(right.id, at=(10.0, 2.0, 0.0))
    proc.provide_text("4")

    [c] = [o for o in scene.all() if o.kind == "curve"]
    lengths = sorted(g.curve_length(e) for e in g.edges_of(c.shape))
    assert lengths == pytest.approx([math.hypot(4.0, 4.0), 6.0], abs=1e-4)


def test_chamfer_toolbar_button_and_icon_sit_next_to_fillet(
        tmp_path, monkeypatch):
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    from PySide6.QtWidgets import QToolBar, QToolButton
    from serpentine3d.app import MainWindow
    from serpentine3d.ui.icons import command_icon

    icon = command_icon("chamfer")
    assert icon is not None and not icon.isNull()

    w = MainWindow()
    try:
        bar = w.findChild(QToolBar, "toolPalette")
        buttons = bar.findChildren(QToolButton)
        tips = [b.toolTip() for b in buttons]
        fillet_idx = tips.index("Fillet  (fillet)")
        assert tips[fillet_idx + 1] == "Chamfer  (chamfer)"
        chamfer_btn = buttons[fillet_idx + 1]
        assert not chamfer_btn.icon().isNull()

        chamfer_btn.click()
        assert w.processor.active is not None
        assert w.processor.active.name == "chamfer"
    finally:
        w.processor.cancel()
        w.mark_saved()
        w.close()
