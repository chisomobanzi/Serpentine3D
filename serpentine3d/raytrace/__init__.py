"""Live raytracing behind the viewport's Raytraced display mode.

The viewport owns one FrameSource while the mode is on. It sends the camera
whenever the view changes and polls ``frame()`` each time it paints; the
source renders on its own threads and hands back the newest image it has.
Nothing in here draws: the viewport draws, the source renders.
``render_image`` renders one finished still, and ``still`` saves one as a
PNG for the `render` command and scripts.

The only source so far is Cycles (``cycles.py``), loaded from a build that
lives outside the wheel; ``open_source`` says why when there is none.
"""
from __future__ import annotations

import os
from typing import Protocol

import numpy as np

Vec3 = tuple[float, float, float]

# Where the Cycles build lives: a prefix holding ``serpcycles/_serpcycles*.so``
# and the ``lib/`` it loads beside itself. An optional download lands in the
# default; the env var points a dev build at a checkout.
CYCLES_DIR_ENV = "SERP3D_CYCLES_DIR"
DEFAULT_CYCLES_DIR = os.path.expanduser("~/.serpentine3d/cycles")


class FrameSource(Protocol):
    """A live renderer the viewport can show."""

    def set_camera(self, eye: Vec3, target: Vec3, up: Vec3,
                   fov_deg: float) -> None:
        """A new view. The source restarts its render from this camera.
        ``fov_deg`` is the vertical field of view, as ``Camera.fov``."""

    def scene_changed(self, scene) -> None:
        """The model changed (``scene.revision`` moved). The source brings
        its copy up to date however it can; a full rebuild is allowed."""

    def resize(self, width: int, height: int) -> None:
        """The viewport is now this many pixels. The source may render
        smaller and let the viewport scale the frame up."""

    def frame(self) -> tuple[int, int, np.ndarray] | None:
        """The newest image, or None before the first one.

        ``(frame_id, samples, rgba)``: ``frame_id`` grows with every new
        image, so the same id twice means nothing new to upload;
        ``samples`` is how far the render has refined; ``rgba`` is
        ``(h, w, 4)`` uint8 sRGB, top row first."""

    def close(self) -> None:
        """Stop rendering and free the device. Safe to call twice."""


def cycles_dir() -> str:
    return os.environ.get(CYCLES_DIR_ENV) or DEFAULT_CYCLES_DIR


def why_unavailable() -> str | None:
    """None when a Cycles build is there to load, else a sentence for the
    status bar saying what is missing."""
    prefix = cycles_dir()
    if not os.path.isdir(os.path.join(prefix, "serpcycles")):
        return (f"Raytraced mode needs the Cycles add-on: nothing at {prefix} "
                f"(set {CYCLES_DIR_ENV} to a build).")
    return None


def open_source(scene, width: int, height: int) -> FrameSource | None:
    """A live source for ``scene``, or None (see ``why_unavailable``)."""
    if why_unavailable() is not None:
        return None
    from .cycles import CyclesSource
    return CyclesSource(scene, width, height)


def render_image(scene, eye: Vec3, target: Vec3, up: Vec3, fov_deg: float,
                 width: int, height: int, samples: int = 256,
                 denoise: bool = True, timeout: float | None = None, *,
                 mesh: str | None = None, progress=None) -> np.ndarray:
    """A finished image of ``scene`` from this camera: ``(height, width, 4)``
    uint8, sRGB with straight alpha (clear where the backdrop is), lit and
    finished as the live view is, ``samples`` deep and denoised once at the
    end when ``denoise``. ``mesh`` is "display" or "fine" (None: as
    SERP3D_CYCLES_MESH says); ``progress(done, samples)`` hears how far it
    has got. RuntimeError when there is no Cycles build or it fails,
    TimeoutError after ``timeout`` seconds."""
    why = why_unavailable()
    if why is not None:
        raise RuntimeError(why)
    from .cycles import render_still
    return render_still(scene, eye, target, up, fov_deg, width, height,
                        samples=samples, denoise=denoise, timeout=timeout,
                        mesh=mesh, progress=progress)
