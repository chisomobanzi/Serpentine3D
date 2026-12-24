"""Raytraced display: the pane shows what a live renderer last finished.

The renderer (Cycles) is a separate download, so these tests stand a fake in
for it: one that writes down what the viewport tells it and hands back a
solid orange frame. What they hold the viewport to is its side of the
contract in `serpentine3d.raytrace`: open a source on the way in and close it
on the way out, send the camera and the model only when they moved, ask for
a paint only when there is a new frame, and paint that frame over the whole
pane.
"""
from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QWidget

from serpentine3d import raytrace
from serpentine3d.core import geometry as g
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.ui import layout_view
from serpentine3d.ui import viewport as vp_mod
from serpentine3d.ui.view_card import MODE_TILES
from serpentine3d.utils.config import Config

ORANGE = (255, 128, 0)
BLUE = (0, 0, 255)


class FakeSource:
    """A FrameSource that renders nothing but a flat colour, smaller than
    the pane (as Cycles may), and keeps a log of what it was told."""

    def __init__(self, scene, width, height):
        self.opened_at = (width, height)
        self.cameras: list = []
        self.scenes: list = []
        self.sizes: list = []
        self.closed = 0
        self.frame_id = 1
        self.blank = False          # True: nothing rendered yet
        self.color = ORANGE
        self.bottom = None          # a colour for the lower half, if any
        self.alpha = 255            # straight, as Cycles hands it back
        self.bottom_alpha = None    # the lower half's, if not the same
        self.size = (64, 48)        # Cycles starts small and grows
        self._frame = None

    def set_camera(self, eye, target, up, fov_deg):
        self.cameras.append((eye, target, up, fov_deg))

    def scene_changed(self, scene):
        self.scenes.append(scene.revision)

    def resize(self, width, height):
        self.sizes.append((width, height))

    def frame(self):
        if self.blank:
            return None
        key = (self.frame_id, self.color, self.bottom, self.size,
               self.alpha, self.bottom_alpha)
        if self._frame is None or self._frame[0] != key:
            w, h = self.size
            rgba = np.empty((h, w, 4), np.uint8)
            rgba[..., :3] = self.color
            rgba[..., 3] = self.alpha
            if self.bottom is not None:
                rgba[h // 2:, :, :3] = self.bottom     # top row first
            if self.bottom_alpha is not None:
                rgba[h // 2:, :, 3] = self.bottom_alpha
            self._frame = (key, rgba)
        return self.frame_id, 16, self._frame[1]

    def close(self):
        self.closed += 1


def _fake_opener(vp, made):
    def opener():
        src = FakeSource(vp.scene, vp.width(), vp.height())
        made.append(src)
        return src
    return opener


@pytest.fixture
def pane(_qapp, monkeypatch):
    """A bare viewport whose renderer is the fake; `pane.made` lists every
    source it opened."""
    scene = Scene()
    vp = vp_mod.Viewport(scene, SelectionManager(scene))
    vp.resize(640, 480)
    made: list = []
    monkeypatch.setattr(vp, "_open_live_source", _fake_opener(vp, made))
    yield vp, made
    vp.set_display_mode("shaded")
    vp.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# -- where the mode is offered -----------------------------------------------

def test_raytraced_is_a_display_mode_and_the_view_card_offers_it():
    assert "raytraced" in vp_mod.Viewport.DISPLAY_MODES
    assert ("raytraced", "Raytraced") in MODE_TILES


def test_sheets_and_section_caps_do_not_get_it_yet():
    assert "raytraced" not in vp_mod.CAP_MODES
    assert "raytraced" not in layout_view.MODES_3D


def test_new_panes_cannot_be_set_to_open_raytraced(_qapp, tmp_path):
    """A pane opening in it would start a render nobody asked for, before
    it has a size; settings do not offer it, and a hand-edited one opens
    shaded."""
    from serpentine3d.ui.settings_dialog import SettingsDialog

    cfg = Config(path=str(tmp_path / "settings.json"))
    cfg.set("display", "default_mode", "raytraced")
    scene = Scene()
    vp = vp_mod.Viewport(scene, SelectionManager(scene), config=cfg)
    assert vp.display_mode == "shaded"
    assert vp._live_source is None

    class _Window(QWidget):
        """Just enough window for the dialog to build its pages against."""

        def __init__(self):
            super().__init__()
            self.cfg = cfg
            self.viewport = vp
            self.osnap_bar = type("_Bar", (), {"refresh": lambda s: None})()

        def apply_user_shortcuts(self):
            pass

        def apply_user_aliases(self):
            pass

    parent = _Window()
    d = SettingsDialog(parent)
    offered = [d.cb_mode.itemData(i) for i in range(d.cb_mode.count())]
    assert "rendered" in offered and "raytraced" not in offered
    d.deleteLater()
    parent.deleteLater()
    vp.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# -- in and out ----------------------------------------------------------------

def test_switching_in_opens_a_source_and_out_closes_it(pane):
    vp, made = pane
    vp.set_display_mode("raytraced")
    assert vp.display_mode == "raytraced"
    assert len(made) == 1 and vp._live_source is made[0]
    assert made[0].opened_at == (640, 480)
    assert vp._live_timer.isActive()

    vp.set_display_mode("raytraced")            # again: the same render
    assert len(made) == 1 and made[0].closed == 0

    vp.set_display_mode("shaded")
    assert made[0].closed == 1
    assert vp._live_source is None
    assert not vp._live_timer.isActive()


def test_a_destroyed_pane_closes_its_source(_qapp, monkeypatch):
    scene = Scene()
    vp = vp_mod.Viewport(scene, SelectionManager(scene))
    made: list = []
    monkeypatch.setattr(vp, "_open_live_source", _fake_opener(vp, made))
    vp.set_display_mode("raytraced")
    vp.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert made[0].closed == 1


def test_no_renderer_keeps_the_mode_and_says_why(_qapp, monkeypatch):
    from serpentine3d.app import MainWindow
    w = MainWindow()
    try:
        vp = w.viewport
        vp.set_display_mode("ghosted")
        monkeypatch.setattr(vp, "_open_live_source", lambda: None)
        monkeypatch.setattr(raytrace, "why_unavailable",
                            lambda: "No Cycles build here.")
        vp.set_display_mode("raytraced")
        assert vp.display_mode == "ghosted"
        assert vp._live_source is None
        assert not vp._live_timer.isActive()
        assert w.statusBar().currentMessage() == "No Cycles build here."
    finally:
        w.mark_saved()
        w.close()


def test_a_renderer_that_fails_to_start_is_reported_too(pane, monkeypatch):
    vp, _ = pane

    def broken():
        raise RuntimeError("no GPU device")
    monkeypatch.setattr(vp, "_open_live_source", broken)
    vp.set_display_mode("raytraced")
    assert vp.display_mode == "shaded"
    assert "no GPU device" in vp.live_refusal


def test_the_command_switches_or_says_why_not(_qapp, monkeypatch):
    from serpentine3d.app import MainWindow
    w = MainWindow()
    said: list = []
    w.ctx.add_echo_listener(said.append)
    try:
        vp = w.viewport
        monkeypatch.setattr(vp, "_open_live_source", lambda: None)
        monkeypatch.setattr(raytrace, "why_unavailable",
                            lambda: "No Cycles build here.")
        w.run_command("raytraced")
        assert vp.display_mode == "shaded"
        assert "No Cycles build here." in said

        made: list = []
        monkeypatch.setattr(vp, "_open_live_source", _fake_opener(vp, made))
        w.run_command("raytraced")
        assert vp.display_mode == "raytraced"
        assert any(s.startswith("Raytraced display") for s in said)
    finally:
        w.viewport.set_display_mode("shaded")
        w.mark_saved()
        w.close()


def test_stereo_says_a_raytraced_pane_stays_flat(_qapp, monkeypatch,
                                                 tmp_path):
    # Cycles renders one camera, so once its frame lands the pane shows that
    # rather than two eyes; the command says so rather than seem to fail.
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "s.json"))
    from serpentine3d.app import MainWindow
    w = MainWindow()
    said: list = []
    try:
        vp = w.viewport
        monkeypatch.setattr(vp, "_open_live_source", _fake_opener(vp, []))
        vp.set_display_mode("raytraced")
        w.ctx.add_echo_listener(said.append)
        w.processor.run("stereo toggle")
        assert vp.stereo
        assert any("raytraced" in s.lower() and "flat" in s for s in said)
    finally:
        w.viewport.set_display_mode("shaded")
        w.mark_saved()
        w.close()


