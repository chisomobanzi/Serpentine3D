"""The Cycles frame source behind the Raytraced display mode.

Most of this runs against a stand-in for the compiled module, so CI (which
has no Cycles build) still checks the rules: which device, what size to
render at, which sky, when to rebuild. The last test drives the real CPU
build when there is one and skips otherwise.
"""
from __future__ import annotations

import math
import os
import time

import numpy as np
import pytest

from serpentine3d import raytrace
from serpentine3d.core import geometry as g
from serpentine3d.core.scene import Scene
from serpentine3d.raytrace import cycles

# -- pure rules ---------------------------------------------------------------

def test_device_prefers_optix_then_cuda_then_cpu(monkeypatch):
    monkeypatch.delenv(cycles.DEVICE_ENV, raising=False)
    cpu = "CPU: AMD Ryzen 9 8940HX"
    cuda = "CUDA: NVIDIA GeForce RTX 5070 Laptop GPU"
    optix = "OPTIX: NVIDIA GeForce RTX 5070 Laptop GPU"
    assert cycles.choose_device([cpu, cuda, optix]) == "OPTIX"
    assert cycles.choose_device([cpu, cuda]) == "CUDA"
    assert cycles.choose_device([cpu]) == "CPU"
    assert cycles.choose_device([]) == "CPU"


def test_device_override_from_the_environment(monkeypatch):
    listing = ["CPU: x", "OPTIX: y"]
    monkeypatch.setenv(cycles.DEVICE_ENV, "cpu")
    assert cycles.choose_device(listing) == "CPU"
    # asking for a device the machine lacks lands where the binding would
    monkeypatch.setenv(cycles.DEVICE_ENV, "CUDA")
    assert cycles.choose_device(listing) == "CPU"


def test_render_size_halves_a_big_viewport(monkeypatch):
    monkeypatch.delenv(cycles.SCALE_ENV, raising=False)
    assert cycles.render_size(1280, 720) == (1280, 720)
    assert cycles.render_size(800, 1200) == (800, 1200)
    assert cycles.render_size(1281, 720) == (640, 360)
    assert cycles.render_size(1920, 1080) == (960, 540)
    assert cycles.render_size(2560, 1440) == (1280, 720)
    # a pane not laid out yet still gets a frame to render into
    assert cycles.render_size(0, 0) == (1, 1)


@pytest.fixture
def no_build_sky(monkeypatch):
    """No Cycles build to bring a sky of its own, whatever is installed."""
    monkeypatch.setattr(raytrace, "cycles_dir", lambda: None)


def _build_with_sky(tmp_path, monkeypatch, sky="sky/studio.exr"):
    """A Cycles build whose serpcycles.json names ``sky``, loaded."""
    prefix = tmp_path / "build"
    (prefix / "sky").mkdir(parents=True)
    (prefix / "sky" / "studio.exr").write_bytes(b"")
    (prefix / "serpcycles.json").write_text(
        '{"name": "serpcycles", "sky": "%s"}' % sky, encoding="utf-8")
    monkeypatch.setattr(raytrace, "cycles_dir", lambda: str(prefix))
    return prefix


def test_hdri_from_the_environment_first(monkeypatch, tmp_path, no_build_sky):
    sky = tmp_path / "sky.exr"
    sky.write_bytes(b"")
    monkeypatch.setenv(cycles.HDRI_ENV, str(sky))
    monkeypatch.setattr(cycles, "HDRI_GLOB", str(tmp_path / "none" / "*.exr"))
    assert cycles.choose_hdri() == str(sky)


def test_hdri_falls_back_to_blenders_courtyard(monkeypatch, tmp_path,
                                               no_build_sky):
    monkeypatch.delenv(cycles.HDRI_ENV, raising=False)
    for version in ("5.3", "5.2"):
        world = tmp_path / version / "world"
        world.mkdir(parents=True)
        (world / "courtyard.exr").write_bytes(b"")
    monkeypatch.setattr(cycles, "HDRI_GLOB",
                        str(tmp_path / "*" / "world" / "courtyard.exr"))
    assert cycles.choose_hdri() == str(tmp_path / "5.2" / "world"
                                       / "courtyard.exr")


def test_no_hdri_anywhere(monkeypatch, tmp_path, no_build_sky):
    monkeypatch.delenv(cycles.HDRI_ENV, raising=False)
    monkeypatch.setattr(cycles, "HDRI_GLOB", str(tmp_path / "*.exr"))
    assert cycles.choose_hdri() is None


def test_the_downloads_own_sky_comes_before_blenders(monkeypatch, tmp_path):
    monkeypatch.delenv(cycles.HDRI_ENV, raising=False)
    (tmp_path / "courtyard.exr").write_bytes(b"")
    monkeypatch.setattr(cycles, "HDRI_GLOB", str(tmp_path / "*.exr"))
    prefix = _build_with_sky(tmp_path, monkeypatch)
    assert cycles.choose_hdri() == str(prefix / "sky" / "studio.exr")


def test_a_sky_the_environment_names_but_is_not_there_is_passed_over(
        monkeypatch, tmp_path, capsys):
    """A missing file would render magenta: Cycles' colour for an image
    it could not load."""
    monkeypatch.setenv(cycles.HDRI_ENV, str(tmp_path / "gone.exr"))
    monkeypatch.setattr(cycles, "HDRI_GLOB", str(tmp_path / "none" / "*"))
    prefix = _build_with_sky(tmp_path, monkeypatch)
    assert cycles.choose_hdri() == str(prefix / "sky" / "studio.exr")
    assert "gone.exr" in capsys.readouterr().err


@pytest.mark.parametrize("named", ["../outside.exr", "/etc/passwd",
                                   "sky/missing.exr", ""])
def test_a_sky_the_build_cannot_have_is_not_used(monkeypatch, tmp_path,
                                                named):
    monkeypatch.delenv(cycles.HDRI_ENV, raising=False)
    monkeypatch.setattr(cycles, "HDRI_GLOB", str(tmp_path / "none" / "*"))
    (tmp_path / "outside.exr").write_bytes(b"")
    _build_with_sky(tmp_path, monkeypatch, sky=named)
    assert cycles.choose_hdri() is None


def test_the_downloads_sky_lights_as_the_launch_video_did(monkeypatch,
                                                          tmp_path):
    """Turned so the key light falls from the left, at 0.7 so the gold
    keeps its colour under AgX; the variables still win."""
    for name in SETUP_ENVS:
        monkeypatch.delenv(getattr(cycles, name), raising=False)
    monkeypatch.setattr(cycles, "HDRI_GLOB", str(tmp_path / "none" / "*"))
    prefix = _build_with_sky(tmp_path, monkeypatch)
    setup = cycles.choose_setup()
    assert setup.hdri == str(prefix / "sky" / "studio.exr")
    assert (setup.rotation, setup.strength) == (90.0, 0.7)
    monkeypatch.setenv(cycles.HDRI_ROTATION_ENV, "0")
    monkeypatch.setenv(cycles.HDRI_STRENGTH_ENV, "1.5")
    setup = cycles.choose_setup()
    assert (setup.rotation, setup.strength) == (0.0, 1.5)


def test_another_sky_keeps_the_plain_turn_and_strength(monkeypatch,
                                                       tmp_path):
    for name in SETUP_ENVS:
        monkeypatch.delenv(getattr(cycles, name), raising=False)
    _build_with_sky(tmp_path, monkeypatch)
    mine = tmp_path / "mine.exr"
    mine.write_bytes(b"")
    monkeypatch.setenv(cycles.HDRI_ENV, str(mine))
    setup = cycles.choose_setup()
    assert (setup.hdri, setup.rotation, setup.strength) == (
        str(mine), 0.0, 1.0)


def test_fov_stays_vertical_in_a_tall_frame():
    # Cycles fits the field of view to the longer side; ours is vertical
    assert cycles.cycles_fov(45.0, 320, 180) == pytest.approx(45.0)
    assert cycles.cycles_fov(45.0, 180, 180) == pytest.approx(45.0)
    tall = cycles.cycles_fov(45.0, 180, 360)
    assert math.tan(math.radians(tall) / 2) == pytest.approx(
        math.tan(math.radians(45.0) / 2) * 0.5)


