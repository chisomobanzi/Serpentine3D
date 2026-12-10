"""MultiPipe: curves wrapped in smooth Sub-D tubes, round to the radius
asked for, capped unless told not to be, and a closed curve's tube closed
on itself with no twist at the seam."""

import numpy as np

import serpentine3d.commands  # noqa: F401  (registers the commands)
from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core import geometry as g
from serpentine3d.core import subd_build as sb
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager


def _consistent(shape):
    seen = set()
    for f in shape.faces():
        for a, b in zip(f, f[1:] + f[:1]):
            if (a, b) in seen:
                return False
            seen.add((a, b))
    return True


def test_a_straight_pipe_is_round_to_its_radius_and_capped():
    line = g.make_polyline([(0, 0, 0), (10, 0, 0)])
    tube = sb.pipe(g.sample_curve_frames(line, 6), 1.0, sides=4)
    assert tube.is_closed and _consistent(tube)
    lim = tube.limit_points(3)
    middle = lim[np.abs(lim[:, 0] - 5) < 0.05]
    r = np.hypot(middle[:, 1], middle[:, 2])
    assert np.all(np.abs(r - 1.0) < 0.1)


def test_a_pipe_left_open_is_open():
    line = g.make_polyline([(0, 0, 0), (10, 0, 0)])
    tube = sb.pipe(g.sample_curve_frames(line, 6), 1.0, caps=False)
    assert not tube.is_closed and _consistent(tube)


def test_a_closed_curve_makes_a_ring_with_no_seam():
    circle = g.make_circle((0, 0, 0), 5.0, (0, 0, 1))
    ring = sb.pipe(g.sample_curve_frames(circle, 13), 1.0, sides=6,
                   closed=True)
    assert ring.is_closed and _consistent(ring)
    # a ring: one hole through it
    assert len(ring.vertices) - ring.n_edges + ring.n_faces == 0
    # no quad at the seam is twisted: every face is near flat
    P = ring.vertices
    for f in ring.faces():
        q = P[list(f)]
        n = np.cross(q[2] - q[0], q[3] - q[1])
        n /= np.linalg.norm(n)
        assert np.all(np.abs((q - q.mean(axis=0)) @ n) < 0.2)


def test_the_multipipe_command_pipes_each_curve():
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    proc = CommandProcessor(ctx)
    a = scene.add(g.make_polyline([(0, 0, 0), (0, 0, 10)]))
    b = scene.add(g.make_circle((20, 0, 0), 5.0, (0, 0, 1)))
    proc.run("multipipe")
    proc.click_object(a.id)
    proc.click_object(b.id)
    proc.finish_selection()
    proc.provide_text("Sides=6")
    proc.provide_text("1")
    assert not proc.busy
    tubes = [o for o in scene.all() if o.kind == "subd"]
    assert len(tubes) == 2
    assert all(o.shape.is_closed for o in tubes)
