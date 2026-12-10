"""A driver without depth clamp still draws (#224).

On a Helio G99 phone in Tiny Computer, Serpentine3D only opened with
MESA_GL_VERSION_OVERRIDE=4.3COMPAT, which makes the driver claim an OpenGL
it does not wholly have. Depth clamp is part of 3.2 and that driver refuses
it: every frame began by turning it off, the call failed, and each viewport
stopped drawing and stayed black.

Depth clamp only keeps the grid and ghosts in a parallel view from being cut
off at the ends of its slab, so a driver without it now draws without it.
These tests stand in for that driver on a real GL surface: the calls that
touch depth clamp fail as the phone's did. They skip without GL 3.3 (CI runs
offscreen); run them with QT_QPA_PLATFORM=xcb on a display, or offscreen on
Mesa.
"""

from __future__ import annotations

import pytest
from OpenGL import GL
from OpenGL.error import GLError


def _refusing(real):
    def call(cap):
        if cap == GL.GL_DEPTH_CLAMP:
            raise GLError(err=GL.GL_INVALID_ENUM, result=None,
                          cArguments=(cap,), baseOperation=real,
                          description=b"invalid enumerant")
        return real(cap)
    return call


def _recording(real, seen):
    def call(cap):
        seen.append(cap)
        return real(cap)
    return call


def _box_window():
    """A box in a single pane, its context made on the first grab."""
    from serpentine3d.app import MainWindow
    from serpentine3d.core import geometry as g
    w = MainWindow()
    w.set_view_layout("single")
    w.resize(900, 700)
    w.show()
    w.scene.add(g.make_box((-20, -20, -20), 40, 40, 40))
    w.scene.notify()
    return w


def _drawn(w, view):
    """Whether the pane draws the box: the middle of the view, where the
    box is, set apart from a corner, where only the background is."""
    vp = w.viewport
    vp.grabFramebuffer()            # makes the context, where there is one
    if not (vp.isValid() and getattr(vp, "_mesh_prog", 0)):
        w.mark_saved()
        w.close()
        pytest.skip("no GL 3.3 to draw with here (CI runs offscreen)")
    vp.set_view(view)
    vp.zoom_extents()
    image = vp.grabFramebuffer()
    middle = image.pixelColor(image.width() // 2, image.height() // 2)
    corner = image.pixelColor(4, 4)
    return not vp._paint_failed and middle != corner


@pytest.mark.parametrize("view", ["top", "perspective"])
def test_a_driver_that_refuses_depth_clamp_still_draws(_qapp, monkeypatch,
                                                       view):
    monkeypatch.setattr(GL, "glEnable", _refusing(GL.glEnable))
    monkeypatch.setattr(GL, "glDisable", _refusing(GL.glDisable))
    w = _box_window()
    try:
        assert _drawn(w, view), "the pane stopped drawing"
    finally:
        w.mark_saved()
        w.close()


def test_a_driver_with_depth_clamp_still_clamps_a_parallel_view(
        _qapp, monkeypatch):
    seen: list = []
    monkeypatch.setattr(GL, "glEnable", _recording(GL.glEnable, seen))
    w = _box_window()
    try:
        assert _drawn(w, "top")
        assert GL.GL_DEPTH_CLAMP in seen, "a top view no longer clamps"
    finally:
        w.mark_saved()
        w.close()