def test_up_along_the_view_is_replaced():
    # straight down with Z up: +Y goes up the frame, as in a plan view
    assert cycles.usable_up((0, 0, 10), (0, 0, 0), (0, 0, 1)) == \
        pytest.approx((0, 1, 0))
    assert cycles.usable_up((0, 0, -10), (0, 0, 0), (0, 0, 1)) == \
        pytest.approx((0, 1, 0))
    up = cycles.usable_up((0, 10, 0), (0, 0, 0), (0, -1, 0))
    assert abs(up[1]) < 1e-9 and np.linalg.norm(up) == pytest.approx(1.0)
    assert cycles.usable_up((10, 0, 0), (0, 0, 0), (0, 0, 1)) == (0, 0, 1)


# -- the source's bookkeeping, on a stand-in for the compiled module ----------

class FakeRenderer:
    def __init__(self, device, width, height):
        self.device, self.size = device, (width, height)
        self.materials, self.meshes = [], []
        self.camera = self.denoise = self.environment = None
        self.started = self.closed = False
        self.rendered = 0

    def set_denoise(self, on=True, start_sample=1):
        self.denoise = (on, start_sample)

    def set_environment(self, path, strength=1.0):
        self.environment = path

    def add_material(self, color, metallic=0.0, roughness=0.5,
                     transmission=0.0, ior=1.5):
        self.materials.append((tuple(color), metallic, roughness,
                               transmission, ior))
        return len(self.materials) - 1

    def add_mesh(self, vertices, triangles, material, smooth=True):
        assert vertices.dtype == np.float32 and triangles.dtype == np.int32
        self.meshes.append((vertices, triangles, material, smooth))

    def set_camera(self, eye, target, up, fov_deg):
        self.camera = (tuple(eye), tuple(target), tuple(up), fov_deg)

    def start(self):
        assert self.camera is not None, "started before any camera"
        self.started = True

    def render(self):
        """Test hook: Cycles finished another pass."""
        self.rendered += 1

    def frame(self):
        if not self.rendered:
            return None
        w, h = self.size
        return (self.rendered, self.rendered * 4, 12.0,
                np.full((h, w, 4), self.rendered, np.uint8))

    def close(self):
        self.closed = True


class NewFakeRenderer(FakeRenderer):
    """The binding as it grew: materials with dispersion and a coat, a sky
    that turns, a plain-colour world, a look, a transparent background,
    and a floor that only catches shadows."""

    def __init__(self, device, width, height):
        super().__init__(device, width, height)
        self.look = "standard"
        self.transparent = False
        self.world_color = None
        self.catchers = []                  # mesh indices
        self.adaptive = None                # None: Cycles' own default, on

    def add_material(self, color, metallic=0.0, roughness=0.5,
                     transmission=0.0, ior=1.5, dispersion=0.0, coat=0.0):
        self.materials.append((tuple(color), metallic, roughness,
                               transmission, ior, dispersion, coat))
        return len(self.materials) - 1

    def add_mesh(self, vertices, triangles, material, smooth=True,
                 shadow_catcher=False):
        super().add_mesh(vertices, triangles, material, smooth)
        if shadow_catcher:
            self.catchers.append(len(self.meshes) - 1)
        return len(self.meshes) - 1

    def set_environment(self, path, strength=1.0, rotation_deg=0.0):
        self.environment = (path, strength, rotation_deg)

    def set_environment_color(self, color, strength=1.0):
        self.world_color = (tuple(color), strength)

    def set_transparent_background(self, on):
        self.transparent = bool(on)

    def set_view_transform(self, name):
        assert name in ("standard", "agx")
        self.look = name

    def set_adaptive_sampling(self, on):
        self.adaptive = bool(on)

    # live edits: each would reset the session
    def set_object_transform(self, index, matrix):
        m = np.array(matrix, float)
        assert m.shape == (4, 4) and 0 <= index < len(self.meshes)
        self.live.append(("transform", index, m))

    def set_material(self, index, color, metallic, roughness, transmission,
                     ior, dispersion, coat):
        assert 0 <= index < len(self.materials)
        self.live.append(("material", index, (tuple(color), metallic,
                                              roughness, transmission, ior,
                                              dispersion, coat)))

    def set_object_visible(self, index, on):
        assert 0 <= index < len(self.meshes)
        self.live.append(("visible", index, bool(on)))

    @property
    def live(self):
        return self.__dict__.setdefault("_live", [])


class ReadyFakeRenderer(NewFakeRenderer):
    """One that says whether a reset now would throw away a sample it has
    not shown yet (Cycles' Session::ready_to_reset)."""

    def __init__(self, device, width, height):
        super().__init__(device, width, height)
        self.ready = True
        self.cameras = []

    def ready_to_reset(self):
        return self.ready

    def set_camera(self, eye, target, up, fov_deg):
        super().set_camera(eye, target, up, fov_deg)
        self.cameras.append(self.camera)


class StillFakeRenderer(NewFakeRenderer):
    """One that renders a still: takes a number of samples, says how many
    are in, and finishes on its own a few polls after it starts."""
    polls_to_finish = 3

    def __init__(self, device, width, height):
        super().__init__(device, width, height)
        self.samples_set = None
        self.polls = 0

    def set_samples(self, n):
        self.samples_set = n

    def samples(self):
        return min(self.polls * 10, self.samples_set or 0)

    def is_finished(self):
        assert self.started, "waited on a render that never started"
        self.polls += 1
        self.rendered = self.polls
        return self.polls >= self.polls_to_finish


class SlowStillFakeRenderer(StillFakeRenderer):
    polls_to_finish = 10 ** 9


class BrokenStillFakeRenderer(StillFakeRenderer):
    def is_finished(self):
        raise RuntimeError("Cycles: out of device memory")


class OldAutoFakeRenderer(FakeRenderer):
    """The first binding: no sample count to set or ask, and a frame that
    says how many samples it holds (four more each time it is asked)."""

    def frame(self):
        if self.started:
            self.rendered += 1
        return super().frame()


class FakeModule:
    def __init__(self, listing=("CPU: fake",), renderer=FakeRenderer):
        self.listing = list(listing)
        self.renderers = []
        self.renderer = renderer

    def devices(self):
        return self.listing

    def Renderer(self, device, width, height):
        r = self.renderer(device, width, height)
        self.renderers.append(r)
        return r


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


SETUP_ENVS = ("HDRI_ENV", "HDRI_STRENGTH_ENV", "HDRI_ROTATION_ENV",
              "LOOK_ENV", "BACKDROP_ENV", "SCALE_ENV", "MESH_ENV")


@pytest.fixture
def fake(monkeypatch, tmp_path):
    mod = FakeModule()
    clock = Clock()
    monkeypatch.setattr(cycles, "_load_module", lambda prefix: mod)
    monkeypatch.setattr(cycles, "_clock", clock)
    # no installed build may lend these tests its sky
    monkeypatch.setattr(raytrace, "cycles_dir", lambda: None)
    monkeypatch.delenv(cycles.DEVICE_ENV, raising=False)
    monkeypatch.delenv(cycles.DENOISE_ENV, raising=False)
    for name in SETUP_ENVS:
        monkeypatch.delenv(getattr(cycles, name), raising=False)
    monkeypatch.setattr(cycles, "HDRI_GLOB", str(tmp_path / "*.exr"))
    return mod, clock


def _box_scene(*corners):
    scene = Scene()
    for c in corners or ((0, 0, 0),):
        scene.add(g.make_box(c, 1, 1, 1), name="Box")
    return scene


CAM = ((5.0, -5.0, 4.0), (0.5, 0.5, 0.5), (0.0, 0.0, 1.0), 45.0)


def test_scene_goes_in_once_and_waits_for_a_camera(fake):
    mod, _ = fake
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    r, = mod.renderers
    assert r.size == (320, 180) and r.device == "CPU"
    assert r.denoise == (False, 1)
    assert r.environment is None       # no sky to be had in this test
    # the box and a floor under it
    assert len(r.meshes) == 2
    floor = r.meshes[-1][0]
    assert floor[:, 2].max() == pytest.approx(0.0)
    assert not r.started and src.frame() is None
    src.set_camera(*CAM)
    assert r.started and r.camera == CAM
    src.close()


