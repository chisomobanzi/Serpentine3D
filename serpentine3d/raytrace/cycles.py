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
from dataclasses import dataclass

import numpy as np

from ..core import geometry
from ..core.materials import cycles_material
from ..core.tessellate import default_deflection, tessellate

DEVICE_ENV = "SERP3D_CYCLES_DEVICE"
HDRI_ENV = "SERP3D_CYCLES_HDRI"
DENOISE_ENV = "SERP3D_CYCLES_DENOISE"
# How a session looks, read each time one is built (see Setup), so a capture
# script or a user can choose without a settings page.
HDRI_STRENGTH_ENV = "SERP3D_CYCLES_HDRI_STRENGTH"
HDRI_ROTATION_ENV = "SERP3D_CYCLES_HDRI_ROTATION"
LOOK_ENV = "SERP3D_CYCLES_LOOK"
BACKDROP_ENV = "SERP3D_CYCLES_BACKDROP"
SCALE_ENV = "SERP3D_CYCLES_SCALE"
MESH_ENV = "SERP3D_CYCLES_MESH"
# With the denoiser on, it waits for this many samples first.
DENOISE_FROM_SAMPLE = 64
# Blender's own studio sky, when Blender is installed as a snap. The version
# is a wildcard so the next snap bump does not lose it. Bundling a sky of our
# own comes with the downloadable build.
HDRI_GLOB = ("/snap/blender/current/*/datafiles/studiolights/world/"
             "courtyard.exr")
# The light when no sky is found, on a build that can light with a plain
# colour: an even overcast grey rather than a black frame.
NO_SKY_GREY = (0.6, 0.6, 0.6)

# Cycles' view transforms, the first the default. AgX rolls bright
# highlights off towards white the way film does, where Standard clips them
# flat: gold and gems are all highlight.
LOOKS = ("agx", "standard")
# What stands behind the model, the first the default. "catcher": nothing,
# so the pane's own background shows through, with a floor that keeps only
# the shadows falling on it. "floor": a visible floor under the sky.
# "none": nothing at all, not even shadows.
BACKDROPS = ("catcher", "floor", "none")

# The triangles Cycles is given, the first the default. "display": the
# mesh the viewport draws, which is there already, so the mode opens at
# once. "fine": the shape meshed again, on a copy, for a final render, where
# a curved silhouette shows the display mesh's facets.
MESHES = ("display", "fine")
# A fine mesh strays this fraction of the display mesh's distance from the
# surface, and turns at most this many radians between facets (the display
# mesh's FACE_ANGLE is 0.35).
FINE_DEFLECTION = 0.25
FINE_ANGLE = 0.12
# Kinds with faces to mesh finer: a mesh object is its own triangles, and a
# curve, a point or a picture has none for Cycles.
_FINE_KINDS = ("solid", "surface", "compound")

# How long resizes and edits must stop before the session is rebuilt.
REBUILD_QUIET_S = 0.15
# Viewports wider than this render at half size on each axis and the
# viewport scales the frame up: a 1920x1080 pane renders 960x540. Noise
# costs more than resolution in a live path-traced view, so the samples go
# further at half size. SERP3D_CYCLES_SCALE overrides it.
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


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if math.isfinite(value) else default


def _env_choice(name: str, options: tuple) -> str:
    """One of ``options`` named by the variable, or else the first."""
    value = (os.environ.get(name) or "").strip().lower()
    return value if value in options else options[0]


@dataclass(frozen=True)
class Setup:
    """How a session is lit and finished, from the environment: the sky
    (SERP3D_CYCLES_HDRI), how bright (..._HDRI_STRENGTH) and turned how far
    about Z in degrees (..._HDRI_ROTATION), the look (..._LOOK, LOOKS) and
    what stands behind the model (..._BACKDROP, BACKDROPS)."""
    hdri: str | None = None
    strength: float = 1.0
    rotation: float = 0.0
    look: str = LOOKS[0]
    backdrop: str = BACKDROPS[0]


def choose_setup() -> Setup:
    return Setup(hdri=choose_hdri(),
                 strength=max(0.0, _env_float(HDRI_STRENGTH_ENV, 1.0)),
                 rotation=_env_float(HDRI_ROTATION_ENV, 0.0),
                 look=_env_choice(LOOK_ENV, LOOKS),
                 backdrop=_env_choice(BACKDROP_ENV, BACKDROPS))


def render_size(width: int, height: int) -> tuple[int, int]:
    """The size to render a ``width`` x ``height`` viewport at, in the
    logical pixels the viewport measures in. SERP3D_CYCLES_SCALE, a number,
    multiplies it: 1 renders at the pane's own size, 2 at the device pixels
    of a 2x screen. Unset or "auto", a pane wider than HALF_SIZE_ABOVE
    renders at half size."""
    w, h = int(width), int(height)
    scale = _env_float(SCALE_ENV, 0.0)
    if scale > 0.0:
        w, h = round(w * scale), round(h * scale)
    elif w > HALF_SIZE_ABOVE:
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


