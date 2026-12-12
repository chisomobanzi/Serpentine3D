"""MultiPipe on a network of curves: curves that meet end to end become one
tube, and where three or more meet the tubes are joined at a node into one
smooth Sub-D, as Rhino's MultiPipe does. A network that hangs together is
one object; separate pieces are separate objects."""

import math

import numpy as np

from serpentine3d.core import geometry as g
from serpentine3d.core import subd_build as sb


def _consistent(shape):
    seen = set()
    for f in shape.faces():
        for a, b in zip(f, f[1:] + f[:1]):
            if (a, b) in seen:
                return False
            seen.add((a, b))
    return True


def _euler(shape):
    return len(shape.vertices) - shape.n_edges + shape.n_faces


def _line(a, b):
    return g.make_polyline([a, b])


def _ok(shape, genus=0):
    assert shape.is_closed and _consistent(shape)
    assert _euler(shape) == 2 - 2 * genus
    # every face of a sound cage has some area and faces out
    from serpentine3d.core.subd import subd_to_display
    dm = subd_to_display(shape, level=2)
    P = np.asarray(dm.vertices, float)
    t = dm.triangles.astype(np.int64)
    vol = np.einsum("ij,ij->i", P[t[:, 0]],
                    np.cross(P[t[:, 1]], P[t[:, 2]])).sum() / 6
    assert vol > 0


def test_three_lines_meeting_make_one_t_shaped_sub_d():
    (shape,) = sb.pipe_network(
        [_line((0, 0, 0), (10, 0, 0)), _line((0, 0, 0), (-10, 0, 0)),
         _line((0, 0, 0), (0, 10, 0))], 1.0)
    _ok(shape)
    # round to its radius part way along a branch
    lim = shape.limit_points(3)
    band = lim[np.abs(lim[:, 1] - 6) < 0.15]
    r = np.hypot(band[:, 0], band[:, 2])
    assert np.all(np.abs(r - 1.0) < 0.12)


def test_four_branches_in_3d_join_at_one_node():
    d = 10 / math.sqrt(3)
    (shape,) = sb.pipe_network(
        [_line((0, 0, 0), (10, 0, 0)), _line((0, 0, 0), (0, 10, 0)),
         _line((0, 0, 0), (0, 0, 10)), _line((0, 0, 0), (-d, -d, -d))],
        1.0, sides=6)
    _ok(shape)


def test_curves_meeting_end_to_end_are_one_tube():
    (shape,) = sb.pipe_network(
        [_line((0, 0, 0), (10, 0, 0)), _line((10, 0, 0), (10, 10, 0))],
        1.0)
    _ok(shape)
    # no junction: every face is a quad (the caps of four sides too)
    assert all(len(f) == 4 for f in shape.faces())


def test_a_triangle_of_lines_is_a_ring():
    (shape,) = sb.pipe_network(
        [_line((0, 0, 0), (10, 0, 0)), _line((10, 0, 0), (5, 8, 0)),
         _line((5, 8, 0), (0, 0, 0))], 1.0)
    _ok(shape, genus=1)


def test_a_loop_with_a_tail_is_one_object_with_a_hole():
    (shape,) = sb.pipe_network(
        [_line((0, 0, 0), (10, 0, 0)), _line((10, 0, 0), (5, 8, 0)),
         _line((5, 8, 0), (0, 0, 0)), _line((10, 0, 0), (20, 0, 0))], 1.0)
    _ok(shape, genus=1)


def test_separate_networks_are_separate_objects():
    shapes = sb.pipe_network(
        [_line((0, 0, 0), (10, 0, 0)), _line((0, 5, 0), (10, 5, 0))], 1.0)
    assert len(shapes) == 2
    for s in shapes:
        _ok(s)


def test_a_closed_curve_on_its_own_is_still_a_ring():
    (shape,) = sb.pipe_network([g.make_circle((0, 0, 0), 5.0, (0, 0, 1))],
                               1.0)
    _ok(shape, genus=1)


def _flat_quads(shape, tol):
    P = shape.vertices
    for f in shape.faces():
        if len(f) != 4:
            continue
        q = P[list(f)]
        n = np.cross(q[2] - q[0], q[3] - q[1])
        n /= np.linalg.norm(n)
        if np.any(np.abs((q - q.mean(axis=0)) @ n) > tol):
            return False
    return True


def test_a_loops_seam_is_not_twisted():
    # out of plane, so the frames really do come back turned
    helix_ish = g.make_interp_curve(
        [(5, 0, 0), (0, 5, 3), (-5, 0, 0), (0, -5, -3)], closed=True)
    (shape,) = sb.pipe_network([helix_ish], 0.8, sides=4)
    _ok(shape, genus=1)
    assert _flat_quads(shape, 0.25)
    (tri,) = sb.pipe_network(
        [_line((0, 0, 0), (10, 0, 0)), _line((10, 0, 0), (5, 8, 4)),
         _line((5, 8, 4), (0, 0, 0))], 1.0)
    assert _flat_quads(tri, 0.35)


def test_the_command_pipes_a_network_into_one_object():
    import serpentine3d.commands  # noqa: F401
    from serpentine3d.commands.base import CommandContext, CommandProcessor
    from serpentine3d.core.history import History
    from serpentine3d.core.scene import Scene
    from serpentine3d.core.selection import SelectionManager
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    proc = CommandProcessor(ctx)
    lines = [scene.add(_line((0, 0, 0), p)) for p in
             ((10, 0, 0), (-10, 0, 0), (0, 10, 0))]
    proc.run("multipipe")
    for o in lines:
        proc.click_object(o.id)
    proc.finish_selection()
    proc.provide_text("1")
    assert not proc.busy
    subds = [o for o in scene.all() if o.kind == "subd"]
    assert len(subds) == 1 and subds[0].shape.is_closed