class CappedFakeRenderer(NewFakeRenderer):
    """The binding since it could stop at a sample count (set_samples)."""

    def __init__(self, device, width, height):
        super().__init__(device, width, height)
        self.samples_set = None             # None: the binding's own 1024

    def set_samples(self, n):
        assert n >= 1
        self.samples_set = n


def test_a_build_that_cannot_stop_renders_raw(fake, monkeypatch, tmp_path):
    """Without set_samples the denoiser could only run on every update
    from some sample on, which makes samples come several times slower:
    such a build renders raw, as it always did."""
    mod, _ = fake
    mod.listing = ["CPU: x", "OPTIX: y"]
    sky = tmp_path / "sky.exr"
    sky.write_bytes(b"")
    monkeypatch.setenv(cycles.HDRI_ENV, str(sky))
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    r, = mod.renderers
    assert r.device == "OPTIX" and r.denoise == (False, 1)
    assert r.environment == str(sky)
    src.close()


@pytest.mark.parametrize("device, samples", [
    ("OPTIX", cycles.SETTLE_SAMPLES), ("CUDA", cycles.SETTLE_SAMPLES),
    ("CPU", cycles.CPU_SETTLE_SAMPLES)])
def test_a_live_view_ends_on_one_denoised_frame(fake, device, samples):
    """The session stops at a sample count and denoises once, on the last
    sample: frames before it are raw, so an orbit and holding still sample
    as fast as before, and a view held still ends clean."""
    mod, _ = fake
    mod.listing = ["CPU: x", f"{device}: y"]
    mod.renderer = CappedFakeRenderer
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    r, = mod.renderers
    assert r.device == device
    assert r.samples_set == samples and r.denoise == (True, samples)
    src.close()


def test_the_cpu_stops_sooner_than_a_gpu():
    # its denoiser runs on the CPU too, and its samples come far slower
    assert 1 <= cycles.CPU_SETTLE_SAMPLES < cycles.SETTLE_SAMPLES


@pytest.mark.parametrize("value, want", [
    ("64", 64), (" 16 ", 16), ("1", 1), ("-3", 1),
    ("", cycles.SETTLE_SAMPLES), ("on", cycles.SETTLE_SAMPLES),
    ("nonsense", cycles.SETTLE_SAMPLES)])
def test_the_environment_says_where_the_view_settles(fake, monkeypatch,
                                                     value, want):
    """A number is the sample a live view denoises at and stops on, for
    any device; anything else that is not "off" leaves the default."""
    mod, _ = fake
    mod.listing = ["CPU: x", "OPTIX: y"]
    mod.renderer = CappedFakeRenderer
    monkeypatch.setenv(cycles.DENOISE_ENV, value)
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    r, = mod.renderers
    assert r.samples_set == want and r.denoise == (True, want)
    src.close()


@pytest.mark.parametrize("value", ["off", "0", "no", "false", " OFF "])
def test_denoising_off_renders_raw_as_far_as_cycles_goes(fake, monkeypatch,
                                                         value):
    """Off is the live view as it was: raw frames, refining to the
    binding's own limit, with no cap that would leave it grainy."""
    mod, _ = fake
    mod.listing = ["CPU: x", "OPTIX: y"]
    mod.renderer = CappedFakeRenderer
    monkeypatch.setenv(cycles.DENOISE_ENV, value)
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    r, = mod.renderers
    assert r.samples_set is None and r.denoise == (False, 1)
    src.close()


def test_a_rebuilt_session_settles_the_same_way(fake):
    mod, clock = fake
    mod.listing = ["CPU: x", "OPTIX: y"]
    mod.renderer = CappedFakeRenderer
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    src.set_camera(*CAM)
    src.resize(640, 360)
    clock.t += cycles.REBUILD_QUIET_S
    src.frame()
    old, new = mod.renderers
    assert old.closed and new.size == (640, 360)
    assert new.samples_set == cycles.SETTLE_SAMPLES
    assert new.denoise == (True, cycles.SETTLE_SAMPLES)
    src.close()


def test_hidden_objects_stay_out_of_the_render(fake):
    mod, _ = fake
    scene = _box_scene((0, 0, 0), (3, 0, 0))
    scene.update(scene.all()[1].id, visible=False)
    src = cycles.CyclesSource(scene, 320, 180)
    assert len(mod.renderers[0].meshes) == 2   # one box and the floor
    src.close()


def test_material_colour_and_glass(fake):
    mod, _ = fake
    scene = _box_scene((0, 0, 0), (3, 0, 0))
    a, b = scene.all()
    scene.update(a.id, material={"color": (0.9, 0.1, 0.1), "metallic": 1.0,
                                 "roughness": 0.2})
    scene.update(b.id, material={"opacity": 0.5, "metallic": 1.0})
    src = cycles.CyclesSource(scene, 320, 180)
    mats = mod.renderers[0].materials
    assert mats[0] == ((0.9, 0.1, 0.1), 1.0, 0.2, 0.0, 1.5)
    # see-through renders as glass, never metal
    assert mats[1][1] == 0.0 and mats[1][3] == 1.0
    src.close()


def test_a_preset_reaches_a_build_that_takes_every_key(fake):
    from serpentine3d.core.materials import PRESETS
    mod, _ = fake
    mod.renderer = NewFakeRenderer
    scene = _box_scene((0, 0, 0), (3, 0, 0))
    a, b = scene.all()
    scene.update(a.id, material=dict(PRESETS["Diamond"]))
    scene.update(b.id, material=dict(PRESETS["Ceramic"]))
    src = cycles.CyclesSource(scene, 320, 180)
    diamond, ceramic = mod.renderers[0].materials[:2]
    assert diamond == ((1.0, 1.0, 1.0), 0.0, 0.0, 1.0, 2.42,
                       PRESETS["Diamond"]["dispersion"], 0.0)
    assert ceramic[6] == PRESETS["Ceramic"]["coat"]
    src.close()


def test_an_older_build_gets_the_keys_it_knows(fake):
    """One from before dispersion and coat still renders the preset, as
    glass bending light by the gem's own index."""
    from serpentine3d.core.materials import PRESETS
    mod, _ = fake
    scene = _box_scene()
    scene.update(scene.all()[0].id, material=dict(PRESETS["Sapphire"]))
    src = cycles.CyclesSource(scene, 320, 180)
    assert mod.renderers[0].materials[0] == (
        PRESETS["Sapphire"]["color"], 0.0, 0.0, 1.0, 1.77)
    src.close()


# -- how a session looks ------------------------------------------------------

def test_the_setup_defaults(fake):
    setup = cycles.choose_setup()
    assert setup == cycles.Setup(hdri=None, strength=1.0, rotation=0.0,
                                 look="agx", backdrop="catcher")


def test_the_setup_comes_from_the_environment(fake, monkeypatch, tmp_path):
    sky = tmp_path / "studio.exr"
    sky.write_bytes(b"")
    monkeypatch.setenv(cycles.HDRI_ENV, str(sky))
    monkeypatch.setenv(cycles.HDRI_STRENGTH_ENV, "2.5")
    monkeypatch.setenv(cycles.HDRI_ROTATION_ENV, "-90")
    monkeypatch.setenv(cycles.LOOK_ENV, "Standard")
    monkeypatch.setenv(cycles.BACKDROP_ENV, "floor")
    assert cycles.choose_setup() == cycles.Setup(
        hdri=str(sky), strength=2.5, rotation=-90.0, look="standard",
        backdrop="floor")


def test_a_setting_it_cannot_read_keeps_its_default(fake, monkeypatch):
    monkeypatch.setenv(cycles.HDRI_STRENGTH_ENV, "bright")
    monkeypatch.setenv(cycles.HDRI_ROTATION_ENV, "nan")
    monkeypatch.setenv(cycles.LOOK_ENV, "filmic")
    monkeypatch.setenv(cycles.BACKDROP_ENV, "studio")
    assert cycles.choose_setup() == cycles.Setup()
    monkeypatch.setenv(cycles.HDRI_STRENGTH_ENV, "-3")    # no negative light
    assert cycles.choose_setup().strength == 0.0