# -- what the source is told ----------------------------------------------------

def test_the_camera_goes_on_entry_and_again_only_when_it_moves(pane):
    vp, made = pane
    vp.set_display_mode("raytraced")
    src = made[0]
    assert len(src.cameras) == 1
    eye, target, up, fov = src.cameras[0]
    assert np.allclose(eye, vp.camera.position)
    assert np.allclose(target, vp.camera.target)
    assert np.allclose(up, vp.camera.right_up()[1])
    assert fov == pytest.approx(vp.camera.fov)

    vp._sync_live_source()                      # what each paint does
    assert len(src.cameras) == 1, "the same view was sent twice"

    vp.camera.orbit(40, 15)
    vp._sync_live_source()
    assert len(src.cameras) == 2
    assert np.allclose(src.cameras[1][0], vp.camera.position)
    vp._sync_live_source()
    assert len(src.cameras) == 2


def test_the_model_goes_when_its_revision_moves(pane):
    vp, made = pane
    vp.set_display_mode("raytraced")
    src = made[0]
    vp._sync_live_source()
    assert src.scenes == [], "the source opened on this very model"

    vp.scene.add(g.make_box((0, 0, 0), 1, 1, 1), name="box")
    vp._sync_live_source()
    assert src.scenes == [vp.scene.revision]
    vp._sync_live_source()
    assert len(src.scenes) == 1


