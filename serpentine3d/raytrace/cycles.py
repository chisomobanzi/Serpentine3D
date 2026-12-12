"""Cycles as a FrameSource: Blender's path tracer, driven live.

The compiled module (``_serpcycles``, our pybind11 binding over a Cycles
interactive session) lives outside the wheel, under ``cycles_dir()``. It
renders on its own threads; ``frame()`` here only copies out the newest
image, so the viewport can poll it every paint.

A move, a material and hiding or showing an object go to the live session
at once, as the binding's live edits (``_LIVE_CALLS``): a gumball drag moves
the triangles the session holds rather than meshing every step. The binding
can neither resize a session nor take a mesh back out, so a resize or any
other model edit throws the session away and builds a new one, as does a
build without live edits. That waits until things have been quiet for
``REBUILD_QUIET_S`` and happens on the next ``frame()`` poll: a window drag
rebuilds once, when it stops, and the last image stands in until the new
session draws.

Serpentine is Z-up like Cycles' world, so eye, target and up go straight
through. Nothing is imported from the build until a source is opened, so
this module loads fine on a machine without it.
"""
from __future__ import annotations

import glob
import json
import math
import os
import sys
import time
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np

from ..core import geometry
from ..core.materials import cycles_material
from ..core.tessellate import default_deflection, tessellate
from ..utils.math3d import translation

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
# A live view held still samples this far, denoises once on the last sample
# and stops: every frame before it is raw, so the denoiser costs an orbit
# nothing and the samples on the way about 5%. On the ring with a Diamond
# stone at 960x540 (OptiX, RTX 5070 Laptop), 128 is clean about 2 s after
# the view settles, closer to a 2,048-sample reference than the 1,024 raw
# samples the view used to end on after 12 s. The CPU samples that scene
# at a quarter of the speed, or less, and denoises on the CPU too, which
# takes one to two seconds, so it stops at 32: clean in about 4 s, and
# closer to the reference than 256 raw samples.
# SERP3D_CYCLES_DENOISE: a number stops there instead, "off" never denoises.
SETTLE_SAMPLES = 128
CPU_SETTLE_SAMPLES = 32


def settle_samples(device: str, value: str | None) -> int | None:
    """The sample a live view on ``device`` denoises at and stops on, as
    SERP3D_CYCLES_DENOISE (``value``) says: a number that sample, "off" /
    "0" / "no" / "false" None (raw frames to the binding's own limit), and
    anything else the default for the device."""
    v = (value or "").strip().lower()
    if v in ("off", "no", "false", "0"):
        return None
    try:
        return max(1, int(v))
    except ValueError:
        return CPU_SETTLE_SAMPLES if device == "CPU" else SETTLE_SAMPLES
# Blender's own studio sky, when Blender is installed as a snap: the last
# resort, after the sky the Cycles download brings. The version is a
# wildcard so the next snap bump does not lose it.
HDRI_GLOB = ("/snap/blender/current/*/datafiles/studiolights/world/"
             "courtyard.exr")
# How the download's own sky (Poly Haven's Studio Small 09) lights the
# model, as in the launch video: turned so the key light falls from the
# left, and at 0.7 so gold keeps its colour under AgX.
BUILD_SKY_ROTATION = 90.0
BUILD_SKY_STRENGTH = 0.7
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

# What a session needs to follow an edit without being built again. Each
# restarts the render, and each is cheap enough to call every frame.
_LIVE_CALLS = ("set_object_transform", "set_material", "set_object_visible")
# How many shapes an object remembers besides its base, each with the
# transform that makes it from base: the one a drag began on and the last
# few it passed through, so an undo or a redo finds where it was.
_KEEP_SHAPES = 3
_IDENTITY = np.eye(4)
_IDENTITY.setflags(write=False)

# How long resizes and edits must stop before the session is rebuilt.
REBUILD_QUIET_S = 0.15
# Viewports wider than this render at half size on each axis and the
# viewport scales the frame up: a 1920x1080 pane renders 960x540. Noise
# costs more than resolution in a live path-traced view, so the samples go
# further at half size. SERP3D_CYCLES_SCALE overrides it.
HALF_SIZE_ABOVE = 1280