def test_scale_sets_the_render_size_against_the_pane(fake, monkeypatch):
    for value in ("", "auto", "zero", "0", "-2"):
        monkeypatch.setenv(cycles.SCALE_ENV, value)
        assert cycles.render_size(1920, 1080) == (960, 540), value
        assert cycles.render_size(800, 600) == (800, 600), value
    monkeypatch.setenv(cycles.SCALE_ENV, "1")
    assert cycles.render_size(1920, 1080) == (1920, 1080)
    monkeypatch.setenv(cycles.SCALE_ENV, "2")       # a 2x screen's pixels
    assert cycles.render_size(1920, 1080) == (3840, 2160)
    monkeypatch.setenv(cycles.SCALE_ENV, "0.5")
    assert cycles.render_size(800, 600) == (400, 300)
    monkeypatch.setenv(cycles.SCALE_ENV, "0.001")
    assert cycles.render_size(300, 200) == (1, 1)


def test_by_default_the_pane_shows_through_and_the_floor_catches(fake):
    """A new build renders the background clear, so the model sits in the
    pane's own gradient as in every other mode, with its shadow on a floor
    that shows nothing else."""
    mod, _ = fake
    mod.renderer = NewFakeRenderer
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    r = mod.renderers[0]
    assert r.transparent and r.look == "agx"
    assert len(r.meshes) == 2 and r.catchers == [1]
    # no sky found: an even grey lights it instead of a black world
    assert r.world_color == (cycles.NO_SKY_GREY, 1.0)
    src.close()


def test_the_live_view_samples_every_pixel_alike(fake):
    """Adaptive sampling stops pixels it judges done and redraws less often
    while it works out which: 10 updates in 4 s on OptiX against 26 with it
    off. The live view turns it off, as Blender's viewport does; a still
    keeps Cycles' default."""
    mod, _ = fake
    mod.renderer = StillFakeRenderer
    cycles.CyclesSource(_box_scene(), 320, 180).close()
    assert mod.renderers[0].adaptive is False
    cycles.render_still(_box_scene(), width=64, height=48, samples=8,
                        **STILL)
    assert mod.renderers[1].adaptive is None


def test_the_sky_turns_and_brightens_as_asked(fake, monkeypatch, tmp_path):
    mod, _ = fake
    mod.renderer = NewFakeRenderer
    sky = tmp_path / "studio.exr"
    sky.write_bytes(b"")
    monkeypatch.setenv(cycles.HDRI_ENV, str(sky))
    monkeypatch.setenv(cycles.HDRI_STRENGTH_ENV, "0.5")
    monkeypatch.setenv(cycles.HDRI_ROTATION_ENV, "45")
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    r = mod.renderers[0]
    assert r.environment == (str(sky), 0.5, 45.0)
    assert r.world_color is None
    src.close()


def test_a_floor_backdrop_is_seen_and_none_has_no_floor(fake, monkeypatch):
    mod, _ = fake
    mod.renderer = NewFakeRenderer
    monkeypatch.setenv(cycles.BACKDROP_ENV, "floor")
    cycles.CyclesSource(_box_scene(), 320, 180).close()
    r = mod.renderers[-1]
    assert not r.transparent
    assert len(r.meshes) == 2 and r.catchers == []
    monkeypatch.setenv(cycles.BACKDROP_ENV, "none")
    cycles.CyclesSource(_box_scene(), 320, 180).close()
    r = mod.renderers[-1]
    assert r.transparent and len(r.meshes) == 1


def test_an_older_build_keeps_its_sky_and_a_floor_you_can_see(fake,
                                                              monkeypatch,
                                                              tmp_path):
    """It has no clear background for a catcher to stand on."""
    mod, _ = fake
    sky = tmp_path / "studio.exr"
    sky.write_bytes(b"")
    monkeypatch.setenv(cycles.HDRI_ENV, str(sky))
    monkeypatch.setenv(cycles.HDRI_ROTATION_ENV, "30")
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    r = mod.renderers[0]
    assert r.environment == str(sky) and len(r.meshes) == 2
    src.close()


def test_a_rebuild_reads_the_settings_again(fake, monkeypatch):
    mod, clock = fake
    mod.renderer = NewFakeRenderer
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    src.set_camera(*CAM)
    monkeypatch.setenv(cycles.LOOK_ENV, "standard")
    monkeypatch.setenv(cycles.SCALE_ENV, "2")
    src.resize(320, 180)            # the same pane, twice the pixels now
    clock.t += cycles.REBUILD_QUIET_S
    src.frame()
    assert len(mod.renderers) == 2
    r = mod.renderers[1]
    assert r.look == "standard" and r.size == (640, 360)
    src.close()


# -- following edits live ----------------------------------------------------

def _live(fake, *corners):
    """A started source over boxes on the new binding, with tessellation
    refused from here on: nothing a move does may mesh again."""
    mod, _clock = fake
    mod.renderer = NewFakeRenderer
    scene = _box_scene(*corners)
    src = cycles.CyclesSource(scene, 320, 180)
    src.set_camera(*CAM)
    return mod.renderers[0], scene, src


@pytest.fixture
def no_meshing(monkeypatch):
    from serpentine3d.core import scene as scene_mod

    def refuse(*a, **k):
        raise AssertionError("meshed again")
    def arm():
        monkeypatch.setattr(cycles, "tessellate", refuse)
        monkeypatch.setattr(scene_mod, "tessellate", refuse)
    return arm


def _settle(src, clock):
    """Wait out the quiet a rebuild waits for, and poll."""
    clock.t += cycles.REBUILD_QUIET_S
    src.frame()


def _move(scene, obj_id, matrix, base=None):
    from serpentine3d.utils import math3d  # noqa: F401
    obj = scene.get(obj_id)
    base = obj.shape if base is None else base
    return scene.replace_shape(obj_id, g.apply_matrix(base, matrix),
                               moved=(base, matrix))


def _transforms(r, index=0):
    return [m for kind, i, m in r.live if kind == "transform" and i == index]


def test_a_move_sends_one_transform_and_no_rebuild(fake, no_meshing):
    from serpentine3d.utils.math3d import translation
    mod, clock = fake
    r, scene, src = _live(fake, (0, 0, 0), (3, 0, 0))
    box = scene.all()[0]
    no_meshing()
    _move(scene, box.id, translation((2, 1, 0)))
    src.scene_changed(scene)
    assert [(k, i) for k, i, _m in r.live] == [("transform", 0)]
    assert np.allclose(_transforms(r)[0], translation((2, 1, 0)))
    _settle(src, clock)
    assert len(mod.renderers) == 1, "rebuilt for a move"
    src.close()


def test_every_step_of_a_drag_is_from_where_it_began(fake, no_meshing):
    """The gumball sends each step as the whole drag so far, applied to
    the shape the drag began on."""
    from serpentine3d.utils.math3d import rotation, translation
    mod, clock = fake
    r, scene, src = _live(fake)
    box = scene.all()[0]
    start = box.shape
    no_meshing()
    for x in (0.5, 1.0, 1.5):
        _move(scene, box.id, translation((x, 0, 0)), base=start)
        src.scene_changed(scene)
    assert [m[0, 3] for m in _transforms(r)] == [0.5, 1.0, 1.5]
    # a second drag goes on from where the first left it
    after = scene.get(box.id).shape
    turn = rotation((0, 0, 0), (0, 0, 1), 90)
    _move(scene, box.id, turn, base=after)
    src.scene_changed(scene)
    assert np.allclose(_transforms(r)[-1], turn @ translation((1.5, 0, 0)))
    _settle(src, clock)
    assert len(mod.renderers) == 1
    src.close()


def test_an_undo_finds_the_shape_it_had(fake, no_meshing):
    from serpentine3d.core.history import History
    from serpentine3d.utils.math3d import translation
    mod, clock = fake
    r, scene, src = _live(fake)
    history = History(scene)
    box = scene.all()[0]
    no_meshing()
    history.checkpoint("move")
    _move(scene, box.id, translation((4, 0, 0)))
    src.scene_changed(scene)
    history.undo()                          # the shape it began with
    src.scene_changed(scene)
    history.redo()                          # and the one it was moved to
    src.scene_changed(scene)
    moves = _transforms(r)
    assert len(moves) == 3
    assert np.allclose(moves[1], np.eye(4))
    assert np.allclose(moves[2], translation((4, 0, 0)))
    _settle(src, clock)
    assert len(mod.renderers) == 1
    src.close()