def test_a_resize_reaches_the_source(pane):
    vp, made = pane
    vp.resizeGL(800, 600)                       # before: nobody to tell
    vp.set_display_mode("raytraced")
    vp.resizeGL(1024, 512)
    assert made[0].sizes == [(1024, 512)]


def test_the_poll_asks_for_a_paint_only_for_a_new_frame(pane, monkeypatch):
    vp, made = pane
    vp.set_display_mode("raytraced")
    asked: list = []
    monkeypatch.setattr(vp, "update", lambda *a: asked.append(1))
    made[0].blank = True
    vp._poll_live_tick()
    assert asked == [], "nothing rendered yet"
    made[0].blank = False
    vp._poll_live_tick()
    assert len(asked) == 1
    vp._poll_live_tick()
    assert len(asked) == 1, "the same frame asked for a second paint"
    made[0].frame_id += 1
    vp._poll_live_tick()
    assert len(asked) == 2


def test_a_renderer_that_dies_hands_the_pane_back_to_shaded(pane):
    vp, made = pane
    vp.set_display_mode("raytraced")

    def dead():
        raise RuntimeError("device lost")
    made[0].frame = dead
    vp._poll_live_tick()
    assert made[0].closed == 1 and vp._live_source is None
    assert not vp._live_timer.isActive(), "still asking a dead renderer"
    QApplication.processEvents()                # the switch waits a turn
    assert vp.display_mode == "shaded"


# -- on a real GL surface -------------------------------------------------------

@pytest.fixture
def window(_qapp, monkeypatch):
    from serpentine3d.app import MainWindow
    w = MainWindow()
    w.set_view_layout("single")
    w.resize(900, 700)
    w.show()
    vp = w.viewport
    vp.grabFramebuffer()
    if not (vp.isValid() and vp._mesh_prog):
        w.mark_saved()
        w.close()
        pytest.skip("no GL 3.3 context here")
    made: list = []
    monkeypatch.setattr(vp, "_open_live_source", _fake_opener(vp, made))
    yield w, made
    vp.set_display_mode("shaded")
    w.mark_saved()
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _is(color, rgb, slack=4):
    return all(abs(a - b) <= slack
               for a, b in zip((color.red(), color.green(), color.blue()),
                               rgb))


