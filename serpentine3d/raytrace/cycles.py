"""Cycles as a FrameSource: Blender's path tracer, driven live.

The compiled module (``_serpcycles``, our pybind11 binding over a Cycles
interactive session) lives outside the wheel, under ``cycles_dir()``. It
renders on its own threads; ``frame()`` here only copies out the newest
image, so the viewport can poll it every paint.

The binding can neither resize a session nor take a mesh back out, so a
resize or a model edit throws the session away and builds a new one. Both
wait until things have been quiet for ``REBUILD_QUIET_S`` and happen on the
next ``frame()`` poll: a window drag or a gumball drag rebuilds once, when
it stops, and the last image stands in until the new session draws.

Serpentine is Z-up like Cycles' world, so eye, target and up go straight
through. Nothing is imported from the build until a source is opened, so
this module loads fine on a machine without it.
"""
from __future__ import annotations

import glob
import math
import os
import sys
import time

import numpy as np

from ..core.materials import cycles_material
from ..core.tessellate import tessellate

DEVICE_ENV = "SERP3D_CYCLES_DEVICE"
HDRI_ENV = "SERP3D_CYCLES_HDRI"
DENOISE_ENV = "SERP3D_CYCLES_DENOISE"
# With the denoiser on, it waits for this many samples first.
DENOISE_FROM_SAMPLE = 64
# Blender's own studio sky, when Blender is installed as a snap. The version
# is a wildcard so the next snap bump does not lose it. Bundling a sky of our
# own comes with the downloadable build.
HDRI_GLOB = ("/snap/blender/current/*/datafiles/studiolights/world/"
             "courtyard.exr")

# How long resizes and edits must stop before the session is rebuilt.
REBUILD_QUIET_S = 0.15
# Viewports wider than this render at half size on each axis and the
# viewport scales the frame up: a 1920x1080 pane renders 960x540. Noise
# costs more than resolution in a live path-traced view, so the samples go
# further at half size.
HALF_SIZE_ABOVE = 1280

# What add_material took before dispersion and coat came in.
_OLD_MATERIAL_KEYS = ("color", "metallic", "roughness", "transmission", "ior")

# best first; CPU when neither is there
_PREFERRED = ("OPTIX", "CUDA")
_clock = time.monotonic
_module = None


def _load_module(prefix: str):
    """The compiled binding, set up once per process.

    The .so stays in ``<prefix>/serpcycles``: it finds Blender's libraries
    through ``$ORIGIN/../lib``, so it cannot be copied anywhere else.
    """
    global _module
    if _module is None:
        path = os.path.join(prefix, "serpcycles")
        if path not in sys.path:
            sys.path.insert(0, path)
        import _serpcycles
        # where Cycles looks for its kernels and data
        _serpcycles.init(prefix)
        _module = _serpcycles
    return _module


def choose_device(listing) -> str:
    """OPTIX, CUDA or CPU, best first, from ``devices()``' "TYPE: name"
    lines. SERP3D_CYCLES_DEVICE picks one; a device this machine lacks
    falls back to CPU, as the binding itself would."""
    have = {str(line).split(":", 1)[0].strip().upper() for line in listing}
    wanted = (os.environ.get(DEVICE_ENV) or "").strip().upper()
    if wanted:
        return wanted if wanted in have else "CPU"
    return next((d for d in _PREFERRED if d in have), "CPU")


def choose_hdri() -> str | None:
    """The sky that lights the scene. With none, the session renders
    black: Cycles' default world is empty and the scene has no lamps."""
    given = os.environ.get(HDRI_ENV)
    if given:
        return given
    found = sorted(glob.glob(HDRI_GLOB))
    return found[0] if found else None


def render_size(width: int, height: int) -> tuple[int, int]:
    """The size to render a ``width`` x ``height`` viewport at (see
    HALF_SIZE_ABOVE)."""
    w, h = int(width), int(height)
    if w > HALF_SIZE_ABOVE:
        w, h = w // 2, h // 2
    return max(1, w), max(1, h)


def cycles_fov(fov_deg: float, width: int, height: int) -> float:
    """``Camera.fov`` is vertical; Cycles fits its fov to the longer side,
    so a frame taller than it is wide needs the horizontal angle."""
    if height <= width:
        return float(fov_deg)
    half = math.tan(math.radians(fov_deg) / 2) * width / height
    return math.degrees(2 * math.atan(half))


def usable_up(eye, target, up):
    """``up``, unless it runs along the view: Cycles crosses the two, and a
    zero cross product makes a camera of NaNs (a plan view with Z up)."""
    fwd = np.subtract(target, eye, dtype=float)
    u = np.asarray(up, float)
    if np.linalg.norm(np.cross(fwd, u)) > 1e-9 * (
            np.linalg.norm(fwd) * np.linalg.norm(u) + 1e-30):
        return up
    # The world axis least along the view, made square to it. Y before X,
    # so looking straight down puts +Y up the frame, as a plan view does.
    f = fwd / np.linalg.norm(fwd)
    axis = min((np.eye(3)[i] for i in (1, 0, 2)),
               key=lambda a: abs(float(a @ f)))
    fixed = axis - (axis @ f) * f
    return tuple(float(c) for c in fixed / np.linalg.norm(fixed))


def _triangles_of(obj, shape):
    """``shape``'s vertices and triangles as the binding takes them, or
    (None, None) for one with no faces. The mesh the viewport drew it with,
    when it has one: tessellating again would build normals, edges and
    isocurves nobody here reads (1.3 s entering the mode on a ring)."""
    mesh = obj._mesh if obj.mesh_ready else None
    if mesh is None:
        mesh = tessellate(shape)
    if not mesh.has_faces:
        return None, None
    return (np.ascontiguousarray(mesh.vertices, np.float32),
            np.ascontiguousarray(mesh.triangles, np.int32))