def test_a_material_change_sends_the_material_alone(fake, no_meshing):
    from serpentine3d.core.materials import PRESETS, cycles_material
    mod, clock = fake
    r, scene, src = _live(fake, (0, 0, 0), (3, 0, 0))
    second = scene.all()[1]
    no_meshing()
    scene.update(second.id, material=dict(PRESETS["Gold"]))
    src.scene_changed(scene)
    gold = cycles_material(PRESETS["Gold"], PRESETS["Gold"]["color"])
    assert r.live == [("material", 1, tuple(gold.values()))]
    scene.update(second.id, material=dict(PRESETS["Gold"]))   # the same
    src.scene_changed(scene)
    assert len(r.live) == 1
    _settle(src, clock)
    assert len(mod.renderers) == 1
    src.close()


def test_hiding_and_showing_send_visibility(fake, no_meshing):
    mod, clock = fake
    r, scene, src = _live(fake, (0, 0, 0), (3, 0, 0))
    second = scene.all()[1]
    no_meshing()
    scene.update(second.id, visible=False)
    src.scene_changed(scene)
    scene.update(second.id, visible=True)
    src.scene_changed(scene)
    assert r.live == [("visible", 1, False), ("visible", 1, True)]
    _settle(src, clock)
    assert len(mod.renderers) == 1
    src.close()


@pytest.mark.parametrize("edit", ["reshape", "fillet", "add", "remove",
                                  "show a hidden one"])
def test_anything_else_rebuilds_once_it_settles(fake, edit):
    mod, clock = fake
    mod.renderer = NewFakeRenderer
    scene = _box_scene((0, 0, 0), (3, 0, 0))
    first, second = scene.all()
    if edit == "show a hidden one":
        scene.update(second.id, visible=False)
    src = cycles.CyclesSource(scene, 320, 180)
    src.set_camera(*CAM)
    if edit == "reshape":
        scene.replace_shape(first.id, g.make_box((0, 0, 0), 2, 1, 1))
    elif edit == "fillet":
        scene.replace_shape(first.id, g.fillet_edges(first.shape, 0.2))
    elif edit == "add":
        scene.add(g.make_box((6, 0, 0), 1, 1, 1))
    elif edit == "remove":
        scene.remove(second.id)
    else:
        scene.update(second.id, visible=True)
    src.scene_changed(scene)
    assert mod.renderers[0].live == []
    assert len(mod.renderers) == 1, "rebuilt before it settled"
    _settle(src, clock)
    assert len(mod.renderers) == 2
    src.close()


def test_an_older_build_rebuilds_but_meshes_nothing_again(fake, no_meshing):
    """Without live edits a move still rebuilds the session, from the
    triangles it held, carried to where the object went."""
    from serpentine3d.utils.math3d import translation
    mod, clock = fake
    scene = _box_scene()
    box = scene.all()[0]
    src = cycles.CyclesSource(scene, 320, 180)
    src.set_camera(*CAM)
    before = mod.renderers[0].meshes[0][0].copy()
    no_meshing()
    _move(scene, box.id, translation((0, 5, 0)))
    src.scene_changed(scene)
    assert len(mod.renderers) == 1
    _settle(src, clock)
    assert len(mod.renderers) == 2
    moved = mod.renderers[1].meshes[0][0]
    assert np.allclose(moved, before + (0, 5, 0), atol=1e-5)
    src.close()


def test_a_rebuild_after_moves_keeps_them(fake, no_meshing):
    """A resize builds the session again: the moved object goes in as
    the triangles it had and the transform it was last sent."""
    from serpentine3d.utils.math3d import translation
    mod, clock = fake
    r, scene, src = _live(fake)
    box = scene.all()[0]
    no_meshing()
    _move(scene, box.id, translation((0, 0, 2)))
    src.scene_changed(scene)
    src.resize(400, 300)
    _settle(src, clock)
    assert len(mod.renderers) == 2
    again = mod.renderers[1]
    assert np.allclose(again.meshes[0][0], r.meshes[0][0])
    assert np.allclose(_transforms(again)[0], translation((0, 0, 2)))
    src.close()


def test_a_resize_after_hiding_keeps_it_hidden(fake, no_meshing):
    """A resize builds the session again from what it holds, which still
    has the object hidden live: it must not come back."""
    mod, clock = fake
    _r, scene, src = _live(fake, (0, 0, 0), (3, 0, 5))
    second = scene.all()[1]
    no_meshing()
    scene.update(second.id, visible=False)
    src.scene_changed(scene)
    src.resize(400, 300)
    _settle(src, clock)
    again = mod.renderers[1]
    hidden = [i for kind, i, on in again.live
              if kind == "visible" and not on]
    assert len(again.meshes) == 3 and hidden == [1]
    # and showing it again is still a live edit
    scene.update(second.id, visible=True)
    src.scene_changed(scene)
    assert again.live[-1] == ("visible", 1, True)
    src.close()


def test_the_floor_stays_under_the_lowest_point(fake, no_meshing):
    """Lift the whole model and its floor comes with it; lift one of two
    and the floor stays under the other."""
    from serpentine3d.utils.math3d import translation
    mod, clock = fake
    r, scene, src = _live(fake, (0, 0, 0), (3, 0, 0))
    first, second = scene.all()
    floor = len(r.meshes) - 1
    no_meshing()
    _move(scene, first.id, translation((0, 0, 2)))
    src.scene_changed(scene)
    assert _transforms(r, floor) == []
    _move(scene, second.id, translation((0, 0, 1)))
    src.scene_changed(scene)
    assert np.allclose(_transforms(r, floor)[-1], translation((0, 0, 1)))
    _move(scene, second.id, translation((0, 0, -4)))
    src.scene_changed(scene)
    assert np.allclose(_transforms(r, floor)[-1], translation((0, 0, -3)))
    _settle(src, clock)
    assert len(mod.renderers) == 1
    src.close()


# -- resets wait for the session ----------------------------------------------

def test_a_camera_waits_until_the_session_has_shown_something(fake):
    """Every orbit step resets the session, and a reset throws away the
    sample in flight: at 60 a second a 2.6 s orbit showed no frame at all.
    A new camera waits until the session has handed out an image since the
    last reset, and only the latest one goes."""
    mod, _ = fake
    mod.renderer = ReadyFakeRenderer
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    r = mod.renderers[0]
    r.ready = False
    src.set_camera(*CAM)              # the first starts it, ready or not
    assert r.started and len(r.cameras) == 1
    second = ((6.0, -5.0, 4.0), *CAM[1:])
    third = ((7.0, -5.0, 4.0), *CAM[1:])
    src.set_camera(*second)
    src.set_camera(*third)
    src.frame()
    assert len(r.cameras) == 1, "reset a render that had shown nothing"
    r.ready = True
    r.render()
    src.frame()
    assert len(r.cameras) == 2 and r.cameras[-1][0] == third[0]
    src.frame()
    assert len(r.cameras) == 2
    src.close()


def test_a_drag_sends_its_latest_step_when_the_session_is_ready(fake,
                                                                no_meshing):
    from serpentine3d.utils.math3d import translation
    mod, _ = fake
    mod.renderer = ReadyFakeRenderer
    scene = _box_scene((0, 0, 0), (3, 0, 0))
    src = cycles.CyclesSource(scene, 320, 180)
    src.set_camera(*CAM)
    r = mod.renderers[0]
    box = scene.all()[1]
    start = box.shape
    no_meshing()
    r.ready = False
    for x in (1.0, 2.0, 3.0):
        _move(scene, box.id, translation((x, 0, 0)), base=start)
        src.scene_changed(scene)
    scene.update(box.id, visible=False)
    src.scene_changed(scene)
    scene.update(box.id, visible=True)
    src.scene_changed(scene)
    assert r.live == []
    r.ready = True
    src.frame()
    assert [(kind, i) for kind, i, _v in r.live] == [("transform", 1),
                                                    ("visible", 1)]
    assert r.live[0][2][0, 3] == 3.0 and r.live[1][2] is True
    src.close()


