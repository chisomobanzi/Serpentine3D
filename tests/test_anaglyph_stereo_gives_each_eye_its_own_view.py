"""Anaglyph stereo draws the scene once per eye (GitHub #132).

Each eye looks along the same direction from beside the centre camera, its
frustum shifted so the target stays put: what sits at the target lands on
the screen plane, nearer things come out of it and farther ones sink in.
Turning the eyes in towards the target instead would tilt their image
planes apart and give points off-centre a vertical offset, which is what
makes toe-in stereo tiring to look at. A parallel view has no perspective
to shift, so there each eye turns about the target.

The two pictures meet in one through a pair of colour matrices, one per
eye; red goes to the left eye, cyan to the right.
"""

import numpy as np
import pytest

from serpentine3d.ui import stereo
from serpentine3d.ui.camera import Camera

W, H = 800, 500


def _camera(projection="perspective") -> Camera:
    cam = Camera()
    cam.target = np.array([10.0, -4.0, 2.0])
    cam.distance = 60.0
    cam.projection = projection
    cam.scene_bounds = ((-100.0, -100.0, -100.0), (100.0, 100.0, 100.0))
    return cam


def _ndc(cam: Camera, point) -> np.ndarray:
    m = cam.proj_matrix(W, H) @ cam.view_matrix()
    p = m @ np.append(np.asarray(point, float), 1.0)
    return p[:3] / p[3]


def _eyes(cam: Camera, point, ratio=0.03):
    with cam.as_eye(-1, ratio):
        left = _ndc(cam, point)
    with cam.as_eye(1, ratio):
        right = _ndc(cam, point)
    return left, right


def _toward_camera(cam: Camera, amount: float) -> np.ndarray:
    fwd = cam.target - cam.position
    fwd = fwd / np.linalg.norm(fwd)
    right, up = cam.right_up()
    # off-centre, so a vertical offset between the eyes would show
    return cam.target - fwd * amount + right * 7.0 + up * 5.0


@pytest.mark.parametrize("projection", ["perspective", "parallel"])
def test_the_target_sits_on_the_screen_in_both_eyes(projection):
    cam = _camera(projection)
    centre = _ndc(cam, cam.target)
    left, right = _eyes(cam, cam.target)
    assert np.allclose(left[:2], centre[:2], atol=1e-9)
    assert np.allclose(right[:2], centre[:2], atol=1e-9)


@pytest.mark.parametrize("projection", ["perspective", "parallel"])
def test_nearer_things_cross_and_farther_things_do_not(projection):
    cam = _camera(projection)
    left, right = _eyes(cam, _toward_camera(cam, 20.0))
    assert left[0] > right[0]           # crossed: in front of the screen
    left, right = _eyes(cam, _toward_camera(cam, -40.0))
    assert left[0] < right[0]           # uncrossed: behind it


def test_the_eyes_differ_only_sideways():
    cam = _camera()
    for amount in (-40.0, -5.0, 15.0, 30.0):
        left, right = _eyes(cam, _toward_camera(cam, amount))
        assert left[1] == pytest.approx(right[1], abs=1e-9)


def test_separation_is_a_share_of_the_viewing_distance():
    # The same model seen from twice as far, its lens unchanged, keeps the
    # same depth: the eyes widen as the camera backs off.
    near_cam, far_cam = _camera(), _camera()
    far_cam.distance *= 2.0
    gaps = []
    for cam in (near_cam, far_cam):
        point = cam.target + (cam.target - cam.position)    # twice as deep
        left, right = _eyes(cam, point)
        gaps.append(right[0] - left[0])
    assert gaps[0] == pytest.approx(gaps[1], rel=1e-9)
    assert gaps[0] > 0


def test_a_wider_ratio_gives_more_depth():
    cam = _camera()
    point = _toward_camera(cam, 20.0)
    l1, r1 = _eyes(cam, point, ratio=0.02)
    l2, r2 = _eyes(cam, point, ratio=0.04)
    assert (l2[0] - r2[0]) == pytest.approx(2 * (l1[0] - r1[0]), rel=1e-9)


def test_leaving_an_eye_restores_the_centre_view():
    cam = _camera()
    view, proj = cam.view_matrix(), cam.proj_matrix(W, H)
    before = cam.project(np.array([[3.0, 4.0, 5.0]]), W, H)
    with cam.as_eye(-1, 0.05):
        inside = cam.project(np.array([[3.0, 4.0, 5.0]]), W, H)
    after = cam.project(np.array([[3.0, 4.0, 5.0]]), W, H)
    assert np.allclose(cam.view_matrix(), view)
    assert np.allclose(cam.proj_matrix(W, H), proj)
    assert not np.allclose(inside, before)  # the cache saw the eye
    assert np.allclose(after, before)       # and did not keep it


def test_an_error_inside_an_eye_still_leaves_it():
    cam = _camera()
    view = cam.view_matrix()
    with pytest.raises(RuntimeError):
        with cam.as_eye(1, 0.05):
            raise RuntimeError
    assert np.allclose(cam.view_matrix(), view)


# -- colours ---------------------------------------------------------------

@pytest.mark.parametrize("mode", stereo.MODES)
def test_grey_seen_by_both_eyes_stays_grey(mode):
    for level in (0.0, 0.25, 0.5, 1.0):
        grey = np.full(3, level)
        out = stereo.combine(grey, grey, mode)
        assert np.allclose(out, grey, atol=0.01), (mode, level, out)


@pytest.mark.parametrize("mode", stereo.MODES)
def test_the_left_eye_reaches_red_and_the_right_eye_cyan(mode):
    white, black = np.ones(3), np.zeros(3)
    left_only = stereo.combine(white, black, mode)
    right_only = stereo.combine(black, white, mode)
    assert left_only[0] > 0.9 and left_only[1:].max() < 0.05
    assert right_only[0] < 0.05 and right_only[1:].min() > 0.9


def test_colour_mode_keeps_each_channel_as_drawn():
    left = np.array([0.8, 0.1, 0.3])
    right = np.array([0.2, 0.6, 0.9])
    assert np.allclose(stereo.combine(left, right, "colour"),
                       [0.8, 0.6, 0.9])


def test_a_red_part_reaches_the_cyan_eye_only_in_the_brightness_mixes():
    # Pure colour leaves a red part black behind the cyan filter, so the
    # eyes disagree about it and it shimmers; grey and Dubois pass its
    # brightness to both.
    red = np.array([1.0, 0.0, 0.0])
    for mode in ("colour", "half"):
        assert stereo.combine(red, red, mode)[1:].max() == 0.0
    for mode in ("grey", "dubois"):
        assert stereo.combine(red, red, mode)[1:].max() > 0.2


def test_combined_colours_stay_in_range():
    rng = np.random.default_rng(1)
    for mode in stereo.MODES:
        for _ in range(200):
            out = stereo.combine(rng.random(3), rng.random(3), mode)
            assert out.min() >= 0.0 and out.max() <= 1.0
