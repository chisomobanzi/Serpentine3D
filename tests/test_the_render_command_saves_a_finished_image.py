"""`render`: a finished Cycles image of the view, saved as a PNG.

Raytraced mode is a live view that sharpens while the view holds still;
`render` is the finished picture: the active view's camera at the pane's
size (or a multiple of it), as many samples as asked, denoised once, and
saved. A script or the bridge renders the same way through
`SerpApi.render`, and a headless script (serp3d-batch) through
`Document.render`, framing the whole model when there is no view.

Cycles is a separate download, so `raytrace.render_image` is stood in for
here by a fake that records what it was asked and hands back a gradient.
"""
from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from serpentine3d import raytrace
from serpentine3d.commands.base import resolve
from serpentine3d.core import geometry as g
from serpentine3d.raytrace import still


class FakeRender:
    """Stands in for raytrace.render_image: writes down each call and
    returns a red to blue gradient, half see-through on the right."""

    def __init__(self):
        self.calls = []
        self.fail = None
        self.during = None          # called while it "renders"

    def __call__(self, scene, eye, target, up, fov_deg, width, height,
                 samples=256, denoise=True, timeout=None, *, mesh=None,
                 progress=None):
        self.calls.append({"scene": scene, "eye": eye, "target": target,
                           "up": up, "fov": fov_deg,
                           "size": (width, height), "samples": samples,
                           "denoise": denoise, "timeout": timeout,
                           "mesh": mesh})
        if self.during is not None:
            self.during()
        if progress is not None:
            progress(samples // 2, samples)
        if self.fail is not None:
            raise self.fail
        rgba = np.zeros((height, width, 4), np.uint8)
        rgba[..., 0] = np.linspace(255, 0, width, dtype=np.uint8)
        rgba[..., 2] = np.linspace(0, 255, width, dtype=np.uint8)
        rgba[..., 3] = 255
        rgba[:, width // 2:, 3] = 128
        return rgba


@pytest.fixture
def fake_render(monkeypatch):
    fake = FakeRender()
    monkeypatch.setattr(raytrace, "render_image", fake)
    monkeypatch.setattr(raytrace, "why_unavailable", lambda: None)
    monkeypatch.delenv(still.TIMEOUT_ENV, raising=False)
    return fake


@pytest.fixture
def window(_qapp):
    from serpentine3d.app import MainWindow
    w = MainWindow()
    w.set_view_layout("single")
    w.viewport.resize(640, 480)
    said: list = []
    w.ctx.add_echo_listener(said.append)
    w.scene.add(g.make_box((0, 0, 0), 2, 1, 1), name="Box")
    w.viewport.zoom_extents()
    yield w, said
    w.viewport.set_display_mode("shaded")
    w.mark_saved()
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# A live window answers a file prompt with its chooser; --headless keeps the
# typed one, as a script gets.

def _answer(w, *answers):
    for a in answers:
        assert w.processor.busy, f"nothing asked for {a!r}"
        w.processor.provide_text(str(a))
    assert not w.processor.busy, w.processor.prompt_text()


# -- the command ----------------------------------------------------------

def test_render_is_its_own_command_and_rendered_keeps_its_name():
    assert resolve("render").name == "render"
    assert "render" not in resolve("rendered").aliases
    assert resolve("rendered").name == "rendered"


def test_the_command_renders_the_view_and_saves_a_png(window, fake_render,
                                                      tmp_path):
    w, said = window
    vp = w.viewport
    out = tmp_path / "shot.png"
    w.run_command("render --headless")
    _answer(w, 64, 0.5, out)
    (call,) = fake_render.calls
    assert call["scene"] is w.scene
    assert call["size"] == (320, 240)
    assert call["samples"] == 64 and call["denoise"] is True
    assert call["timeout"] == still.DEFAULT_TIMEOUT_S
    eye, target, up, fov = still.view_of(vp.camera)
    assert np.allclose(call["eye"], eye) and np.allclose(call["target"],
                                                         target)
    assert np.allclose(call["up"], up) and call["fov"] == pytest.approx(fov)
    image = QImage(str(out))
    assert (image.width(), image.height()) == (320, 240)
    assert image.hasAlphaChannel()
    left, right = image.pixelColor(2, 120), image.pixelColor(317, 120)
    assert left.red() > 240 and left.alpha() == 255
    assert right.blue() > 240 and right.alpha() == 128
    assert any(str(out) in s and "320x240" in s for s in said), said


def test_the_path_offered_sits_beside_the_document(window, fake_render,
                                                   tmp_path):
    w, _said = window
    w.run_command("render --headless")
    _answer_until_path = (64, 1)
    for a in _answer_until_path:
        w.processor.provide_text(str(a))
    assert w.processor.request.default == "~/render.png"
    w.processor.cancel()
    w.ctx.current_path = str(tmp_path / "ring.serp")
    w.run_command("render --headless")
    for a in _answer_until_path:
        w.processor.provide_text(str(a))
    assert w.processor.request.default == str(tmp_path / "ring-render.png")
    w.processor.provide_text("")              # Enter takes it
    assert (tmp_path / "ring-render.png").exists()


def test_a_name_without_png_gets_it(window, fake_render, tmp_path):
    w, _said = window
    w.run_command("render --headless")
    _answer(w, 8, 0.25, tmp_path / "plain")
    assert (tmp_path / "plain.png").exists()


def test_a_render_that_takes_too_long_says_so_and_saves_nothing(
        window, fake_render, tmp_path, monkeypatch):
    w, said = window
    monkeypatch.setenv(still.TIMEOUT_ENV, "90")
    fake_render.fail = TimeoutError("3 of 64 samples in 90 s")
    w.run_command("render --headless")
    _answer(w, 64, 1, tmp_path / "late.png")
    assert fake_render.calls[0]["timeout"] == 90.0
    assert not (tmp_path / "late.png").exists()
    assert any(s.startswith("Render stopped") and "3 of 64" in s
               for s in said), said


def test_a_failed_render_says_why(window, fake_render, tmp_path):
    w, said = window
    fake_render.fail = RuntimeError("Cycles: out of device memory")
    w.run_command("render --headless")
    _answer(w, 64, 1, tmp_path / "x.png")
    assert any(s.startswith("Render failed") and "out of device memory" in s
               for s in said), said


def test_without_cycles_it_says_why_and_asks_nothing(window, monkeypatch):
    w, said = window
    monkeypatch.setattr(raytrace, "why_unavailable",
                        lambda: "No Cycles build here.")
    w.run_command("render --headless")
    assert not w.processor.busy
    assert "No Cycles build here." in said


def test_a_raytraced_pane_gives_the_device_up_while_it_renders(
        window, fake_render, tmp_path, monkeypatch):
    """Two sessions on one device share it: the live one stops for the
    render and starts again after."""
    w, _said = window
    vp = w.viewport
    opened: list = []

    class Source:
        def __init__(self):
            self.closed = 0

        def set_camera(self, *a):
            pass

        def scene_changed(self, scene):
            pass

        def resize(self, *a):
            pass

        def frame(self):
            return None

        def close(self):
            self.closed += 1

    def opener():
        opened.append(Source())
        return opened[-1]
    monkeypatch.setattr(vp, "_open_live_source", opener)
    assert vp.set_display_mode("raytraced")
    seen = []
    fake_render.during = lambda: seen.append(vp._live_source)
    w.run_command("render --headless")
    _answer(w, 16, 1, tmp_path / "live.png")
    assert seen == [None], "the live session kept the device"
    assert opened[0].closed == 1 and len(opened) == 2
    assert vp.display_mode == "raytraced" and vp._live_source is opened[1]


# -- for scripts and the bridge -------------------------------------------

def test_the_api_renders_the_active_view(window, fake_render, tmp_path):
    from serpentine3d.api import SerpApi
    w, _said = window
    out = tmp_path / "api.png"
    got = SerpApi(w).render(str(out), width=200, height=100, samples=32)
    assert got["path"] == str(out) and out.exists()
    assert (got["width"], got["height"], got["samples"]) == (200, 100, 32)
    (call,) = fake_render.calls
    assert call["size"] == (200, 100) and call["samples"] == 32
    eye, target, _up, _fov = still.view_of(w.viewport.camera)
    assert np.allclose(call["eye"], eye) and np.allclose(call["target"],
                                                         target)


def test_the_api_takes_a_camera_or_a_view_to_frame(window, fake_render,
                                                   tmp_path):
    from serpentine3d.api import ApiError, SerpApi
    w, _said = window
    api = SerpApi(w)
    api.render(str(tmp_path / "a.png"), 160, 90, 8,
               camera={"eye": [10, -10, 5], "target": [1, 0.5, 0.5],
                       "fov": 30})
    call = fake_render.calls[-1]
    assert call["eye"] == (10.0, -10.0, 5.0)
    assert call["target"] == (1.0, 0.5, 0.5)
    assert call["up"] == (0.0, 0.0, 1.0) and call["fov"] == 30.0
    api.render(str(tmp_path / "b.png"), 160, 90, 8, camera="top")
    call = fake_render.calls[-1]
    # straight down over the box, the whole of it in sight
    assert np.allclose(call["target"][:2], (1.0, 0.5), atol=1e-6)
    assert call["eye"][2] > 1.0
    assert np.allclose(call["eye"][:2], call["target"][:2], atol=0.05)
    with pytest.raises(ApiError):
        api.render(str(tmp_path / "c.png"), 160, 90, 8, camera="sideways")
    fake_render.fail = RuntimeError("Cycles: out of device memory")
    with pytest.raises(ApiError, match="out of device memory"):
        api.render(str(tmp_path / "d.png"), 160, 90, 8)


def test_a_headless_script_renders_the_whole_model(fake_render, tmp_path):
    from serpentine3d.scripting import Document
    doc = Document()
    doc.add(g.make_box((10, 0, 0), 4, 4, 4), name="Crate")
    got = doc.render(str(tmp_path / "crate.png"), width=320, height=180,
                     samples=16)
    assert (tmp_path / "crate.png").exists() and got["samples"] == 16
    call = fake_render.calls[0]
    assert call["size"] == (320, 180)
    # framed in perspective on the crate's middle
    assert np.allclose(call["target"], (12, 2, 2), atol=1e-6)
    assert call["fov"] == pytest.approx(45.0)