def test_a_rebuild_takes_in_what_was_waiting(fake, no_meshing):
    from serpentine3d.utils.math3d import translation
    mod, clock = fake
    mod.renderer = ReadyFakeRenderer
    scene = _box_scene()
    src = cycles.CyclesSource(scene, 320, 180)
    src.set_camera(*CAM)
    first = mod.renderers[0]
    box = scene.all()[0]
    no_meshing()
    first.ready = False
    _move(scene, box.id, translation((0, 2, 0)))
    src.scene_changed(scene)
    src.resize(400, 300)
    _settle(src, clock)
    assert first.live == [] and first.closed
    again = mod.renderers[1]
    assert np.allclose(_transforms(again)[0], translation((0, 2, 0)))
    assert len(_transforms(again)) == 1
    src.close()


def test_frames_carry_ids_samples_and_pixels(fake):
    mod, _ = fake
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    src.set_camera(*CAM)
    r = mod.renderers[0]
    assert src.frame() is None
    r.render()
    fid, samples, rgba = src.frame()
    assert (fid, samples) == (1, 4)
    assert rgba.shape == (180, 320, 4) and rgba.dtype == np.uint8
    assert src.frame()[0] == 1         # nothing new, same id
    r.render()
    assert src.frame()[0] == 2
    src.close()


def test_a_window_drag_rebuilds_once_when_it_settles(fake):
    mod, clock = fake
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    src.set_camera(*CAM)
    mod.renderers[0].render()
    assert src.frame()[0] == 1
    for w in range(330, 400, 10):
        src.resize(w, 200)
        clock.t += 0.03
        src.frame()
    assert len(mod.renderers) == 1     # still dragging
    # the old image stands in while the drag goes on
    assert src.frame()[0] == 1
    clock.t += cycles.REBUILD_QUIET_S
    src.frame()
    assert len(mod.renderers) == 2
    old, new = mod.renderers
    assert old.closed and not new.closed
    assert new.size == (390, 200)
    assert new.started and new.camera[:3] == CAM[:3]
    src.close()


def test_a_resize_to_the_same_render_size_is_free(fake):
    mod, clock = fake
    src = cycles.CyclesSource(_box_scene(), 1920, 1080)
    src.set_camera(*CAM)
    src.resize(1921, 1081)             # still 960x540 once halved
    clock.t += 1.0
    src.frame()
    assert len(mod.renderers) == 1
    assert mod.renderers[0].size == (960, 540)
    src.close()


def test_frame_ids_keep_growing_across_a_rebuild(fake):
    mod, clock = fake
    scene = _box_scene()
    src = cycles.CyclesSource(scene, 320, 180)
    src.set_camera(*CAM)
    first = mod.renderers[0]
    for _ in range(3):
        first.render()
    assert src.frame()[0] == 3
    scene.add(g.make_box((3, 0, 0), 1, 1, 1), name="Second")
    src.scene_changed(scene)
    clock.t += cycles.REBUILD_QUIET_S
    held = src.frame()                 # rebuilt; the new one has nothing yet
    assert len(mod.renderers) == 2 and held[0] == 3
    second = mod.renderers[1]
    assert len(second.meshes) == 3     # two boxes and the floor
    second.render()
    assert src.frame()[0] == 4
    src.close()


def test_an_unchanged_object_is_not_tessellated_again(fake, monkeypatch):
    """An object meshed for Cycles keeps the mesh, as one meshed to be
    drawn does: the pane finds it there when it leaves the mode."""
    from serpentine3d.core import scene as scene_mod
    _, clock = fake
    calls = []
    real = scene_mod.tessellate
    monkeypatch.setattr(scene_mod, "tessellate",
                        lambda shape: calls.append(shape) or real(shape))
    scene = _box_scene()
    src = cycles.CyclesSource(scene, 320, 180)
    src.set_camera(*CAM)
    assert len(calls) == 1
    scene.add(g.make_box((3, 0, 0), 1, 1, 1), name="Second")
    src.scene_changed(scene)
    src.resize(400, 300)
    clock.t += cycles.REBUILD_QUIET_S
    src.frame()
    assert len(calls) == 2             # only the new box
    src.close()


def test_meshes_the_viewport_made_are_used_as_they_are(fake, monkeypatch):
    """Entering raytraced mode froze the app for 1.3 s on a ring: every
    object was tessellated again, normals, edges and isocurves included,
    when the viewport had meshed each one to draw it already."""
    mod, _ = fake
    # one far from home, whose mesh keeps its points as offsets
    scene = _box_scene((0, 0, 0), (2.0e6, 0, 0))
    for obj in scene.all():
        assert obj.mesh.has_faces                  # what drawing it did
    assert scene.all()[1].mesh.far

    def refuse(shape):
        raise AssertionError("tessellated an object that had a mesh")
    monkeypatch.setattr(cycles, "tessellate", refuse)
    src = cycles.CyclesSource(scene, 320, 180)
    meshes = mod.renderers[0].meshes
    assert len(meshes) == 3                        # two boxes and the floor
    for obj, (v, t, _material, _smooth) in zip(scene.all(), meshes):
        assert np.allclose(v, obj.mesh.vertices, rtol=0, atol=0.25)
        assert np.array_equal(t, obj.mesh.triangles)
    src.close()


# -- render meshes ------------------------------------------------------------

def test_tessellate_can_turn_less_between_facets():
    from serpentine3d.core.tessellate import FACE_ANGLE, tessellate
    ball = g.make_sphere((0, 0, 0), 5)
    coarse = len(tessellate(g.copy_shape(ball)).triangles)
    same = len(tessellate(g.copy_shape(ball), angular=FACE_ANGLE).triangles)
    fine = len(tessellate(g.copy_shape(ball), angular=0.12).triangles)
    assert same == coarse and fine > 2 * coarse


def _ball_scene():
    scene = Scene()
    scene.add(g.make_sphere((0, 0, 3), 3), name="Ball")
    return scene


def test_display_meshes_are_the_ones_the_pane_drew(fake, monkeypatch):
    mod, _ = fake
    scene = _ball_scene()
    ball = scene.all()[0]
    drawn = ball.mesh

    def refuse(*a, **k):
        raise AssertionError("meshed again")
    monkeypatch.setattr(cycles, "tessellate", refuse)
    src = cycles.CyclesSource(scene, 320, 180)
    _v, t = mod.renderers[0].meshes[0][:2]
    assert np.array_equal(t, drawn.triangles)
    assert ball._mesh is drawn
    src.close()


def _nodes(shape):
    """How many mesh nodes OCCT keeps on the shape's faces."""
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    return sum(BRep_Tool.Triangulation_s(f, TopLoc_Location()).NbNodes()
               for f in g.faces_of(shape))


def test_fine_meshes_a_copy_finer_and_keeps_it(fake, monkeypatch):
    """Curved silhouettes show facets at the display mesh's 0.35 rad. Fine
    meshes a copy, so the drawing's own shape keeps the mesh it was drawn
    with, and only once per shape, so a rebuild meshes nothing again."""
    from serpentine3d.core.tessellate import default_deflection
    mod, clock = fake
    scene = _ball_scene()
    ball = scene.all()[0]
    drawn = ball.mesh
    kept = _nodes(ball.shape)
    calls = []
    real = cycles.tessellate

    def spy(shape, deflection=None, angular=None):
        calls.append((shape, deflection, angular))
        return real(shape, deflection=deflection, angular=angular)
    monkeypatch.setattr(cycles, "tessellate", spy)
    monkeypatch.setenv(cycles.MESH_ENV, "fine")
    src = cycles.CyclesSource(scene, 320, 180)
    src.set_camera(*CAM)
    assert len(calls) == 1
    shape, deflection, angular = calls[0]
    assert shape is not ball.shape, "meshed the drawing's own shape"
    assert deflection == pytest.approx(default_deflection(ball.shape) / 4)
    assert angular == pytest.approx(cycles.FINE_ANGLE)
    assert cycles.FINE_ANGLE == pytest.approx(0.12)
    sent = mod.renderers[0].meshes[0][1]
    assert len(sent) > 2 * len(drawn.triangles)
    assert ball._mesh is drawn and _nodes(ball.shape) == kept
    src.resize(400, 300)
    clock.t += cycles.REBUILD_QUIET_S
    src.frame()
    assert len(mod.renderers) == 2 and len(calls) == 1
    src.close()


