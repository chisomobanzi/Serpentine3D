"""Fillet rounds a single corner inside a rectangle, star, or polyline.

Rectangles and polylines are stored as a single joined curve, so clicking
two adjacent sides picks the same curve object twice. Fillet resolves which
two segments were clicked and rounds their shared corner in place without
requiring Explode first.
"""

from __future__ import annotations

import math

import pytest

from serpentine3d.core import geometry as g


def _curves(scene):
    return [o for o in scene.all() if o.kind == "curve"]


def _star_points(outer=20.0, inner=8.0, points=5):
    pts = []
    for i in range(points * 2):
        ang = math.pi / 2 + i * math.pi / points
        rad = outer if i % 2 == 0 else inner
        pts.append((rad * math.cos(ang), rad * math.sin(ang), 0.0))
    return pts


def test_fillet_rounds_one_corner_of_a_rectangle_in_place(env):
    scene, _sel, _hist, _ctx, proc = env
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)),
                     name="Rect")
    proc.run("fillet")
    proc.provide_text("2")
    proc.click_object(rect.id, at=(8.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(10.0, 2.0, 0.0))

    assert not proc.busy
    curves = _curves(scene)
    assert len(curves) == 1
    assert curves[0].id == rect.id
    assert g.is_closed_curve(curves[0].shape)
    assert len(g.edges_of(curves[0].shape)) == 5
    assert g.curve_length(curves[0].shape) == pytest.approx(
        40.0 - 4.0 + math.pi, rel=1e-3)


def test_fillet_rounds_multiple_rectangle_corners_sequentially(env):
    scene, _sel, _hist, _ctx, proc = env
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)),
                     name="Rect")

    # Corner 1: bottom-right (10, 0)
    proc.run("fillet")
    proc.provide_text("2")
    proc.click_object(rect.id, at=(8.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(10.0, 2.0, 0.0))

    # Corner 2: top-right (10, 10)
    proc.run("fillet")
    proc.click_object(rect.id, at=(10.0, 8.0, 0.0))
    proc.click_object(rect.id, at=(8.0, 10.0, 0.0))

    # Corner 3: top-left (0, 10)
    proc.run("fillet")
    proc.click_object(rect.id, at=(2.0, 10.0, 0.0))
    proc.click_object(rect.id, at=(0.0, 8.0, 0.0))

    curves = _curves(scene)
    assert len(curves) == 1
    assert g.is_closed_curve(curves[0].shape)
    assert len(g.edges_of(curves[0].shape)) == 7
    assert g.curve_length(curves[0].shape) == pytest.approx(
        40.0 - 12.0 + 3.0 * math.pi, rel=1e-3)


def test_fillet_rounds_outer_tip_and_inner_valley_of_a_star(env):
    scene, _sel, _hist, _ctx, proc = env
    pts = _star_points()
    star = scene.add(g.make_polyline(pts, closed=True), name="Star")

    # Outer acute tip at pts[0]
    p_a = tuple((a + b) / 2 for a, b in zip(pts[0], pts[1]))
    p_b = tuple((a + b) / 2 for a, b in zip(pts[0], pts[9]))
    proc.run("fillet")
    proc.provide_text("1.5")
    proc.click_object(star.id, at=p_a)
    proc.click_object(star.id, at=p_b)

    curves = _curves(scene)
    assert len(curves) == 1
    assert g.is_closed_curve(curves[0].shape)
    assert len(g.edges_of(curves[0].shape)) == 11

    # Inner concave valley at pts[1]
    p_c = tuple((a + b) / 2 for a, b in zip(pts[1], pts[0]))
    p_d = tuple((a + b) / 2 for a, b in zip(pts[1], pts[2]))
    proc.run("fillet")
    proc.click_object(star.id, at=p_c)
    proc.click_object(star.id, at=p_d)

    curves = _curves(scene)
    assert len(curves) == 1
    assert g.is_closed_curve(curves[0].shape)
    assert len(g.edges_of(curves[0].shape)) == 12


def test_fillet_rounds_corner_of_an_open_polyline(env):
    scene, _sel, _hist, _ctx, proc = env
    poly = scene.add(g.make_polyline([
        (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (20.0, 10.0, 0.0),
    ]), name="ZigZag")

    proc.run("fillet")
    proc.provide_text("2")
    proc.click_object(poly.id, at=(8.0, 0.0, 0.0))
    proc.click_object(poly.id, at=(10.0, 2.0, 0.0))

    curves = _curves(scene)
    assert len(curves) == 1
    assert not g.is_closed_curve(curves[0].shape)
    assert len(g.edges_of(curves[0].shape)) == 4
    assert g.curve_length(curves[0].shape) == pytest.approx(
        30.0 - 4.0 + math.pi, rel=1e-3)


def test_fillet_with_trim_no_adds_standalone_arc_to_rectangle(env):
    scene, _sel, _hist, _ctx, proc = env
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)),
                     name="Rect")
    proc.run("fillet")
    proc.provide_text("2")
    proc.provide_text("t")
    proc.click_object(rect.id, at=(8.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(10.0, 2.0, 0.0))

    curves = _curves(scene)
    assert len(curves) == 2
    assert len(g.edges_of(scene.get(rect.id).shape)) == 4
    arc = next(o for o in curves if o.id != rect.id)
    assert g.curve_length(arc.shape) == pytest.approx(math.pi, rel=1e-3)


def test_same_segment_clicked_twice_still_refuses(env):
    scene, _sel, _hist, ctx, proc = env
    said = []
    ctx.add_echo_listener(said.append)
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)))
    line = scene.add(g.make_line((0.0, 20.0, 0.0), (10.0, 20.0, 0.0)))

    # Same side of rectangle clicked twice
    proc.run("fillet")
    proc.provide_text("2")
    proc.click_object(rect.id, at=(3.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(7.0, 0.0, 0.0))
    assert any("cannot be filleted with itself" in m for m in said)
    assert len(g.edges_of(scene.get(rect.id).shape)) == 4

    # Single-segment line clicked twice
    said.clear()
    proc.run("fillet")
    proc.click_object(line.id, at=(2.0, 20.0, 0.0))
    proc.click_object(line.id, at=(8.0, 20.0, 0.0))
    assert any("cannot be filleted with itself" in m for m in said)


def test_non_adjacent_rectangle_sides_refuse(env):
    scene, _sel, _hist, ctx, proc = env
    said = []
    ctx.add_echo_listener(said.append)
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)))

    # Bottom and top sides (opposite)
    proc.run("fillet")
    proc.provide_text("2")
    proc.click_object(rect.id, at=(5.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(5.0, 10.0, 0.0))
    assert any("do not meet at a corner" in m for m in said)
    assert len(g.edges_of(scene.get(rect.id).shape)) == 4


def test_radius_zero_on_existing_polyline_corner_leaves_it_unchanged(env):
    scene, _sel, _hist, ctx, proc = env
    said = []
    ctx.add_echo_listener(said.append)
    rect = scene.add(g.make_rectangle((0.0, 0.0, 0.0), (10.0, 10.0, 0.0)))

    proc.run("fillet")
    proc.click_object(rect.id, at=(8.0, 0.0, 0.0))
    proc.click_object(rect.id, at=(10.0, 2.0, 0.0))
    assert any("already sharp" in m for m in said)
    assert len(g.edges_of(scene.get(rect.id).shape)) == 4
