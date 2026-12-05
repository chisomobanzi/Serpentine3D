"""Tests for the Rounded option on the rectangle command."""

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


def _run_rect(inputs, cplane=None):
    import serpentine3d.commands  # noqa: F401
    scene = Scene()
    vp = _Pane(cplane) if cplane is not None else None
    ctx = CommandContext(scene, SelectionManager(scene), History(scene), viewport=vp)
    proc = CommandProcessor(ctx)
    proc.run("rectangle")
    for inp in inputs:
        proc.provide_text(inp)
    return scene


def _bbox_span(shape):
    lo, hi = g.bbox(shape)
    return tuple(hi[i] - lo[i] for i in range(3))


def test_rectangle_corner_to_corner_rounded():
    scene = _run_rect(["Rounded", "0,0,0", "20,10,0", "2"])
    assert len(scene.all()) == 1
    shape = scene.all()[0].shape
    assert g.is_closed_curve(shape)
    assert len(g.edges_of(shape)) == 8
    assert _bbox_span(shape) == pytest.approx((20.0, 10.0, 0.0), abs=1e-3)


def test_rectangle_center_rounded():
    scene = _run_rect(["Rounded", "Center", "0,0,0", "10,5,0", "2"])
    assert len(scene.all()) == 1
    shape = scene.all()[0].shape
    assert g.is_closed_curve(shape)
    assert len(g.edges_of(shape)) == 8
    assert _bbox_span(shape) == pytest.approx((20.0, 10.0, 0.0), abs=1e-3)


def test_rectangle_3point_rounded():
    scene = _run_rect(["Rounded", "3Point", "0,0,0", "20,0,0", "10", "2"])
    assert len(scene.all()) == 1
    shape = scene.all()[0].shape
    assert g.is_closed_curve(shape)
    assert len(g.edges_of(shape)) == 8
    assert _bbox_span(shape) == pytest.approx((20.0, 10.0, 0.0), abs=1e-3)


def test_rectangle_rounded_zero_radius_stays_sharp():
    scene = _run_rect(["Rounded", "0,0,0", "20,10,0", "0"])
    assert len(scene.all()) == 1
    shape = scene.all()[0].shape
    assert g.is_closed_curve(shape)
    assert len(g.edges_of(shape)) == 4


def test_rectangle_rounded_overlapping_radius_refused():
    scene = _run_rect(["Rounded", "0,0,0", "20,10,0", "6"])
    assert len(scene.all()) == 0


def test_rectangle_rounded_on_right_cplane():
    scene = _run_rect(["Rounded", "0,0,0", "0,20,10", "2"], cplane=PRESETS["right"]())
    assert len(scene.all()) == 1
    shape = scene.all()[0].shape
    assert g.is_closed_curve(shape)
    assert len(g.edges_of(shape)) == 8
    assert _bbox_span(shape) == pytest.approx((0.0, 20.0, 10.0), abs=1e-3)


def test_rectangle_rounded_abbreviated_turns_it_off_again():
    import serpentine3d.commands  # noqa: F401
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    proc = CommandProcessor(ctx)
    # Rounded stays on for the next rectangle, as in Rhino; "Rou" is
    # enough to turn it off again
    for inputs in (["Rounded", "0,0,0", "20,10,0", "2"],
                   ["Rou", "30,0,0", "50,10,0"]):
        proc.run("rectangle")
        for inp in inputs:
            proc.provide_text(inp)
    assert [len(g.edges_of(o.shape)) for o in scene.all()] == [8, 4]
