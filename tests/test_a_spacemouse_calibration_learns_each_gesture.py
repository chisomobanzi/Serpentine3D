"""Calibrating a SpaceMouse: five physical movements of the cap teach the
app what this puck reports, and one choice says what the cap moves.

The steps ask for movements nobody can get wrong (push the cap right,
pull it up, push it away towards the screen, tilt it away, twist it
clockwise), and record which axis moved and which way. That is the
puck's frame. Whether the cap flies the camera or holds the model is a
separate choice, applied on top. Pure logic, no device and no window.
"""

from serpentine3d.ui.spacemouse import (
    CALIBRATION_STEPS,
    DEFAULT_AXIS_MAP,
    mapping_for,
    solve_frame,
    solve_gesture,
)

# spacenavd's documented frame: x right, y up, z away from you (into the
# screen); and on the receiver the July defaults were tuned with, twisting
# clockwise is +ry and tilting the top away from you is -rx
SPNAV_FRAME = {"right": (0, 1), "up": (1, 1), "away": (2, 1),
               "tilt_away": (3, -1), "twist_cw": (4, 1)}


def _held(axis, value, n=40, noise=8):
    """A gesture held for n packets on one axis, a little noise elsewhere."""
    out = []
    for i in range(n):
        v = [noise if (i + k) % 2 else -noise for k in range(6)]
        v[axis] = value
        out.append(v)
    return out


def _recorded(frame):
    """What the puck sends for each step, given its frame."""
    return {g: _held(axis, 300 * sign) for g, (axis, sign) in frame.items()}


def test_the_axis_that_moved_most_and_its_direction_win():
    assert solve_gesture(_held(4, 300)) == (4, 1)
    assert solve_gesture(_held(1, -250)) == (1, -1)


def test_springing_back_past_centre_does_not_flip_the_direction():
    samples = _held(2, 320, n=40) + _held(2, -60, n=10)
    assert solve_gesture(samples) == (2, 1)


def test_a_gesture_split_between_two_axes_is_unclear():
    assert solve_gesture([[0, 0, 0, 200, 210, 0]] * 40) is None


def test_too_little_movement_is_not_a_gesture():
    assert solve_gesture(_held(0, 15, n=3, noise=0)) is None


def test_the_steps_are_the_five_physical_movements():
    assert [s[0] for s in CALIBRATION_STEPS] == [
        "right", "up", "away", "tilt_away", "twist_cw"]
    for _gesture, headline, hint in CALIBRATION_STEPS:
        assert headline and hint


def test_the_steps_recover_the_pucks_frame():
    frame, problems = solve_frame(_recorded(SPNAV_FRAME))
    assert problems == [] and frame == SPNAV_FRAME


def test_camera_mode_on_the_spnav_frame_is_the_mapping_tuned_by_hand():
    assert mapping_for(SPNAV_FRAME, "camera") == DEFAULT_AXIS_MAP


def test_model_mode_turns_every_movement_round():
    cam, model = mapping_for(SPNAV_FRAME, "camera"), mapping_for(SPNAV_FRAME, "model")
    for action, (axis, sign) in cam.items():
        assert model[action] == (axis, -sign)


def test_in_model_mode_the_model_goes_the_way_the_cap_goes():
    m = mapping_for(SPNAV_FRAME, "model")
    # push right: Camera.pan dx > 0 slides the model right
    assert m["pan_x"] == (0, 1)
    # pull up: the model goes up, which is dy < 0
    assert m["pan_y"] == (1, -1)
    # push away: the model goes away, which is zooming out
    assert m["zoom"] == (2, -1)


def test_a_flip_turns_round_only_its_own_movements():
    plain = mapping_for(SPNAV_FRAME, "camera")
    flipped = mapping_for(SPNAV_FRAME, "camera", flip={"orbit"})
    assert flipped["orbit_x"] == (plain["orbit_x"][0], -plain["orbit_x"][1])
    assert flipped["orbit_y"] == (plain["orbit_y"][0], -plain["orbit_y"][1])
    for action in ("pan_x", "pan_y", "zoom"):
        assert flipped[action] == plain[action]


def test_a_puck_with_other_axes_still_pans_the_way_the_hand_goes():
    # this puck: sideways on axis 1, lift on axis 0, twist backwards
    odd = {"right": (1, 1), "up": (0, 1), "away": (2, 1),
           "tilt_away": (3, -1), "twist_cw": (4, -1)}
    frame, problems = solve_frame(_recorded(odd))
    assert problems == []
    m = mapping_for(frame, "camera")
    assert m["pan_x"] == (1, -1)
    assert m["pan_y"] == (0, 1)
    assert m["orbit_x"] == (4, -1)


def test_two_movements_on_the_same_axis_are_reported_by_name():
    rec = _recorded(SPNAV_FRAME)
    rec["away"] = _held(0, 300)               # same axis as right
    frame, problems = solve_frame(rec)
    assert frame is None
    assert any("right" in p and "away" in p for p in problems)


def test_an_unclear_movement_is_reported_by_name():
    rec = _recorded(SPNAV_FRAME)
    rec["tilt_away"] = [[0, 0, 0, 200, 210, 0]] * 40
    frame, problems = solve_frame(rec)
    assert frame is None
    assert any("tilt_away" in p for p in problems)