def test_the_mesh_asked_for_wins_over_the_environment(fake, monkeypatch):
    mod, _ = fake
    monkeypatch.setenv(cycles.MESH_ENV, "fine")
    scene = _ball_scene()
    drawn = scene.all()[0].mesh
    src = cycles.CyclesSource(scene, 320, 180, mesh="display")
    assert np.array_equal(mod.renderers[0].meshes[0][1], drawn.triangles)
    src.close()
    src = cycles.CyclesSource(scene, 320, 180, mesh="fine")
    assert len(mod.renderers[1].meshes[0][1]) > len(drawn.triangles)
    src.close()


def test_a_mesh_object_is_sent_as_it_is_even_when_fine(fake, monkeypatch):
    from serpentine3d.core.mesh import MeshShape
    mod, _ = fake
    monkeypatch.setenv(cycles.MESH_ENV, "fine")
    scene = Scene()
    tri = MeshShape(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float),
                    np.array([[0, 1, 2]]))
    scene.add(tri, name="Scan")
    src = cycles.CyclesSource(scene, 320, 180)
    assert len(mod.renderers[0].meshes[0][1]) == 1
    src.close()


def test_a_tall_pane_gets_its_fov_widened(fake):
    mod, _ = fake
    src = cycles.CyclesSource(_box_scene(), 180, 360)
    src.set_camera(*CAM)
    assert mod.renderers[0].camera[3] == pytest.approx(
        cycles.cycles_fov(45.0, 180, 360))
    src.close()


def test_close_is_safe_twice_and_silences_the_source(fake):
    mod, clock = fake
    src = cycles.CyclesSource(_box_scene(), 320, 180)
    src.set_camera(*CAM)
    mod.renderers[0].render()
    src.close()
    src.close()
    assert mod.renderers[0].closed
    assert src.frame() is None
    src.set_camera(*CAM)
    src.resize(640, 480)
    src.scene_changed(_box_scene())
    clock.t += 1.0
    assert src.frame() is None
    assert len(mod.renderers) == 1


# -- the real thing, on the CPU build -----------------------------------------

def _wait(src, after_id, timeout, shape=None):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        f = src.frame()
        if f is not None and f[0] > after_id and (
                shape is None or f[2].shape == shape):
            return f
        time.sleep(0.002)
    return None


def _wait_rebuilt(src, timeout, shape=None):
    """The first frame from a session newer than the one running now (the
    old one goes on refining, with new ids, until the rebuild)."""
    old = src._renderer
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        f = src.frame()
        if (src._renderer is not old and f is not None and f[0] > src._base
                and (shape is None or f[2].shape == shape)):
            return f
        time.sleep(0.002)
    return None


def test_cycles_renders_a_box_live(monkeypatch):
    why = raytrace.why_unavailable()
    if why is not None:
        pytest.skip(why)
    if cycles.choose_hdri() is None:
        pytest.skip("no HDRI to light the scene (set SERP3D_CYCLES_HDRI)")
    monkeypatch.setenv(cycles.DEVICE_ENV,
                       os.environ.get(cycles.DEVICE_ENV) or "CPU")
    from serpentine3d.ui.camera import Camera

    scene = _box_scene()
    w, h = 320, 180
    cam = Camera()
    cam.set_standard_view("perspective")
    cam.zoom_extents(scene.bbox(), aspect=w / h)

    def view():
        return (tuple(map(float, cam.position)), tuple(map(float, cam.target)),
                (0.0, 0.0, 1.0), float(cam.fov))

    t0 = time.perf_counter()
    src = raytrace.open_source(scene, w, h)
    assert isinstance(src, cycles.CyclesSource)
    try:
        t_built = time.perf_counter()
        src.set_camera(*view())
        f = _wait(src, 0, 20.0)
        t_first = time.perf_counter()
        assert f is not None, "no frame in 20 s"
        # Cycles' resolution divider draws coarse frames first (a half or a
        # quarter of the size), then the full size; the viewport scales
        # whatever arrives.
        rgba = f[2]
        assert rgba.dtype == np.uint8 and rgba.shape[2] == 4
        assert rgba.shape[1] / rgba.shape[0] == pytest.approx(w / h, rel=0.05)
        f = _wait(src, 0, 20.0, shape=(h, w, 4))
        t_full = time.perf_counter()
        assert f is not None, "no full-size frame in 20 s"
        rgba = f[2]
        # the box and its shadow show against the sky
        assert rgba[..., :3].astype(float).std() > 5.0

        cam.azimuth += math.radians(20)
        last = src.frame()[0]
        t_move = time.perf_counter()
        src.set_camera(*view())
        f = _wait(src, last, 5.0)
        t_moved = time.perf_counter()
        assert f is not None, "no new frame within 5 s of a camera move"

        scene.add(g.make_box((2, 0, 0), 1, 1, 1), name="Second")
        t_edit = time.perf_counter()
        src.scene_changed(scene)
        f = _wait_rebuilt(src, 20.0)
        t_edited = time.perf_counter()
        assert f is not None, "no frame after the scene changed"
        assert _wait(src, f[0] - 1, 20.0, shape=(h, w, 4)) is not None

        time.sleep(1.0)
        settled = src.frame()[1]
        print(f"\nCYCLES {src.device} {w}x{h}: built in "
              f"{1000 * (t_built - t0):.0f} ms, first frame "
              f"{1000 * (t_first - t_built):.0f} ms after the camera, "
              f"full size at {1000 * (t_full - t_built):.0f} ms; "
              f"after a camera move {1000 * (t_moved - t_move):.0f} ms; "
              f"after a scene change {1000 * (t_edited - t_edit):.0f} ms "
              f"(with the {1000 * cycles.REBUILD_QUIET_S:.0f} ms settle); "
              f"{settled} samples 1 s later")
    finally:
        src.close()
        src.close()


def _grain(rgba) -> float:
    """Mean difference between horizontal neighbours where the model is
    (alpha 255), 8-bit: noise, mostly, on a flat-lit box."""
    rgb = rgba[..., :3].astype(np.int16)
    solid = rgba[..., 3] == 255
    both = solid[:, 1:] & solid[:, :-1]
    return float(np.abs(np.diff(rgb, axis=1)).mean(axis=2)[both].mean())


def test_cycles_live_view_ends_clean_and_moves_on(monkeypatch):
    """Held still, the live session stops at its last sample with one
    denoised frame; a camera move after that starts it again, raw."""
    why = raytrace.why_unavailable()
    if why is not None:
        pytest.skip(why)
    if cycles.choose_hdri() is None:
        pytest.skip("no HDRI to light the scene (set SERP3D_CYCLES_HDRI)")
    monkeypatch.setenv(cycles.DEVICE_ENV,
                       os.environ.get(cycles.DEVICE_ENV) or "CPU")
    monkeypatch.delenv(cycles.DENOISE_ENV, raising=False)
    for name in SETUP_ENVS[1:]:
        monkeypatch.delenv(getattr(cycles, name), raising=False)
    from serpentine3d.ui.camera import Camera

    scene = _box_scene()
    w, h = 160, 90
    cam = Camera()
    cam.set_standard_view("perspective")
    cam.zoom_extents(scene.bbox(), aspect=w / h)

    def view():
        return (tuple(map(float, cam.position)), tuple(map(float, cam.target)),
                (0.0, 0.0, 1.0), float(cam.fov))

    src = raytrace.open_source(scene, w, h)
    try:
        r = src._renderer
        if not hasattr(r, "set_samples"):
            pytest.skip("this Cycles build cannot stop at a sample count")
        cap = cycles.settle_samples(src.device, None)
        t0 = time.perf_counter()
        src.set_camera(*view())
        raw = None
        while not r.is_finished():
            assert time.perf_counter() - t0 < 60.0, "the view never settled"
            f = src.frame()
            if f is not None and f[2].shape == (h, w, 4) and f[1] < cap:
                raw = f
            time.sleep(0.002)
        settled = time.perf_counter() - t0
        clean = src.frame()
        assert raw is not None, "no raw frame on the way"
        assert clean[1] == cap and clean[2].shape == (h, w, 4)
        assert _grain(clean[2]) < 0.6 * _grain(raw[2]), (
            f"not denoised: grain {_grain(clean[2]):.2f} at {cap} samples, "
            f"{_grain(raw[2]):.2f} raw at {raw[1]}")
        cam.azimuth += math.radians(20)
        src.set_camera(*view())
        f = _wait(src, clean[0], 10.0)
        assert f is not None, "no frame after moving on"
        assert f[1] < cap
        print(f"\nCYCLES {src.device} {w}x{h}: clean at {cap} samples "
              f"{1000 * settled:.0f} ms after the camera; grain "
              f"{_grain(raw[2]):.2f} raw at {raw[1]}, "
              f"{_grain(clean[2]):.2f} denoised")
    finally:
        src.close()


