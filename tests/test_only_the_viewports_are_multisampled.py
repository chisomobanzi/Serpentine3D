"""Antialiasing belongs to the 3D views, not to every window.

Reported from Tiny Computer, Debian 13 in proot on Android (#224): the
app died with a segmentation fault as the welcome screen came up. With
Turnip + Zink acceleration, Mesa's Zink crashes in its swap
(zink_kopper_acquire_submit) the first time it puts a multisampled
window on screen. We made every window multisampled by putting 4x on the
default format, which each window takes. A plain QOpenGLWidget in a
window with 4x on the default format crashes the same way; with 4x on
the widget alone it does not, and its framebuffer still has 4 samples.

So the default format asks for no samples, and each viewport asks for
its own.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QSurfaceFormat  # noqa: E402

from serpentine3d.core.scene import Scene  # noqa: E402
from serpentine3d.core.selection import SelectionManager  # noqa: E402
from serpentine3d.ui.viewport import Viewport  # noqa: E402
from serpentine3d.utils import glsetup  # noqa: E402
from serpentine3d.utils.glsetup import set_default_gl_format  # noqa: E402


@pytest.fixture
def app_formats(monkeypatch):
    """The formats as the app sets them, put back afterwards: the default
    format is process-wide, and so is what the viewports were told."""
    before = QSurfaceFormat.defaultFormat()
    monkeypatch.setattr(glsetup, "_viewport_samples",
                        getattr(glsetup, "_viewport_samples", 0),
                        raising=False)
    set_default_gl_format()
    yield
    QSurfaceFormat.setDefaultFormat(before)


def test_windows_are_not_multisampled(app_formats):
    assert QSurfaceFormat.defaultFormat().samples() <= 0


def test_a_viewport_still_antialiases(app_formats):
    scene = Scene()
    vp = Viewport(scene, SelectionManager(scene))
    try:
        assert vp.format().samples() == 4
    finally:
        vp.deleteLater()


def test_a_viewport_keeps_the_rest_of_the_format(app_formats):
    scene = Scene()
    vp = Viewport(scene, SelectionManager(scene))
    try:
        got = vp.format()
        assert (got.majorVersion(), got.minorVersion()) == (3, 3)
        assert got.profile() == QSurfaceFormat.OpenGLContextProfile.CoreProfile
        assert got.renderableType() == QSurfaceFormat.RenderableType.OpenGL
        assert got.depthBufferSize() >= 24
        assert got.stencilBufferSize() >= 8
    finally:
        vp.deleteLater()
