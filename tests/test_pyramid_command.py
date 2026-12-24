"""Tests for make_pyramid, the pyramid command, and the Pyramid toolbar icon."""

from __future__ import annotations

import math
import pytest

from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core import geometry as g
from serpentine3d.core.cplane import PRESETS
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager


class _Pane:
    """Minimal viewport stub providing an active construction plane."""

    def __init__(self, cplane):
        self._cplane = cplane

    def active_cplane(self):
        return self._cplane


def _run_pyramid(inputs, cplane=None):
    import serpentine3d.commands  # noqa: F401
    scene = Scene()
    vp = _Pane(cplane) if cplane is not None else None
    ctx = CommandContext(scene, SelectionManager(scene), History(scene), viewport=vp)
    proc = CommandProcessor(ctx)
    proc.run("pyramid")
    for inp in inputs:
        proc.provide_text(inp)
    return scene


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


def test_pyramid_default_4_sided_inscribed():
    scene = _run_pyramid(["0,0,0", "10", "15"])
    assert len(scene.all()) == 1
    obj = scene.all()[0]
    assert g.shape_kind(obj.shape) == "solid"
    assert len(g.faces_of(obj.shape)) == 5
    assert g.volume(obj.shape) == pytest.approx(1000.0, rel=1e-3)


def test_pyramid_numsides_and_circumscribed():
    scene = _run_pyramid(["NumSides", "6", "m=Circumscribed", "0,0,0", "10", "12"])
    assert len(scene.all()) == 1
    obj = scene.all()[0]
    assert len(g.faces_of(obj.shape)) == 7
    expected = (6.0 * 10.0 * 10.0 * math.tan(math.pi / 6.0)) * 12.0 / 3.0
    assert g.volume(obj.shape) == pytest.approx(expected, rel=1e-3)


def test_pyramid_diameter_toggle():
    scene = _run_pyramid(["0,0,0", "Diameter", "20", "15"])
    assert len(scene.all()) == 1
    assert g.volume(scene.all()[0].shape) == pytest.approx(1000.0, rel=1e-3)


def test_pyramid_edge_mode():
    scene = _run_pyramid(["Edge", "0,0,0", "10,0,0", "12"])
    assert len(scene.all()) == 1
    obj = scene.all()[0]
    assert len(g.faces_of(obj.shape)) == 5
    assert g.volume(obj.shape) == pytest.approx(400.0, rel=1e-3)


def test_pyramid_negative_height():
    scene = _run_pyramid(["0,0,0", "10", "-15"])
    assert len(scene.all()) == 1
    obj = scene.all()[0]
    lo, hi = g.bbox(obj.shape)
    assert lo[2] == pytest.approx(-15.0, abs=1e-3)
    assert hi[2] == pytest.approx(0.0, abs=1e-3)
    assert g.volume(obj.shape) == pytest.approx(1000.0, rel=1e-3)


def test_pyramid_on_right_cplane():
    scene = _run_pyramid(["0,0,0", "10", "15"], cplane=PRESETS["right"]())
    assert len(scene.all()) == 1
    lo, hi = g.bbox(scene.all()[0].shape)
    assert lo[0] == pytest.approx(0.0, abs=1e-3)
    assert hi[0] == pytest.approx(15.0, abs=1e-3)
    assert g.volume(scene.all()[0].shape) == pytest.approx(1000.0, rel=1e-3)


def test_pyramid_has_icon(_qapp):
    from serpentine3d.ui.icons import command_icon

    icon = command_icon("pyramid")
    assert icon is not None and not icon.isNull()


@pytest.mark.parametrize("mode,word", [("Inscribed", "Corner"),
                                       ("Circumscribed", "midpoint")])
def test_the_base_prompt_names_the_point_the_mode_takes(mode, word):
    # Circumscribed puts the midpoint of a side on the circle, not a corner.
    import serpentine3d.commands  # noqa: F401
    scene = Scene()
    proc = CommandProcessor(CommandContext(scene, SelectionManager(scene),
                                           History(scene)))
    proc.run("pyramid")
    proc.provide_text(f"Mode={mode}")
    proc.provide_text("0,0,0")
    assert word in proc.request.prompt
    proc.cancel()
