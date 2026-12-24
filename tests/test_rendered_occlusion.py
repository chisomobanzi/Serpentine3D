"""Real GL contact shading. Run with QT_QPA_PLATFORM=xcb on a display."""

import math

import numpy as np
import pytest
from PySide6.QtCore import QEvent

from serpentine3d.core import geometry
from serpentine3d.ui.viewport import Viewport


@pytest.fixture
def pane(_qapp, env):
    scene, selection, *_ = env
    vp = Viewport(scene, selection)
    vp.resize(640, 480)
    vp.grid_visible = False
    try:
        vp.grabFramebuffer()
        if not (vp.isValid() and getattr(vp, "_mesh_prog", 0)):
            pytest.skip("No GL 3.3 viewport on this platform")
        vp.camera.azimuth = -math.pi / 2
        vp.camera.elevation = math.radians(35)
        vp.camera.distance = 52.
        vp.camera.projection = "parallel"
        vp.set_display_mode("rendered")
        yield vp
    finally:
        vp.close()
        # A later garbage collection could destroy this context while
        # the next pane is midway through initializing its own.
        vp.deleteLater()
        _qapp.sendPostedEvents(vp, QEvent.Type.DeferredDelete)


@pytest.fixture
def slab(pane):
    # An elevated slab keeps any shadow on the world ground out of
    # the measurement.
    base = pane.scene.add(geometry.make_box((-20, -20, 4), 40, 40, 2))
    pane.scene.update(base.id, color=(0.65, 0.65, 0.65))
    pane.camera.target = np.array([0., 0., 6.])
    return pane


def _brightness(vp, export, distances, z=6, half_width=40, vertical=False):
    image = (vp.render_model_image(vp.camera, 800, 600) if export
             else vp.grabFramebuffer())
    assert image is not None and not image.isNull() and not vp.paint_failed
    # Average strips parallel to the joint, clear of the outline.
    samples = [(-d, 0, z) if vertical else (0, -d, z) for d in distances]
    pixels = vp.camera.project(np.array(samples), image.width(), image.height())
    dx, dy = (0, 1) if vertical else (1, 0)
    offsets = range(-half_width, half_width + 1)
    return np.array([
        np.mean([image.pixelColor(int(x) + dx*i, int(y) + dy*i).green()
                 for i in offsets])
        for x, y, _ in pixels
    ])


@pytest.mark.parametrize("projection", ["perspective", "parallel"])
@pytest.mark.parametrize("export", [False, True], ids=["pane", "export"])
def test_rendered_corner_darkens_locally_and_fades_with_distance(
        slab, projection, export):
    vp = slab
    wall = vp.scene.add(geometry.make_box((-15, 0, 6), 30, 5, 10))
    vp.camera.elevation = math.pi / 4
    vp.camera.projection = projection
    distances = (0.6, 1.5, 12)
    for mode in ("shaded", "rendered"):
        vp.set_display_mode(mode)
        vp.scene.update(wall.id, visible=True)
        with_wall = _brightness(vp, export, distances)
        vp.scene.update(wall.id, visible=False)
        without_wall = _brightness(vp, export, distances)
        change = without_wall - with_wall
        if mode == "shaded":
            assert change == pytest.approx([0, 0, 0], abs=1)
        else:
            near, middle, far = change
            assert near > 8, f"No contact shading on the slab: {change}"
            assert near > middle > 1, f"Expected a soft falloff: {change}"
            assert abs(far) <= 2, f"Wall darkened the whole slab: {change}"


def test_a_sphere_shades_the_slab_even_with_the_contact_hidden(slab):
    # Looking down 35 degrees, the silhouette meets the slab in projection
    # at radius * tan(35 / 2) = 3.15. Sample just outside it on the slab.
    distances = (4.5, 9.5, 16)
    sphere = slab.scene.add(geometry.make_sphere((0, 0, 16), 10))
    shaded = _brightness(slab, True, distances, half_width=12)
    slab.scene.update(sphere.id, visible=False)
    clear = _brightness(slab, True, distances, half_width=12)
    near, middle, far = clear - shaded
    assert near > 12 and near > middle > 2 and abs(far) <= 2, (
        f"Expected a soft shadow below the sphere: {clear - shaded}")


def test_ground_shadow_is_soft_and_independent_of_face_count(pane):
    # Lift the box so the floor is visible on both sides of its footprint.
    distances = (3.5, 5.3, 12)
    clear = _brightness(pane, True, distances, z=0)
    box = geometry.make_box((-6, -5, 3), 12, 10, 2)
    pane.scene.add(box)
    single = _brightness(pane, True, distances, z=0)
    pane.scene.add(box)
    double = _brightness(pane, True, distances, z=0)
    inside, outside, far = clear - single
    assert inside > outside > 1 and abs(far) <= 1, (
        f"Expected a penumbra beyond the footprint: {clear - single}")
    assert double == pytest.approx(single, abs=1)


def test_vertical_joint_only_shades_with_a_visible_opaque_neighbour(pane):
    # The overhead light cannot shade a vertical face. This isolates AO.
    pane.camera.target = np.array([0., 0., 10.])
    pane.camera.azimuth = math.radians(-120)
    pane.camera.elevation = 0.
    pane.scene.add(geometry.make_box((-12, 0, 0), 24, 2, 20))
    neighbour = pane.scene.add(geometry.make_box((0, -10, 0), 2, 10, 20))

    def brightness():
        return _brightness(pane, True, (0.5, 9.), z=10, vertical=True)

    solid = brightness()
    pane.scene.update(neighbour.id, material={"opacity": 0.25})
    glass = brightness()
    pane.scene.update(neighbour.id, visible=False)
    clear = brightness()
    near, far = clear - solid
    assert near > 8 and abs(far) <= 2
    assert glass == pytest.approx(clear, abs=1)