# What add_material took before dispersion and coat came in.
_OLD_MATERIAL_KEYS = ("color", "metallic", "roughness", "transmission", "ior")
# set_material's arguments after the shader's index, in order.
_MATERIAL_ORDER = (*_OLD_MATERIAL_KEYS, "dispersion", "coat")

# best first; CPU when neither is there
_PREFERRED = ("OPTIX", "CUDA")
_clock = time.monotonic
_module = None


def _load_module(prefix: str | None):
    """The compiled binding, set up once per process.

    The module stays in ``<prefix>/serpcycles``, so it cannot be copied
    anywhere else: on Linux it finds Blender's libraries through
    ``$ORIGIN/../lib``, and on Windows its DLLs sit beside it, where
    Python's loader looks.
    """
    global _module
    if _module is None:
        if prefix is None:
            from . import why_unavailable
            raise RuntimeError(why_unavailable() or "No Cycles build to load.")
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


def build_sky() -> str | None:
    """The sky the Cycles build being loaded brings: the file its
    serpcycles.json names as "sky", when it is there inside the build."""
    from . import cycles_dir
    prefix = cycles_dir()
    if prefix is None:
        return None
    try:
        with open(os.path.join(prefix, "serpcycles.json"),
                  encoding="utf-8") as f:
            named = json.load(f).get("sky")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(named, str) or not named or os.path.isabs(named):
        return None
    path = os.path.normpath(os.path.join(prefix, named))
    real = os.path.realpath(path)
    if (not real.startswith(os.path.realpath(prefix) + os.sep)
            or not os.path.isfile(real)):
        return None
    return path