def _samples(image):
    """The centre and a corner clear of the axis triad (bottom left)."""
    w, h = image.width(), image.height()
    return (image.pixelColor(w // 2, h // 2),
            image.pixelColor(w - 3, 2))


def test_a_paint_shows_the_frame_over_the_whole_pane(window):
    w, _made = window
    vp = w.viewport
    w.scene.add(g.make_box((0, 0, 0), 1, 1, 1), name="box")
    vp.zoom_extents()
    vp.set_display_mode("raytraced")
    centre, corner = _samples(vp.grabFramebuffer())
    assert _is(centre, ORANGE), centre.name()
    assert _is(corner, ORANGE), corner.name()


def test_the_frame_is_the_right_way_up(window):
    """Frames come top row first; GL wants the bottom row first."""
    w, made = window
    vp = w.viewport
    vp.set_display_mode("raytraced")
    made[0].bottom = BLUE
    image = vp.grabFramebuffer()
    x = image.width() // 2
    top = image.pixelColor(x, image.height() // 8)
    bottom = image.pixelColor(x, image.height() * 7 // 8)
    assert _is(top, ORANGE), top.name()
    assert _is(bottom, BLUE), bottom.name()


def test_before_the_first_frame_the_pane_keeps_its_background(window):
    w, made = window
    vp = w.viewport
    vp.set_display_mode("raytraced")
    made[0].blank = True
    vp._live_latest = None
    vp._live_uploaded = None
    vp._live_seen = None
    centre, corner = _samples(vp.grabFramebuffer())
    assert not _is(centre, ORANGE), centre.name()
    assert not _is(corner, ORANGE), corner.name()


def test_until_the_first_frame_the_pane_still_shows_the_model(window):
    """Going Raytraced never blanks the view: until the renderer's first
    frame lands, the pane keeps drawing the model as Shaded did, and the
    first frame takes over from it."""
    w, made = window
    vp = w.viewport
    w.scene.add(g.make_box((-5, -5, -5), 10, 10, 10), name="box")
    vp.zoom_extents()
    shaded_centre, empty_corner = _samples(vp.grabFramebuffer())
    vp.set_display_mode("raytraced")
    made[0].blank = True
    vp._live_latest = None
    vp._live_uploaded = None
    vp._live_seen = None
    centre, _corner = _samples(vp.grabFramebuffer())
    assert _is(centre, (shaded_centre.red(), shaded_centre.green(),
                        shaded_centre.blue()), slack=10), \
        f"{centre.name()} is not the shaded box {shaded_centre.name()}"
    assert not _is(centre, (empty_corner.red(), empty_corner.green(),
                            empty_corner.blue())), "the box went blank"
    assert vp.display_mode == "raytraced"
    made[0].blank = False
    made[0].frame_id += 1
    vp._poll_live()
    assert _is(_samples(vp.grabFramebuffer())[0], ORANGE)


def test_a_clear_background_shows_the_panes_own(window):
    """With the backdrop clear, Cycles hands back alpha 0 where nothing
    stands and partial alpha where a shadow falls: the frame goes over the
    pane's gradient, the colour taken as it is (straight, not
    premultiplied)."""
    w, made = window
    vp = w.viewport
    # Before the first frame the pane draws the model as Shaded, grid
    # included; with no grid and no model that is the bare gradient.
    vp.grid_visible = False
    vp.set_display_mode("raytraced")
    src = made[0]
    src.blank = True
    vp._live_latest = vp._live_uploaded = vp._live_seen = None
    before = vp.grabFramebuffer()
    x = before.width() // 2
    top_y, bottom_y = before.height() // 8, before.height() * 7 // 8
    ground = before.pixelColor(x, bottom_y)
    src.blank = False
    src.bottom, src.bottom_alpha = BLUE, 0       # nothing stands below
    src.frame_id += 1
    image = vp.grabFramebuffer()
    assert _is(image.pixelColor(x, top_y), ORANGE), \
        image.pixelColor(x, top_y).name()
    below = image.pixelColor(x, bottom_y)
    assert _is(below, (ground.red(), ground.green(), ground.blue()), 2), \
        (below.name(), ground.name())
    assert below.alpha() == 255, "the pane itself must stay opaque"
    # half covered: half the frame's colour, half the background's
    src.bottom_alpha = 128
    src.frame_id += 1
    below = vp.grabFramebuffer().pixelColor(x, bottom_y)
    half = [round(f * 128 / 255 + b * 127 / 255)
            for f, b in zip(BLUE, (ground.red(), ground.green(),
                                   ground.blue()))]
    assert _is(below, half, 3), (below.name(), half)
    assert below.alpha() == 255


def test_only_a_new_frame_id_is_uploaded(window):
    w, made = window
    vp = w.viewport
    vp.set_display_mode("raytraced")
    src = made[0]
    assert _is(_samples(vp.grabFramebuffer())[0], ORANGE)
    src.color = BLUE                            # same id: nothing new
    assert _is(_samples(vp.grabFramebuffer())[0], ORANGE)
    src.frame_id += 1
    assert _is(_samples(vp.grabFramebuffer())[0], BLUE)


def test_a_frame_of_another_size_still_fills_the_pane(window):
    """After a camera move Cycles hands back a quarter-size frame, then
    half, then full: each one is stretched over the whole pane."""
    w, made = window
    vp = w.viewport
    vp.set_display_mode("raytraced")
    src = made[0]
    vp.grabFramebuffer()
    for size, color in (((16, 12), BLUE), ((32, 24), ORANGE),
                        ((200, 150), BLUE)):
        src.size, src.color = size, color
        src.frame_id += 1
        centre, corner = _samples(vp.grabFramebuffer())
        assert _is(centre, color), (size, centre.name())
        assert _is(corner, color), (size, corner.name())
        assert vp._live_tex_size == size


def test_a_paint_after_an_orbit_sends_the_new_camera(window):
    w, made = window
    vp = w.viewport
    vp.set_display_mode("raytraced")
    src = made[0]
    vp.grabFramebuffer()
    vp.grabFramebuffer()
    assert len(src.cameras) == 1
    vp.camera.orbit(60, 20)
    vp.grabFramebuffer()
    assert len(src.cameras) == 2
    assert np.allclose(src.cameras[1][0], vp.camera.position)