def _triangles_of(obj, quality: str):
    """``obj``'s vertices and triangles as the binding takes them, or
    (None, None) for one with no faces, meshed as ``quality`` (MESHES) asks.

    "display" is the mesh the viewport draws ``obj`` with, kept on the
    object: one it made already costs nothing (meshing every object again
    froze the app for 1.3 s entering the mode on a ring), and one made here
    is there for the pane when it leaves the mode. "fine" meshes a copy,
    since BRepMesh keeps what it makes on the shape it is given and the
    drawing's own shape keeps the mesh it is drawn with.
    """
    if quality == "fine" and obj.kind in _FINE_KINDS:
        shape = obj.shape
        mesh = tessellate(geometry.copy_shape(shape),
                          deflection=default_deflection(shape)
                          * FINE_DEFLECTION,
                          angular=FINE_ANGLE)
    else:
        mesh = obj.mesh
    if not mesh.has_faces:
        return None, None
    return (np.ascontiguousarray(mesh.vertices, np.float32),
            np.ascontiguousarray(mesh.triangles, np.int32))


def _dress(r, setup: Setup) -> str | None:
    """Light and finish session ``r`` as ``setup`` says. Returns the floor
    it wants: "floor", "catcher" (one that keeps only its shadows) or None.

    A build from before the look and backdrop settings gets what it can
    show: its own look, the sky lit without turning, and a visible floor
    where a shadow catcher was asked for, since it has no transparent
    background for one to stand on.
    """
    if setup.hdri:
        try:
            r.set_environment(setup.hdri, setup.strength, setup.rotation)
        except TypeError:
            r.set_environment(setup.hdri, setup.strength)
    elif hasattr(r, "set_environment_color"):
        # no sky anywhere: an overcast grey lights it rather than nothing
        r.set_environment_color(NO_SKY_GREY, setup.strength)
    if hasattr(r, "set_view_transform"):
        r.set_view_transform(setup.look)
    clear = (setup.backdrop != "floor"
             and hasattr(r, "set_transparent_background"))
    if clear:
        # The pane's own background shows through, so the model sits in
        # the view as it does in every other mode.
        r.set_transparent_background(True)
    if setup.backdrop == "none":
        return None
    return "catcher" if setup.backdrop == "catcher" and clear else "floor"


def _add_floor(r, bounds, catcher: bool):
    """A floor under the model to land its shadows on: under its lowest
    point, reaching far enough round it to fill the frame."""
    lo, hi = bounds
    size = float((hi - lo).max()) * 25.0 or 1.0
    cx, cy = (lo[:2] + hi[:2]) / 2
    z = float(lo[2])
    shader = r.add_material(color=(0.8, 0.8, 0.78), roughness=0.6)
    quad = [[cx - size, cy - size, z], [cx + size, cy - size, z],
            [cx + size, cy + size, z], [cx - size, cy + size, z]]
    args = (np.array(quad, np.float32),
            np.array([[0, 1, 2], [0, 2, 3]], np.int32), shader)
    if catcher:
        return r.add_mesh(*args, smooth=False, shadow_catcher=True)
    return r.add_mesh(*args, smooth=False)


class CyclesSource:
    """A live Cycles render of ``scene`` for one viewport (FrameSource)."""

    def __init__(self, scene, width: int, height: int, *,
                 mesh: str | None = None):
        from . import cycles_dir
        self._sc = _load_module(cycles_dir())
        self.device = choose_device(self._sc.devices())
        self._scene = scene
        self._view = (width, height)  # the pane, in logical pixels
        self._size = render_size(width, height)
        self._camera = None           # (eye, target, up, fov_deg) as given
        # MESHES; None reads SERP3D_CYCLES_MESH whenever it collects
        self._mesh = mesh if mesh in MESHES else None
        # id(shape) -> (shape, quality, vertices, triangles): per shape, so
        # an object keeps its triangles whatever else changes around it
        self._meshes = {}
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
        self._view = (width, height)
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
        quality = self._mesh or _env_choice(MESH_ENV, MESHES)
        meshes, parts = {}, []
        lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
        scene = self._scene
        for obj in scene.visible_objects():
            shape = obj.shape
            if shape is None:
                continue
            held = self._meshes.get(id(shape))
            if held is not None and held[0] is shape and held[1] == quality:
                v, t = held[2], held[3]
            else:
                v, t = _triangles_of(obj, quality)
            meshes[id(shape)] = (shape, quality, v, t)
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
        # the settings as they are now: a rebuild picks up a change
        setup = choose_setup()
        self._size = w, h = render_size(*self._view)
        r = self._sc.Renderer(self.device, w, h)
        # Off on every device unless asked for. On OptiX a move costs 430 ms
        # with the denoiser against 20 ms without, and even armed from
        # sample 64 it slows tracing 4x before it starts; on CPU it starves
        # the tracer (283 ms a frame against 27 ms).
        if os.environ.get(DENOISE_ENV):
            r.set_denoise(True, DENOISE_FROM_SAMPLE)
        else:
            r.set_denoise(False, 1)
        floor = _dress(r, setup)
        for material, v, t in self._parts:
            r.add_mesh(v, t, self._add_material(r, material), smooth=True)
        if self._bounds is not None and floor is not None:
            _add_floor(r, self._bounds, catcher=floor == "catcher")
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