def test_cycles_follows_a_move_without_a_rebuild(monkeypatch):
    """On a build with live edits, a gumball step reaches the frame in one
    call: no rebuild, no meshing, a fresh full-size frame soon after."""
    why = raytrace.why_unavailable()
    if why is not None:
        pytest.skip(why)
    if cycles.choose_hdri() is None:
        pytest.skip("no HDRI to light the scene (set SERP3D_CYCLES_HDRI)")
    monkeypatch.setenv(cycles.DEVICE_ENV,
                       os.environ.get(cycles.DEVICE_ENV) or "CPU")
    for name in SETUP_ENVS[1:]:
        monkeypatch.delenv(getattr(cycles, name), raising=False)
    from serpentine3d.ui.camera import Camera
    from serpentine3d.utils.math3d import translation

    scene = _box_scene((0, 0, 0), (2, 0, 0))
    w, h = 320, 180
    cam = Camera()
    cam.set_standard_view("perspective")
    cam.zoom_extents(scene.bbox(), aspect=w / h)
    src = raytrace.open_source(scene, w, h)
    try:
        if not all(hasattr(src._renderer, n) for n in cycles._LIVE_CALLS):
            pytest.skip("this Cycles build has no live edits "
                        "(set_object_transform); a move rebuilds")
        src.set_camera(tuple(map(float, cam.position)),
                       tuple(map(float, cam.target)), (0.0, 0.0, 1.0),
                       float(cam.fov))
        before = _wait(src, 0, 20.0, shape=(h, w, 4))
        assert before is not None, "no full-size frame in 20 s"
        time.sleep(0.3)
        settled = src.frame()
        session = src._renderer
        box = scene.all()[0]
        base = box.shape
        step = translation((0, 0, 1.5))
        scene.replace_shape(box.id, g.apply_matrix(base, step),
                            moved=(base, step))
        t0 = time.perf_counter()
        src.scene_changed(scene)
        f = _wait(src, settled[0], 5.0, shape=(h, w, 4))
        t_moved = time.perf_counter() - t0
        assert f is not None, "no frame after the move"
        assert src._renderer is session, "rebuilt for a move"
        time.sleep(cycles.REBUILD_QUIET_S * 2)
        src.frame()
        assert src._renderer is session, "rebuilt after the move settled"
        # the box went up: the picture changed
        changed = np.abs(f[2][..., :3].astype(int)
                         - settled[2][..., :3].astype(int)).max()
        assert changed > 30
        print(f"\nCYCLES {src.device} {w}x{h}: a move reached a full-size "
              f"frame in {1000 * t_moved:.0f} ms, no rebuild")
        assert t_moved < 2.0
    finally:
        src.close()


# -- finished stills --------------------------------------------------------

STILL = {"eye": CAM[0], "target": CAM[1], "up": CAM[2],
         "fov_deg": CAM[3]}


def test_a_still_is_the_size_asked_its_samples_deep_and_denoised_once(
        fake, monkeypatch):
    mod, _ = fake
    mod.renderer = StillFakeRenderer
    monkeypatch.setenv(cycles.SCALE_ENV, "0.5")    # the live view's alone
    seen = []
    rgba = cycles.render_still(_box_scene(), width=1920, height=1080,
                               samples=128, progress=lambda *a: seen.append(a),
                               **STILL)
    r = mod.renderers[0]
    assert r.size == (1920, 1080)
    assert r.samples_set == 128 and r.denoise == (True, 128)
    assert r.camera[:3] == CAM[:3] and r.closed
    assert rgba.shape == (1080, 1920, 4) and rgba.dtype == np.uint8
    assert (rgba == r.polls).all(), "not the last frame"
    assert seen and all(total == 128 for _done, total in seen)


def test_a_still_can_skip_the_denoiser_and_mesh_fine(fake, monkeypatch):
    mod, _ = fake
    mod.renderer = StillFakeRenderer
    scene = _ball_scene()
    drawn = scene.all()[0].mesh
    cycles.render_still(scene, width=64, height=48, samples=8, denoise=False,
                        mesh="fine", **STILL)
    r = mod.renderers[0]
    assert r.denoise == (False, 1)
    assert len(r.meshes[0][1]) > len(drawn.triangles)


def test_a_still_that_takes_too_long_stops(fake):
    mod, _ = fake
    mod.renderer = SlowStillFakeRenderer
    with pytest.raises(TimeoutError):
        cycles.render_still(_box_scene(), width=64, height=48, samples=8,
                            timeout=0.05, **STILL)
    assert mod.renderers[0].closed


def test_a_cycles_error_while_rendering_a_still_is_raised(fake):
    mod, _ = fake
    mod.renderer = BrokenStillFakeRenderer
    with pytest.raises(RuntimeError, match="out of device memory"):
        cycles.render_still(_box_scene(), width=64, height=48, samples=8,
                            **STILL)
    assert mod.renderers[0].closed


def test_an_older_build_is_watched_until_its_samples_are_in(fake):
    mod, _ = fake
    mod.renderer = OldAutoFakeRenderer
    rgba = cycles.render_still(_box_scene(), width=64, height=48, samples=16,
                               **STILL)
    assert rgba.shape == (48, 64, 4)
    assert int(rgba[0, 0, 0]) * 4 >= 16          # the frame says 4 per pass
    assert mod.renderers[0].closed


def test_render_image_says_why_there_is_none(monkeypatch):
    monkeypatch.setattr(raytrace, "why_unavailable",
                        lambda: "No Cycles build here.")
    with pytest.raises(RuntimeError, match="No Cycles build here."):
        raytrace.render_image(_box_scene(), *CAM, 64, 48)


def test_render_image_hands_back_the_still(fake, monkeypatch):
    mod, _ = fake
    mod.renderer = StillFakeRenderer
    monkeypatch.setattr(raytrace, "why_unavailable", lambda: None)
    rgba = raytrace.render_image(_box_scene(), *CAM, 80, 60, samples=32,
                                 denoise=False, timeout=5.0)
    assert rgba.shape == (60, 80, 4)
    assert mod.renderers[0].samples_set == 32


def test_cycles_renders_a_still(monkeypatch):
    why = raytrace.why_unavailable()
    if why is not None:
        pytest.skip(why)
    if cycles.choose_hdri() is None:
        pytest.skip("no HDRI to light the scene (set SERP3D_CYCLES_HDRI)")
    monkeypatch.setenv(cycles.DEVICE_ENV,
                       os.environ.get(cycles.DEVICE_ENV) or "CPU")
    for name in SETUP_ENVS[1:]:
        monkeypatch.delenv(getattr(cycles, name), raising=False)
    from serpentine3d.ui.camera import Camera

    scene = _box_scene()
    w, h = 160, 90
    cam = Camera()
    cam.set_standard_view("perspective")
    cam.zoom_extents(scene.bbox(), aspect=w / h)
    t0 = time.perf_counter()
    rgba = raytrace.render_image(
        scene, tuple(map(float, cam.position)), tuple(map(float, cam.target)),
        (0.0, 0.0, 1.0), float(cam.fov), w, h, samples=16, timeout=60.0)
    took = time.perf_counter() - t0
    assert rgba.shape == (h, w, 4) and rgba.dtype == np.uint8
    alpha = rgba[..., 3]
    # the box covers the middle; the clear backdrop the corners
    assert alpha[h // 2, w // 2] == 255 and alpha[1, 1] < 255
    assert rgba[h // 2, w // 2, :3].astype(int).sum() > 30
    print(f"\nCYCLES still {w}x{h}, 16 samples, denoised: {took:.2f} s")