class CyclesSource:
    """A live Cycles render of ``scene`` for one viewport (FrameSource)."""

    def __init__(self, scene, width: int, height: int):
        from . import cycles_dir
        self._sc = _load_module(cycles_dir())
        self.device = choose_device(self._sc.devices())
        self._hdri = choose_hdri()
        self._scene = scene
        self._size = render_size(width, height)
        self._camera = None           # (eye, target, up, fov_deg) as given
        self._meshes = {}             # obj id -> (shape, vertices, triangles)
        self._parts = []              # (material kwargs, vertices, triangles)
        self._bounds = None
        self._renderer = None
        self._built_size = None
        self._started = False
        self._base = 0                # ids handed out before this session
        self._last = None             # the last frame handed out
        self._dirty = False           # a rebuild is waiting for quiet
        self._dirty_scene = False
        self._dirty_at = 0.0
        self._closed = False
        self._old_materials = False   # the build lacks dispersion and coat
        self._collect()
        self._build()

    # -- FrameSource --------------------------------------------------------

    def set_camera(self, eye, target, up, fov_deg) -> None:
        if self._closed:
            return
        self._camera = (eye, target, up, fov_deg)
        self._send_camera()

    def scene_changed(self, scene) -> None:
        if self._closed:
            return
        self._scene = scene
        self._dirty_scene = True
        self._mark_dirty()

    def resize(self, width: int, height: int) -> None:
        if self._closed:
            return
        self._size = render_size(width, height)
        if self._size != self._built_size:
            self._mark_dirty()

    def frame(self):
        if self._closed:
            return None
        if self._dirty and _clock() - self._dirty_at >= REBUILD_QUIET_S:
            self._dirty = False
            if self._dirty_scene:
                self._dirty_scene = False
                self._collect()
            self._build()
        got = self._renderer.frame()
        if got is None:
            # a fresh session has not drawn yet: keep showing the old image
            return self._last
        fid, samples, _ms, rgba = got
        self._last = (self._base + int(fid), int(samples), rgba)
        return self._last

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._last = None
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None

    # -- building -----------------------------------------------------------

    def _mark_dirty(self):
        self._dirty = True
        self._dirty_at = _clock()

    def _collect(self):
        """The triangles of what shows, reusing meshes whose shape is
        unchanged (an edit replaces an object's shape rather than changing
        it)."""
        meshes, parts = {}, []
        lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
        scene = self._scene
        for obj in scene.visible_objects():
            shape = obj.shape
            if shape is None:
                continue
            held = self._meshes.get(obj.id)
            if held is not None and held[0] is shape:
                v, t = held[1], held[2]
            else:
                v, t = _triangles_of(obj, shape)
            meshes[obj.id] = (shape, v, t)
            if v is None:
                continue
            parts.append((cycles_material(obj.material,
                                          scene.render_color_of(obj)), v, t))
            lo = np.minimum(lo, v.min(axis=0))
            hi = np.maximum(hi, v.max(axis=0))
        self._meshes, self._parts = meshes, parts
        self._bounds = (lo, hi) if parts else None

    def _build(self):
        """A new session at the current size holding the collected scene.
        The old one goes first, so two never hold the device at once."""
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
        # frame ids carry on from the last one handed out
        if self._last is not None:
            self._base = self._last[0]
        w, h = self._size
        r = self._sc.Renderer(self.device, w, h)
        # Off on every device unless asked for. On OptiX a move costs 430 ms
        # with the denoiser against 20 ms without, and even armed from
        # sample 64 it slows tracing 4x before it starts; on CPU it starves
        # the tracer (283 ms a frame against 27 ms).
        if os.environ.get(DENOISE_ENV):
            r.set_denoise(True, DENOISE_FROM_SAMPLE)
        else:
            r.set_denoise(False, 1)
        if self._hdri:
            r.set_environment(self._hdri, 1.0)
        for material, v, t in self._parts:
            r.add_mesh(v, t, self._add_material(r, material), smooth=True)
        if self._bounds is not None:
            # a floor under the model to land its shadows on
            lo, hi = self._bounds
            size = float((hi - lo).max()) * 25.0 or 1.0
            cx, cy = (lo[:2] + hi[:2]) / 2
            z = float(lo[2])
            floor = r.add_material(color=(0.8, 0.8, 0.78), roughness=0.6)
            quad = [[cx - size, cy - size, z], [cx + size, cy - size, z],
                    [cx + size, cy + size, z], [cx - size, cy + size, z]]
            r.add_mesh(np.array(quad, np.float32),
                       np.array([[0, 1, 2], [0, 2, 3]], np.int32), floor,
                       smooth=False)
        self._renderer = r
        self._built_size = (w, h)
        self._started = False
        self._send_camera()

    def _add_material(self, r, material: dict) -> int:
        """``material`` (``cycles_material``'s keys) as a shader in ``r``.
        A build from before dispersion and coat takes only the first five
        keys; it is asked once, and the answer kept."""
        if not self._old_materials:
            try:
                return r.add_material(**material)
            except TypeError:
                self._old_materials = True
        return r.add_material(**{k: material[k] for k in _OLD_MATERIAL_KEYS})

    def _send_camera(self):
        """The camera to the live session, starting it on the first one: a
        session started before then would render from the world origin."""
        if self._camera is None or self._renderer is None:
            return
        eye, target, up, fov_deg = self._camera
        w, h = self._built_size
        self._renderer.set_camera(
            tuple(map(float, eye)), tuple(map(float, target)),
            tuple(map(float, usable_up(eye, target, up))),
            cycles_fov(float(fov_deg), w, h))
        if not self._started:
            self._renderer.start()
            self._started = True
