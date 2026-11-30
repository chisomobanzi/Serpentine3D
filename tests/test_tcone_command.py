"""Tests for make_cone edge cases, the tcone command, and Cone/TCone icons."""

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


def _run_tcone(inputs, cplane=None):
    import serpentine3d.commands  # noqa: F401
    scene = Scene()
    vp = _Pane(cplane) if cplane is not None else None
    ctx = CommandContext(scene, SelectionManager(scene), History(scene), viewport=vp)
    proc = CommandProcessor(ctx)
    proc.run("tcone")
    for inp in inputs:
        proc.provide_text(inp)
    return scene


def _bbox_span(obj):
    lo, hi = g.bbox(obj.shape)
    return tuple(hi[i] - lo[i] for i in range(3))


def _frustum_volume(r1: float, r2: float, h: float) -> float:
    return math.pi * h * (r1 * r1 + r1 * r2 + r2 * r2) / 3.0


def test_make_cone_frustum_volume():
    shape = g.make_cone((0, 0, 0), 10.0, 5.0, 20.0)
    assert g.volume(shape) == pytest.approx(_frustum_volume(10.0, 5.0, 20.0), rel=1e-4)


def test_make_cone_equal_radii_falls_back_to_cylinder():
    shape = g.make_cone((0, 0, 0), 10.0, 10.0, 20.0)
    assert g.volume(shape) == pytest.approx(math.pi * 100.0 * 20.0, rel=1e-4)


@pytest.mark.parametrize("r1,r2,h", [
    (-1.0, 5.0, 10.0),
    (5.0, -1.0, 10.0),
    (0.0, 0.0, 10.0),
    (10.0, 5.0, 0.0),
])
def test_make_cone_rejects_degenerate_inputs(r1, r2, h):
    with pytest.raises(g.GeometryError):
        g.make_cone((0, 0, 0), r1, r2, h)


def test_tcone_basic_frustum():
    scene = _run_tcone(["0,0,0", "10", "20", "5"])
    assert len(scene.all()) == 1
    obj = scene.all()[0]
    assert g.volume(obj.shape) == pytest.approx(_frustum_volume(10.0, 5.0, 20.0), rel=1e-3)
    assert _bbox_span(obj) == pytest.approx((20.0, 20.0, 20.0), abs=1e-3)


def test_tcone_diameter_toggle_for_base_and_top():
    scene = _run_tcone(["0,0,0", "Diameter", "20", "20", "Diameter", "10"])
    assert len(scene.all()) == 1
    obj = scene.all()[0]
    assert g.volume(obj.shape) == pytest.approx(_frustum_volume(10.0, 5.0, 20.0), rel=1e-3)


def test_tcone_equal_radii_produces_cylinder():
    scene = _run_tcone(["0,0,0", "10", "20", "10"])
    assert len(scene.all()) == 1
    assert g.volume(scene.all()[0].shape) == pytest.approx(math.pi * 100.0 * 20.0, rel=1e-3)


def test_tcone_zero_top_radius_produces_pointed_cone():
    scene = _run_tcone(["0,0,0", "10", "20", "0"])
    assert len(scene.all()) == 1
    assert g.volume(scene.all()[0].shape) == pytest.approx(_frustum_volume(10.0, 0.0, 20.0), rel=1e-3)


def test_tcone_negative_height_builds_downward():
    scene = _run_tcone(["0,0,0", "10", "-15", "5"])
    assert len(scene.all()) == 1
    obj = scene.all()[0]
    lo, hi = g.bbox(obj.shape)
    assert lo[2] == pytest.approx(-15.0, abs=1e-3)
    assert hi[2] == pytest.approx(0.0, abs=1e-3)
    assert g.volume(obj.shape) == pytest.approx(_frustum_volume(10.0, 5.0, 15.0), rel=1e-3)


def test_tcone_on_right_cplane_extrudes_along_x():
    scene = _run_tcone(["0,0,0", "10", "20", "5"], cplane=PRESETS["right"]())
    assert len(scene.all()) == 1
    lo, hi = g.bbox(scene.all()[0].shape)
    assert lo[0] == pytest.approx(0.0, abs=1e-3)
    assert hi[0] == pytest.approx(20.0, abs=1e-3)
    assert _bbox_span(scene.all()[0]) == pytest.approx((20.0, 20.0, 20.0), abs=1e-3)


def test_cone_and_tcone_have_icons(_qapp):
    from serpentine3d.ui.icons import command_icon

    for name in ("cone", "tcone"):
        icon = command_icon(name)
        assert icon is not None and not icon.isNull(), f"missing icon for {name}"


def test_cone_and_tcone_in_toolbar_groups():
    import inspect
    from serpentine3d.app import MainWindow

    src = inspect.getsource(MainWindow._build_toolbar)
    assert '("Cone", "cone")' in src
    assert '("TCone", "tcone")' in src
