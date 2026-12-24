"""Surface display controls, reached from the viewport they belong to.

Isocurves were drawn in every display mode, including rendered, with no
way to switch them off: `rendered` only swapped the fill colour. On a
surveyed model that is a wire cage over everything. The controls are the
View card's, at the foot of Properties (see
test_a_pane_s_settings_sit_at_the_foot_of_properties), and the isocurves
command's; the window the pane menu used to open went with the card.

Two levels, as in Rhino. Each mode has a sensible default, and rendered's
is isocurves off, because a render is not a wireframe. On top of that sits
a per-viewport override for when the default is not what you want, and it
sticks until you clear it rather than resetting under you on a mode change.
"""

import inspect

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QDockWidget

from serpentine3d.app import MainWindow
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager


def _viewport(scene=None):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from serpentine3d.ui.viewport import Viewport
    scene = scene or Scene()
    return Viewport(scene, SelectionManager(scene))


@pytest.fixture
def vp(_qapp):
    return _viewport()


@pytest.fixture
def win(_qapp):
    w = MainWindow()
    yield w
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# -- what each mode asks for by itself --

def test_a_shaded_view_shows_isocurves(vp):
    vp.set_display_mode("shaded")
    assert vp.shows_isocurves()


def test_a_rendered_view_does_not(vp):
    """The complaint in the issue, in one line."""
    vp.set_display_mode("rendered")
    assert not vp.shows_isocurves()


def test_every_mode_shows_edges_by_default(vp):
    for mode in vp.DISPLAY_MODES:
        vp.set_display_mode(mode)
        assert vp.shows_edges(), f"{mode} lost its edges"


# -- and the override on top --

def test_isocurves_can_be_forced_on_in_a_rendered_view(vp):
    vp.set_display_mode("rendered")
    vp.set_isocurves(True)
    assert vp.shows_isocurves()


def test_isocurves_can_be_forced_off_in_a_shaded_view(vp):
    vp.set_display_mode("shaded")
    vp.set_isocurves(False)
    assert not vp.shows_isocurves()


def test_edges_can_be_turned_off(vp):
    vp.set_edges(False)
    assert not vp.shows_edges()


def test_clearing_the_override_hands_the_mode_back(vp):
    vp.set_display_mode("rendered")
    vp.set_isocurves(True)
    vp.set_isocurves(None)
    assert not vp.shows_isocurves()


def test_an_override_survives_a_mode_change(vp):
    """Asking for no isocurves is a preference, not a per-mode accident.
    Rebuilding it from the mode would switch them back on behind you."""
    vp.set_display_mode("shaded")
    vp.set_isocurves(False)
    vp.set_display_mode("wireframe")
    assert not vp.shows_isocurves()


def test_each_pane_answers_for_itself(win):
    """Four panes, four display modes already. The toggle is the same kind
    of per-pane thing and must not leak across."""
    a, b = win.viewport, win.aux_viewports[0]
    a.set_isocurves(False)
    assert not a.shows_isocurves()
    assert b.shows_isocurves()


# -- the drawing, which cannot be run here: it is GL --

def test_the_draw_loop_asks_before_drawing_isocurves():
    from serpentine3d.ui.viewport import Viewport

    src = inspect.getsource(Viewport._draw_objects_with_clips)
    assert "shows_isocurves(" in src
    assert "shows_edges(" in src


# -- no dock of its own --

def test_display_does_not_take_space_from_properties_and_layers(win):
    docks = win.findChildren(QDockWidget)
    assert not any(dock.windowTitle() == "Display"
                   and win.dockWidgetArea(dock) != Qt.DockWidgetArea.NoDockWidgetArea
                   for dock in docks), "Display still occupies a permanent dock"
    for title, panel in (("Properties", win.properties),
                         ("Layers", win.layers_panel)):
        dock = next(dock for dock in docks if dock.windowTitle() == title)
        # Layers shares its dock with Sheets, a page each of a stack (#38)
        assert dock.isAncestorOf(panel)
        assert win.dockWidgetArea(dock) == Qt.DockWidgetArea.RightDockWidgetArea
    assert win.centralWidget() is win.viewport_area
    assert len(win.aux_viewports) == 3


# -- and from the command line, because everything else is --
#
# Driven through the processor, which is where the macro form
# ("osnap mid toggle") is implemented. MainWindow._on_submit truncates
# what's typed to its first token, so at the GUI prompt `isocurves off`
# runs `isocurves` and asks. That is older than this command.

def test_the_command_turns_isocurves_off(win):
    win._set_active_viewport(win.viewport)
    win.processor.run("isocurves off")
    assert not win.viewport.shows_isocurves()


def test_the_command_turns_them_back_on(win):
    win._set_active_viewport(win.viewport)
    win.processor.run("isocurves off")
    win.processor.run("isocurves on")
    assert win.viewport.shows_isocurves()


def test_the_command_can_toggle(win):
    """Bare `isocurves` asks, the way every other option prompt does, and
    Toggle is what it offers when you would rather not think about it."""
    win._set_active_viewport(win.viewport)
    was = win.viewport.shows_isocurves()
    win.processor.run("isocurves toggle")
    assert win.viewport.shows_isocurves() is not was