def choose_hdri() -> str | None:
    """The sky that lights the scene: SERP3D_CYCLES_HDRI's, else the one
    the Cycles download brings, else Blender's courtyard where the Blender
    snap is. With none, an overcast grey lights it (NO_SKY_GREY). A named
    file that is not there is passed over: Cycles would show it magenta."""
    given = os.environ.get(HDRI_ENV)
    if given:
        if os.path.isfile(given):
            return given
        print(f"Raytraced: no sky at {given} ({HDRI_ENV}), so the default "
              "lights the scene.", file=sys.stderr)
    shipped = build_sky()
    if shipped is not None:
        return shipped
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
    hdri = choose_hdri()
    # The download's own sky comes with the turn and strength it was set
    # up with; any other starts plain. The variables win either way.
    shipped = hdri is not None and hdri == build_sky()
    strength = BUILD_SKY_STRENGTH if shipped else 1.0
    rotation = BUILD_SKY_ROTATION if shipped else 0.0
    return Setup(hdri=hdri,
                 strength=max(0.0, _env_float(HDRI_STRENGTH_ENV, strength)),
                 rotation=_env_float(HDRI_ROTATION_ENV, rotation),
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


def _carried(vertices, tfm) -> np.ndarray:
    """``vertices`` where the 4x4 ``tfm`` takes them, as the binding takes
    them; the very array when it leaves them be."""
    if tfm is _IDENTITY or np.array_equal(tfm, _IDENTITY):
        return vertices
    out = np.asarray(vertices, np.float64) @ tfm[:3, :3].T + tfm[:3, 3]
    return np.ascontiguousarray(out, np.float32)


class _Held:
    """One object as a session holds it: ``base``, the shape whose
    triangles went in, ``tfm``, the transform it stands at (world from
    base; sent, or waiting to be), and ``current``, the shape that transform
    stands for; its material; whether it is shown; and its object and
    shader in the session (None until it is built, and for one with no
    faces)."""

    def __init__(self, base, quality: str, vertices, triangles):
        self.base = self.current = base
        self.quality = quality
        self.vertices, self.triangles = vertices, triangles
        self.tfm = _IDENTITY
        self.material = None
        self.visible = True
        self.index = self.shader = None
        self._seen = OrderedDict()        # id(shape) -> (shape, tfm)
        self._low = None                  # (tfm, lowest z) last worked out

    def _tfm_of(self, shape):
        if shape is self.base:
            return _IDENTITY
        got = self._seen.get(id(shape))
        if got is None or got[0] is not shape:
            return None
        self._seen.move_to_end(id(shape))
        return got[1]

    def placing(self, obj):
        """The transform that makes ``obj``'s shape from base, or None when
        it is not base carried: reshaped, or moved from a shape not known
        here. A move says what it moved from (``SceneObject._moved``); a
        drag says it from the shape it began on, every step."""
        tfm = self._tfm_of(obj.shape)
        if tfm is None and obj._moved is not None:
            start, matrix = obj._moved
            before = self._tfm_of(start)
            if before is not None:
                tfm = np.asarray(matrix, float) @ before
        return tfm

    def move_to(self, shape, tfm):
        self.current, self.tfm = shape, tfm
        if shape is not self.base:
            self._seen[id(shape)] = (shape, tfm)
            self._seen.move_to_end(id(shape))
            while len(self._seen) > _KEEP_SHAPES:
                self._seen.popitem(last=False)

    def lowest(self) -> float | None:
        """The lowest point of what it holds, where it stands now."""
        if self.vertices is None:
            return None
        if self._low is None or self._low[0] is not self.tfm:
            z = (np.asarray(self.vertices, np.float64) @ self.tfm[2, :3]
                 + self.tfm[2, 3])
            self._low = (self.tfm, float(z.min()))
        return self._low[1]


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
        self._size = self._render_size()
        self._camera = None           # (eye, target, up, fov_deg) as given
        # What waits for the session to be ready for a reset (see _flush):
        # the camera, and live edits as (call, index) -> latest value.
        self._camera_due = False
        self._due = {}
        # MESHES; None reads SERP3D_CYCLES_MESH whenever it collects
        self._mesh = mesh if mesh in MESHES else None
        self._held = {}               # obj id -> _Held, in drawing order
        # id(shape) -> (shape, quality, vertices, triangles): per shape, so
        # an object keeps its triangles whatever else changes around it
        self._meshes = {}
        self._floor = None            # (index, z built at, z now)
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
        self._camera_due = True
        self._flush()

    def scene_changed(self, scene) -> None:
        if self._closed:
            return
        self._scene = scene
        if not self._follow(scene):
            self._dirty_scene = True
            self._mark_dirty()

    def resize(self, width: int, height: int) -> None:
        if self._closed:
            return
        self._view = (width, height)
        self._size = self._render_size()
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
        # handing out an image is what readies the session for what waits
        self._flush()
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

    def _follow(self, scene) -> bool:
        """Bring the live session round to ``scene`` with live edits, when
        every change is one: an object it holds moved (its shape is one it
        knows, carried), given another material, or hidden or shown again.
        False, with nothing sent, when only a rebuild will do: an object
        added, removed or reshaped, or a build without live edits."""
        r = self._renderer
        if r is None or not all(hasattr(r, name) for name in _LIVE_CALLS):
            return False
        shown = {o.id: o for o in scene.visible_objects()
                 if o.shape is not None}
        if any(oid not in self._held for oid in shown):
            return False                  # added, or shown the first time
        edits = []
        for oid, held in self._held.items():
            obj = shown.get(oid)
            if obj is None:
                if scene.get(oid) is None:
                    return False          # removed
                if held.visible:
                    edits.append((held, "visible", False))
                continue
            if not held.visible:
                edits.append((held, "visible", True))
            if obj.shape is not held.current:
                tfm = held.placing(obj)
                if tfm is None:
                    return False          # reshaped
                edits.append((held, "move", (obj.shape, tfm)))
            material = cycles_material(obj.material,
                                       scene.render_color_of(obj))
            if material != held.material:
                edits.append((held, "material", material))
        for held, kind, value in edits:
            if kind == "visible":
                held.visible = value
                if held.index is not None:
                    self._due[("set_object_visible", held.index)] = value
            elif kind == "move":
                shape, tfm = value
                if held.index is not None and not np.array_equal(tfm,
                                                                 held.tfm):
                    self._due[("set_object_transform", held.index)] = tfm
                held.move_to(shape, tfm)
            else:
                held.material = value
                if held.shader is not None:
                    self._due[("set_material", held.shader)] = value
        if any(kind != "material" for _held, kind, _value in edits):
            self._settle_floor()
        self._flush()
        return True

    def _settle_floor(self):
        """Keep the floor under the lowest point of what shows, as the
        session was built with it, after moves and hiding."""
        if self._floor is None:
            return
        index, built, now = self._floor
        lows = [h.lowest() for h in self._held.values()
                if h.visible and h.vertices is not None]
        z = min(lows) if lows else now
        if z != now:
            if index is not None:
                self._due[("set_object_transform", index)] = translation(
                    (0, 0, z - built))
            self._floor = (index, built, z)

    def _flush(self):
        """Send what waits, the camera and live edits, once the session can
        take a reset: when it has handed out an image since the last one
        (Cycles' own Session::ready_to_reset, the rule Blender keeps). Each
        restarts the render and throws away the sample in flight, so sent on
        every mouse move a session never finished one: a 2.6 s orbit showed
        no frame at all. What waits goes as its latest value. A build that
        cannot say is sent everything at once, as before."""
        r = self._renderer
        if r is None or not (self._camera_due or self._due):
            return
        ready = getattr(r, "ready_to_reset", None)
        if self._started and ready is not None and not ready():
            return
        due, self._due = self._due, {}
        for (call, index), value in due.items():
            if call == "set_material":
                r.set_material(index, *(value[k] for k in _MATERIAL_ORDER))
            else:
                getattr(r, call)(index, value)
        if self._camera_due:
            self._send_camera()

    def _collect(self):
        """What shows, as the session will hold it. An object held before
        keeps its triangles when its shape is that one carried (a move, an
        undo of one); anything else is meshed, once per shape (an edit
        replaces an object's shape rather than changing it)."""
        quality = self._mesh or _env_choice(MESH_ENV, MESHES)
        scene = self._scene
        held, meshes = {}, {}
        for obj in scene.visible_objects():
            shape = obj.shape
            if shape is None:
                continue
            h = self._held.get(obj.id)
            tfm = (h.placing(obj) if h is not None and h.quality == quality
                   else None)
            if tfm is not None:
                h.move_to(shape, tfm)
            else:
                known = meshes.get(id(shape)) or self._meshes.get(id(shape))
                if (known is not None and known[0] is shape
                        and known[1] == quality):
                    v, t = known[2], known[3]
                else:
                    v, t = _triangles_of(obj, quality)
                h = _Held(shape, quality, v, t)
            h.material = cycles_material(obj.material,
                                         scene.render_color_of(obj))
            h.visible = True
            held[obj.id] = h
            meshes[id(h.base)] = (h.base, quality, h.vertices, h.triangles)
        self._held, self._meshes = held, meshes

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
        self._size = w, h = self._render_size()
        r = self._sc.Renderer(self.device, w, h)
        self._configure(r)
        floor = _dress(r, setup)
        live = all(hasattr(r, name) for name in _LIVE_CALLS)
        self._due = {}                # all in what goes in below
        # (lo, hi) of what shows, and of everything held, for a floor
        # under a model hidden whole
        shown = [np.full(3, np.inf), np.full(3, -np.inf)]
        held_all = [np.full(3, np.inf), np.full(3, -np.inf)]
        for held in self._held.values():
            held.index = held.shader = None
            # Hidden live and rebuilt for a resize: a build with live edits
            # takes it in hidden, so showing it is one call again.
            if held.vertices is None or not (held.visible or live):
                continue
            world = _carried(held.vertices, held.tfm)
            moved = world is not held.vertices
            held.shader = self._add_material(r, held.material)
            # A build with live edits holds the triangles where they were
            # meshed and is told where they went, so the next move is one
            # call; one without has them put there.
            held.index = r.add_mesh(held.vertices if live else world,
                                    held.triangles, held.shader, smooth=True)
            if live and moved:
                r.set_object_transform(held.index, held.tfm)
            if not held.visible:
                r.set_object_visible(held.index, False)
            for box in ((shown, held_all) if held.visible else (held_all,)):
                box[0] = np.minimum(box[0], world.min(axis=0))
                box[1] = np.maximum(box[1], world.max(axis=0))
        lo, hi = shown if np.isfinite(shown[0]).all() else held_all
        self._floor = None
        if floor is not None and np.isfinite(lo).all():
            index = _add_floor(r, (lo, hi), catcher=floor == "catcher")
            self._floor = (index, float(lo[2]), float(lo[2]))
        self._renderer = r
        self._built_size = (w, h)
        self._started = False
        self._send_camera()

    def _render_size(self) -> tuple[int, int]:
        return render_size(*self._view)

    def _configure(self, r):
        # Denoised once, on the session's last sample (SETTLE_SAMPLES).
        # Cycles' denoiser, once it starts, runs on every update after,
        # and samples come several times slower (the ring at 1574x816 on
        # OptiX: 17 in 2 s against 117). Armed only for the last sample,
        # it costs an orbit nothing and the samples before it about 5%, for
        # the albedo and normal passes it reads. Every move or edit starts
        # the render again, so the view goes back to raw frames while it
        # moves and ends clean once it stops. A build that cannot stop at
        # a sample count could only denoise every update: it stays raw.
        cap = settle_samples(self.device, os.environ.get(DENOISE_ENV))
        if cap is not None and hasattr(r, "set_samples"):
            r.set_samples(cap)
            r.set_denoise(True, cap)
        else:
            r.set_denoise(False, 1)
        # Adaptive sampling stops pixels it judges done, and redraws less
        # often while it works out which: 10 updates in 4 s on OptiX at
        # 1574x816 against 26 with it off, for the same samples. Off for a
        # live view, as Blender's viewport has it; a still keeps it on.
        if hasattr(r, "set_adaptive_sampling"):
            r.set_adaptive_sampling(False)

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
        self._camera_due = False
        eye, target, up, fov_deg = self._camera
        w, h = self._built_size
        self._renderer.set_camera(
            tuple(map(float, eye)), tuple(map(float, target)),
            tuple(map(float, usable_up(eye, target, up))),
            cycles_fov(float(fov_deg), w, h))
        if not self._started:
            self._renderer.start()
            self._started = True


class _Still(CyclesSource):
    """A session for one finished image: the size asked for, as many
    samples as asked, and the denoiser once, on the last of them."""

    def __init__(self, scene, width: int, height: int, *, samples: int,
                 denoise: bool, mesh: str | None = None):
        self.samples = max(1, int(samples))
        self._denoise = bool(denoise)
        super().__init__(scene, width, height, mesh=mesh)

    def _render_size(self) -> tuple[int, int]:
        w, h = self._view
        return max(1, int(w)), max(1, int(h))

    def _configure(self, r):
        if hasattr(r, "set_samples"):
            r.set_samples(self.samples)
        if self._denoise:
            r.set_denoise(True, self.samples)
        else:
            r.set_denoise(False, 1)


def render_still(scene, eye, target, up, fov_deg, width: int, height: int,
                 samples: int = 256, denoise: bool = True,
                 timeout: float | None = None, *, mesh: str | None = None,
                 progress=None) -> np.ndarray:
    """``scene`` rendered from this camera to ``(height, width, 4)`` uint8,
    sRGB with straight alpha, lit and finished like the live view (see
    Setup). Waits for the last of ``samples``, and for the denoiser after it
    when ``denoise``; ``progress(done, samples)`` hears how far it has got
    while it waits. TimeoutError after ``timeout`` seconds, and whatever
    Cycles reports going wrong, with the session closed either way.
    """
    still = _Still(scene, width, height, samples=samples, denoise=denoise,
                   mesh=mesh)
    try:
        n, (w, h) = still.samples, still._size
        still.set_camera(eye, target, up, fov_deg)       # starts it
        r = still._renderer
        end = None if timeout is None else time.monotonic() + float(timeout)
        finished = getattr(r, "is_finished", None)
        while True:
            if finished is not None:
                if finished():                  # raises on a Cycles error
                    break
                done = int(r.samples())
            else:
                # The first binding renders on to its own limit and cannot
                # say when it is done: take the first full frame this deep.
                got = r.frame()
                done = int(got[1]) if got is not None else 0
                if done >= n and got[3].shape[:2] == (h, w):
                    break
            if progress is not None:
                progress(min(done, n), n)
            if end is not None and time.monotonic() > end:
                raise TimeoutError(f"{done} of {n} samples in {timeout:g} s")
            time.sleep(0.02)
        got = r.frame()
        if got is None:
            raise RuntimeError("Cycles finished without an image")
        if progress is not None:
            progress(n, n)
        return np.ascontiguousarray(got[3], np.uint8)
    finally:
        still.close()
