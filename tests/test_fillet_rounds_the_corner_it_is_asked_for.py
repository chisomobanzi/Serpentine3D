"""Fillet rounds the corner the clicks were near, and leaves no scrap.

Two curves can meet at both their ends: a half circle closed by its
diameter, as one curve or as two. The fillet used to round whichever end
it came to first, which was as often the far one, and then cut the
curves back from the wrong side, so the shape came out open and torn
while the command said it had filleted it.

A radius as long as a side uses that side up. The fillet used to leave
a piece of it behind as long as the rounding error, a zero-length edge
in the middle of the curve.
"""

import math

import numpy as np
import pytest

from serpentine3d.core import geometry as g
from serpentine3d.core import occ
from serpentine3d.core.tolerance import tol

HALF_CIRCLE = 20.0 + 10.0 * math.pi      # its diameter and its arc, r=10


def _curves(scene):
    return [o for o in scene.all() if o.kind == "curve"]


def _half_circle_pieces():
    return (g.make_line((-10, 0, 0), (10, 0, 0)),
            g.make_arc_3pt((10, 0, 0), (0, 10, 0), (-10, 0, 0)))


def _ends(shape):
    """Where the curve's pieces meet, rounded to a micron."""
    return {tuple(np.round(q, 6) + 0.0) for e in g.edges_of(shape)
            for q in g.curve_endpoints(e)}


def _fillet(proc, first, a, second, b, radius):
    proc.run("fillet")
    proc.provide_text(str(radius))
    proc.click_object(first.id, at=a)
    proc.click_object(second.id, at=b)


def _inside_the_half_circle(shape):
    """Nothing of the curve strays below its diameter, as a round made
    from outside the corner does."""
    return all(p[1] > -1e-6 for p in g.sample_curve(shape, 400))


@pytest.mark.parametrize("side", [1, -1], ids=["right", "left"])
def test_a_half_circle_is_rounded_at_the_corner_clicked(env, side):
    scene, *_, proc = env
    d = scene.add(g.join_curves(list(_half_circle_pieces())))
    _fillet(proc, d, (8 * side, 0, 0), d, (9.8 * side, 2, 0), 1)

    [c] = _curves(scene)
    assert g.is_closed_curve(c.shape)
    assert len(g.edges_of(c.shape)) == 3
    assert (10.0 * side, 0.0, 0.0) not in _ends(c.shape)   # rounded
    assert _inside_the_half_circle(c.shape)
    assert (-10.0 * side, 0.0, 0.0) in _ends(c.shape)   # still sharp
    assert g.curve_length(c.shape) < HALF_CIRCLE


def test_a_half_circle_of_two_curves_is_rounded_at_the_corner_clicked(env):
    scene, *_, proc = env
    line, arc = (scene.add(p) for p in _half_circle_pieces())
    _fillet(proc, line, (8, 0, 0), arc, (9.8, 2, 0), 1)

    [c] = _curves(scene)
    assert g.is_closed_curve(c.shape)
    assert len(g.edges_of(c.shape)) == 3
    assert (10.0, 0.0, 0.0) not in _ends(c.shape)          # rounded
    assert _inside_the_half_circle(c.shape)
    assert (-10.0, 0.0, 0.0) in _ends(c.shape)          # still sharp


class _RefusingAtTheLimit:
    """The kernel's fillet as Windows' and macOS's builds of it answer: a
    radius exactly as long as a side is refused, where Linux's rounds the
    corner and stops a hair short of the side's end."""

    real = occ.ChFi2d_FilletAPI
    limit = 4.0

    def __init__(self, *args):
        self._api = self.real(*args)

    def Perform(self, radius):
        return radius < self.limit - 1e-12 and self._api.Perform(radius)

    def __getattr__(self, name):
        return getattr(self._api, name)


@pytest.fixture(params=["kernel as built here", "kernel refusing the limit"])
def kernel(request, monkeypatch):
    if request.param == "kernel refusing the limit":
        monkeypatch.setattr(occ, "ChFi2d_FilletAPI", _RefusingAtTheLimit)


# lengths to the modelling tolerance: at the limit the kernel's arc is a
# hair smaller than asked for, and is drawn on to the side's end
def test_a_radius_as_long_as_a_side_uses_it_up(env, kernel):
    scene, *_, proc = env
    rect = scene.add(g.make_rectangle((0, 0, 0), (10, 4, 0)))
    _fillet(proc, rect, (8, 0, 0), rect, (10, 2, 0), 4)

    [c] = _curves(scene)
    lengths = sorted(g.curve_length(e) for e in g.edges_of(c.shape))
    assert lengths == pytest.approx([4.0, 6.0, 2 * math.pi, 10.0], abs=tol())
    assert g.is_closed_curve(c.shape)


def test_a_line_used_up_by_the_radius_leaves_only_the_arc_on_the_other(
        env, kernel):
    scene, *_, proc = env
    bottom = scene.add(g.make_line((0, 0, 0), (10, 0, 0)))
    right = scene.add(g.make_line((10, 0, 0), (10, 4, 0)))
    _fillet(proc, bottom, (8, 0, 0), right, (10, 2, 0), 4)

    [c] = _curves(scene)
    lengths = sorted(g.curve_length(e) for e in g.edges_of(c.shape))
    assert lengths == pytest.approx([6.0, 2 * math.pi], abs=tol())
