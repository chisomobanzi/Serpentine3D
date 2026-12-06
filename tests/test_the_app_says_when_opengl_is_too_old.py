"""An OpenGL too old for the viewport is named, not a wall of tracebacks.

Found with #224. Virgl in Tiny Computer (Debian in an Android container)
gives a valid context, but OpenGL 2.1. The viewport already stopped with a
message when a context had no shaders at all, Windows' GDI GL 1.1 say; this
one has them, so it went on to compile its first 3.3 shader, which failed
inside Qt's initializeGL call. The error then surfaced through every event
filter on the way out, and the app quit after hundreds of lines naming
anything but OpenGL. Now a shader the driver refuses stops the app with a
message, and the version, read first, says why when it explains it.

Only a refusal counts: a context that says 2.1 but compiles the shaders
(Mesa told to report 2.1, say) runs as before.
"""

from __future__ import annotations

import pytest
from OpenGL import GL
from PySide6.QtWidgets import QMessageBox

from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui import viewport as viewport_module
from serpentine3d.ui.viewport import Viewport, opengl_shortfall


def test_virgl_in_an_android_container_is_too_old():
    why = opengl_shortfall(b"2.1 Mesa 25.0.7-2+deb13u1", has_shaders=True)
    assert why is not None
    assert "3.3" in why
    assert "2.1 Mesa 25.0.7-2+deb13u1" in why, "what the system has, as it says it"
    assert "llvmpipe" in why, "no way forward offered"


@pytest.mark.parametrize("version", [
    b"3.3 (Core Profile) Mesa 25.0.7",
    b"4.6 (Core Profile) Mesa 26.2.0-devel (git-9452d1daec)",
    b"4.6.0 NVIDIA 580.95.05",
    b"4.6.0 - Build 31.0.101.5186",      # Intel on Windows
    b"4.1 Metal - 89.3",                 # macOS
    b"4.10",
])
def test_three_three_and_later_are_enough(version):
    assert opengl_shortfall(version, has_shaders=True) is None


def test_opengl_es_is_not_enough():
    """The shaders are desktop GLSL 3.30, which no ES context compiles."""
    why = opengl_shortfall(b"OpenGL ES 3.2 Mesa 25.0.7", has_shaders=True)
    assert why is not None
    assert "OpenGL ES 3.2" in why
    assert "OpenGL OpenGL" not in why


def test_no_shaders_is_still_named():
    why = opengl_shortfall(b"1.1.0", has_shaders=False)
    assert "only provides OpenGL 1.1.0" in why
    assert "no capable OpenGL driver" in opengl_shortfall(None, has_shaders=False)


@pytest.mark.parametrize("version", [None, b"", b"not a version"])
def test_a_version_it_cannot_read_is_left_to_the_shaders(version):
    """Refusing a driver that would have worked is worse than a traceback."""
    assert opengl_shortfall(version, has_shaders=True) is None


class _Exited(Exception):
    pass


def _pane(monkeypatch, version, compiles):
    """A pane on a context that says `version`, where the driver compiles
    shaders when `compiles` is true and otherwise refuses the first. The
    exit, the box and the compiler are stand-ins, so nothing reaches GL."""
    scene = Scene()
    pane = Viewport(scene, SelectionManager(scene))
    pane._reset_gl_state = lambda: None
    seen = {"boxes": [], "compiled": [], "exit": []}
    monkeypatch.setattr(GL, "glGetString", lambda name: version)
    # a context with shader entry points; with no context at all, as on
    # the Windows CI runner, PyOpenGL's is null
    monkeypatch.setattr(GL, "glCreateProgram", lambda: 1)
    monkeypatch.setattr(QMessageBox, "critical",
                        staticmethod(lambda *a: seen["boxes"].append(a)))

    def compile_(*sources):
        seen["compiled"].append(sources)
        if not compiles:
            raise viewport_module.ShaderError(
                "0:1(10): error: GLSL 3.30 is not supported. Supported "
                "versions are: 1.10, 1.20, and 1.00 ES")
        return len(seen["compiled"])

    monkeypatch.setattr(viewport_module, "_compile", compile_)

    def exit_(code):
        seen["exit"].append(code)
        raise _Exited

    monkeypatch.setattr(viewport_module.os, "_exit", exit_)
    return pane, seen


class _PastTheShaders(Exception):
    pass


def test_virgl_stops_at_the_first_shader_with_a_message(monkeypatch, capsys):
    pane, seen = _pane(monkeypatch, b"2.1 Mesa 25.0.7-2+deb13u1",
                       compiles=False)
    with pytest.raises(_Exited):
        pane.initializeGL()
    assert len(seen["compiled"]) == 1, "it went on after a refused shader"
    assert seen["exit"] == [1]
    assert len(seen["boxes"]) == 1
    _parent, title, text = seen["boxes"][0]
    assert "OpenGL" in title
    assert "needs OpenGL 3.3" in text and "2.1" in text
    assert "needs OpenGL 3.3" in capsys.readouterr().err, "nothing in the log"


def test_a_context_that_only_says_2_1_still_runs(monkeypatch):
    """Reaching what comes after the shaders is the proof it compiled
    them all and went on."""
    pane, seen = _pane(monkeypatch, b"2.1 Mesa 25.2.8", compiles=True)
    monkeypatch.setattr(GL, "glGenVertexArrays", lambda n: 1)

    def past(*a):
        raise _PastTheShaders

    monkeypatch.setattr(viewport_module, "_CapQuad", past)
    with pytest.raises(_PastTheShaders):
        pane.initializeGL()
    assert len(seen["compiled"]) > 1
    assert seen["boxes"] == [] and seen["exit"] == []


def test_a_refused_shader_on_a_new_enough_driver_quotes_the_driver(
        monkeypatch, capsys):
    """Not a version problem, so the message is the driver's own words,
    still in place of the tracebacks."""
    pane, seen = _pane(monkeypatch, b"4.6 (Core Profile) Mesa 26.2.0",
                       compiles=False)
    with pytest.raises(_Exited):
        pane.initializeGL()
    _parent, _title, text = seen["boxes"][0]
    assert "4.6 (Core Profile) Mesa 26.2.0" in text
    assert "GLSL 3.30 is not supported" in text
    assert "needs OpenGL 3.3" not in text
    assert "GLSL 3.30 is not supported" in capsys.readouterr().err


def test_no_shaders_still_stops_before_compiling(monkeypatch):
    pane, seen = _pane(monkeypatch, b"1.1.0", compiles=True)
    monkeypatch.setattr(GL, "glCreateProgram", None)
    with pytest.raises(_Exited):
        pane.initializeGL()
    assert seen["compiled"] == []
    assert "only provides OpenGL 1.1.0" in seen["boxes"][0][2]
