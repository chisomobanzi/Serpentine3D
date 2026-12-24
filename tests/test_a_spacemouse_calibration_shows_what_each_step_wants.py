"""The calibration's pictures say what they mean.

Each step shows the puck, on its base, between "you" and the screen, with
its cap doing the movement the step asks for. The last screen shows a box
that moves live as the cap does. Both pictures are held to their words:
the cap and the box move on screen the way the step names.
"""

import math

from serpentine3d.ui.spacemouse import CALIBRATION_STEPS
from serpentine3d.ui.spacemouse_calibrate import (
    cube_on_screen,
    motion_amount,
    puck_on_screen,
)

W, H = 320, 200


def _mid(points):
    return (sum(p[0] for p in points) / len(points),
            sum(p[1] for p in points) / len(points))


def _moved(gesture, key):
    rest, peak = puck_on_screen(gesture, 0.0, W, H), puck_on_screen(gesture, 1.0, W, H)
    (x0, y0), (x1, y1) = rest[key][:2], peak[key][:2]
    return x1 - x0, y1 - y0, rest, peak


def test_the_animation_moves_out_holds_and_starts_again():
    assert motion_amount(0.0) == 0.0
    assert motion_amount(0.6) == 1.0
    assert motion_amount(0.95) == 0.0
    assert 0.0 < motion_amount(0.25) < 1.0


def test_every_step_has_a_picture():
    for gesture, _headline, _hint in CALIBRATION_STEPS:
        pic = puck_on_screen(gesture, 1.0, W, H)
        assert pic["cap_top"] and pic["base_top"] and pic["screen"]


def test_pushing_right_moves_the_cap_right():
    dx, dy, _, _ = _moved("right", "cap_centre")
    assert dx > 10 and abs(dy) < dx


def test_pulling_up_lifts_the_cap_off_a_base_that_stays_put():
    dx, dy, rest, peak = _moved("up", "cap_centre")
    assert dy < -6 and abs(dx) < 2
    assert peak["base_top"] == rest["base_top"]


def test_pushing_away_moves_the_cap_towards_the_screen():
    _, _, rest, peak = _moved("away", "cap_centre")
    screen = _mid(rest["screen"])
    before = math.dist(rest["cap_centre"][:2], screen)
    after = math.dist(peak["cap_centre"][:2], screen)
    assert after < before - 6


def test_away_and_up_go_clearly_different_ways_on_screen():
    ux, uy, _, _ = _moved("up", "cap_centre")
    ax, ay, _, _ = _moved("away", "cap_centre")
    angle = math.degrees(abs(math.atan2(ux * ay - uy * ax, ux * ax + uy * ay)))
    assert angle > 20


def test_tilting_away_leans_the_top_towards_the_screen():
    _, _, rest, peak = _moved("tilt_away", "cap_centre")
    screen = _mid(rest["screen"])
    top_gain = (math.dist(rest["cap_top_centre"][:2], screen)
                - math.dist(peak["cap_top_centre"][:2], screen))
    foot_gain = (math.dist(rest["cap_foot_centre"][:2], screen)
                 - math.dist(peak["cap_foot_centre"][:2], screen))
    assert top_gain > foot_gain + 4


def test_twisting_clockwise_turns_the_notch_from_twelve_towards_three():
    rest, peak = puck_on_screen("twist_cw", 0.0, W, H), puck_on_screen("twist_cw", 1.0, W, H)
    assert peak["notch"][1][0] > rest["notch"][1][0] + 5


def test_the_live_box_moves_the_way_its_pose_says():
    def centre(pose):
        pts = [p for quad in cube_on_screen(pose, W, H).values() for p in quad]
        return _mid(pts)
    rest = centre({})
    assert centre({"tx": 0.5})[0] > rest[0] + 10          # right
    assert centre({"ty": 0.5})[1] < rest[1] - 10          # up
    def width(pose):
        xs = [p[0] for quad in cube_on_screen(pose, W, H).values() for p in quad]
        return max(xs) - min(xs)
    assert width({"scale": 1.5}) > 1.3 * width({})       # closer
    front0 = _mid(cube_on_screen({}, W, H)["front"])
    front1 = _mid(cube_on_screen({"spin": 0.6}, W, H)["front"])
    assert front1[0] > front0[0] + 5                     # front swings right
    top0 = cube_on_screen({}, W, H)["top"]
    top1 = cube_on_screen({"tip": 0.6}, W, H)["top"]
    assert sum(p[2] for p in top1) > sum(p[2] for p in top0)  # top comes nearer
