"""Tests for make_tube, the tube command, and the Tube toolbar icon."""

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


def _run_tube(inputs, cplane=None):
    import serpentine3d.commands  # noqa: F401
    scene = Scene()
    vp = _Pane(cplane) if cplane is not None else None
    ctx = CommandContext(scene, SelectionManager(scene), History(scene), viewport=vp)
    proc = CommandProcessor(ctx)
    proc.run("tube")
    for inp in inputs:
        proc.provide_text(inp)
    return scene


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


def test_tube_basic():
    scene = _run_tube(["0,0,0", "10", "6", "20"])
    assert len(scene.all()) == 1
    obj = scene.all()[0]
    assert g.volume(obj.shape) == pytest.approx(_tube_volume(10.0, 6.0, 20.0), rel=1e-3)
    lo, hi = g.bbox(obj.shape)
    assert (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) == pytest.approx(
        (20.0, 20.0, 20.0), abs=1e-3
    )


def test_tube_second_radius_larger_than_first():
    scene = _run_tube(["0,0,0", "6", "10", "20"])
    assert len(scene.all()) == 1
    assert g.volume(scene.all()[0].shape) == pytest.approx(
        _tube_volume(10.0, 6.0, 20.0), rel=1e-3
    )


def test_tube_diameter_toggle_for_both_radii():
    scene = _run_tube(["0,0,0", "Diameter", "20", "Diameter", "12", "20"])
    assert len(scene.all()) == 1
    assert g.volume(scene.all()[0].shape) == pytest.approx(
        _tube_volume(10.0, 6.0, 20.0), rel=1e-3
    )


def test_tube_negative_height_builds_downward():
    scene = _run_tube(["0,0,0", "10", "6", "-15"])
    assert len(scene.all()) == 1
    obj = scene.all()[0]
    lo, hi = g.bbox(obj.shape)
    assert lo[2] == pytest.approx(-15.0, abs=1e-3)
    assert hi[2] == pytest.approx(0.0, abs=1e-3)
    assert g.volume(obj.shape) == pytest.approx(_tube_volume(10.0, 6.0, 15.0), rel=1e-3)


def test_tube_on_right_cplane_extrudes_along_x():
    scene = _run_tube(["0,0,0", "10", "6", "20"], cplane=PRESETS["right"]())
    assert len(scene.all()) == 1
    lo, hi = g.bbox(scene.all()[0].shape)
    assert lo[0] == pytest.approx(0.0, abs=1e-3)
    assert hi[0] == pytest.approx(20.0, abs=1e-3)


def test_tube_equal_radii_creates_nothing():
    scene = _run_tube(["0,0,0", "10", "10", "20"])
    assert len(scene.all()) == 0


def test_tube_has_icon(_qapp):
    from serpentine3d.ui.icons import command_icon

    icon = command_icon("tube")
    assert icon is not None and not icon.isNull()


def test_tube_in_toolbar_groups():
    import inspect
    from serpentine3d.app import MainWindow

    src = inspect.getsource(MainWindow._build_toolbar)
    assert '("Tube", "tube")' in src
