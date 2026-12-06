"""Finished renders saved as PNGs: the `render` command, SerpApi.render and
Document.render all come through here.

A render takes a camera as the renderer does, ``(eye, target, up,
fov_deg)``: the active view's (``view_of``), or one that frames the whole
model from a named standard view (``framed_view``), which is what a script
with no window gets. Renders are perspective whatever the view shows, as
raytraced mode is.
"""
from __future__ import annotations

import math
import os
import time

# How long a render may run before it is given up on, in seconds.
TIMEOUT_ENV = "SERP3D_CYCLES_RENDER_TIMEOUT"
DEFAULT_TIMEOUT_S = 600.0


def timeout_s() -> float:
    """SERP3D_CYCLES_RENDER_TIMEOUT, or DEFAULT_TIMEOUT_S."""
    try:
        value = float(os.environ.get(TIMEOUT_ENV, ""))
    except ValueError:
        return DEFAULT_TIMEOUT_S
    return value if math.isfinite(value) and value > 0 else DEFAULT_TIMEOUT_S


def view_of(camera) -> tuple:
    """A ``ui.camera.Camera``'s view as the renderer takes it."""
    return (tuple(float(c) for c in camera.position),
            tuple(float(c) for c in camera.target),
            tuple(float(c) for c in camera.right_up()[1]),
            float(camera.fov))


def framed_view(scene, width: int, height: int,
                name: str = "perspective") -> tuple:
    """The whole model filling a ``width`` x ``height`` frame, seen from the
    standard view ``name``. ValueError for a name that is not one."""
    from ..ui.camera import Camera
    cam = Camera()
    cam.set_standard_view(name)
    cam.projection = "perspective"
    cam.zoom_extents(scene.bbox(), aspect=max(1, width) / max(1, height))
    return view_of(cam)


def view_for(scene, width: int, height: int, camera=None,
             current=None) -> tuple:
    """The view a render asks for: ``camera`` None takes ``current`` (a
    Camera, the active view's) or else frames the model in perspective; a
    standard view's name frames the model from there; a dict places it,
    ``{"eye", "target"}`` and optionally ``"up"`` (Z) and ``"fov"``
    (degrees, vertical, 45)."""
    if camera is None:
        if current is not None:
            return view_of(current)
        return framed_view(scene, width, height)
    if isinstance(camera, str):
        return framed_view(scene, width, height, camera.strip().lower())
    if isinstance(camera, dict):
        try:
            eye = tuple(float(c) for c in camera["eye"])
            target = tuple(float(c) for c in camera["target"])
            up = tuple(float(c) for c in camera.get("up", (0, 0, 1)))
            fov = float(camera.get("fov", 45.0))
        except (KeyError, TypeError, ValueError):
            raise ValueError('a camera is {"eye": [x, y, z], "target": '
                             '[x, y, z]}, with "up" and "fov" if wanted') \
                from None
        if len(eye) != 3 or len(target) != 3 or len(up) != 3:
            raise ValueError("eye, target and up take three numbers each")
        return eye, target, up, fov
    raise ValueError("camera is a standard view's name or "
                     '{"eye": [x, y, z], "target": [x, y, z]}')


def default_path(document: str | None) -> str:
    """Where a render is offered to go: beside the document, named after
    it, or in the home folder for one never saved."""
    if document:
        return os.path.splitext(document)[0] + "-render.png"
    return "~/render.png"


def save_png(rgba, path: str) -> bool:
    """``rgba``, ``(h, w, 4)`` uint8 with straight alpha, as a PNG."""
    import numpy as np
    from PySide6.QtGui import QImage
    pixels = np.ascontiguousarray(rgba, np.uint8)
    h, w = pixels.shape[:2]
    image = QImage(pixels.data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
    return image.save(path, "PNG")


def render_to_file(scene, path: str, width: int, height: int, view: tuple,
                   samples: int = 256, *, denoise: bool = True,
                   timeout: float | None = None, mesh: str | None = None,
                   progress=None) -> dict:
    """Render ``scene`` from ``view`` and save it at ``path`` (".png" added
    when it has none). ``timeout`` None waits SERP3D_CYCLES_RENDER_TIMEOUT.
    Returns where it went and what it took; raises what render_image does,
    and OSError when the file cannot be written."""
    from .. import raytrace
    path = os.path.abspath(os.path.expanduser(str(path).strip()))
    if not path.lower().endswith(".png"):
        path += ".png"
    w, h = max(1, int(width)), max(1, int(height))
    t0 = time.perf_counter()
    rgba = raytrace.render_image(
        scene, *view, w, h, samples=max(1, int(samples)), denoise=denoise,
        timeout=timeout_s() if timeout is None else float(timeout),
        mesh=mesh, progress=progress)
    seconds = time.perf_counter() - t0
    if not save_png(rgba, path):
        raise OSError(f"could not write {path}")
    return {"path": path, "width": w, "height": h,
            "samples": max(1, int(samples)), "seconds": round(seconds, 2)}
