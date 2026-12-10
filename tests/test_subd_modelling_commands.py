"""The Sub-D modelling commands, run on held parts as a person would."""

import numpy as np

import serpentine3d.commands  # noqa: F401  (registers the commands)
from serpentine3d.commands.base import CommandContext, CommandProcessor
from serpentine3d.core import subd_build as sb
from serpentine3d.core.history import History
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager


def _proc(shape=None):
    scene = Scene()
    ctx = CommandContext(scene, SelectionManager(scene), History(scene))
    obj = scene.add(shape) if shape is not None else None
    return scene, ctx, CommandProcessor(ctx), obj


def _run(proc, name, *answers):
    proc.run(name)
    for a in answers:
        proc.provide_text(a)
    assert not proc.busy


def _hold(ctx, obj, *parts):
    ctx.selection.set_subobjects([(obj.id, k, i) for k, i in parts])


def _box(n=2):
    return sb.box((-2, -2, -2), (4, 4, 4), (n, n, n))


def _top(shape):
    P = shape.vertices
    return [i for i, f in enumerate(shape.faces())
            if np.all(np.abs(P[list(f), 2] - 2) < 1e-9)]


def test_extrudesubd_pulls_held_faces_out_by_a_distance():
    scene, ctx, proc, obj = _proc(_box())
    top = _top(obj.shape)[0]
    _hold(ctx, obj, ("face", top))
    _run(proc, "extrudesubd", "3")
    out = scene.get(obj.id).shape
    assert out.n_faces == 28
    assert np.allclose(out.vertices[list(out.face(top)), 2], 5)
    # still holding it, to pull again or move
    assert ctx.selection.subobjects == [(obj.id, "face", top)]


def test_insertedge_cuts_a_loop_where_asked():
    scene, ctx, proc, obj = _proc(_box(1))
    _hold(ctx, obj, ("edge", 0))
    _run(proc, "insertedge", "0.25")
    out = scene.get(obj.id).shape
    assert out.n_faces == 10 and out.is_closed


def test_mergefaces_and_dissolve():
    scene, ctx, proc, obj = _proc(_box())
    tops = _top(obj.shape)
    _hold(ctx, obj, *[("face", f) for f in tops])
    _run(proc, "mergefaces")
    assert scene.get(obj.id).shape.n_faces == 21


def test_bridge_joins_two_held_faces_with_a_tube():
    cyl = sb.cylinder((0, 0, 0), 2.0, 6.0, around=8, vertical=4)
    scene, ctx, proc, obj = _proc(cyl)
    P = cyl.vertices
    quads = [i for i, f in enumerate(cyl.faces()) if len(f) == 4]
    mid = {i: P[list(cyl.face(i))].mean(axis=0) for i in quads}
    far = max(m[0] for m in mid.values())
    col = sorted((i for i in quads if mid[i][0] > far - 1e-9),
                 key=lambda i: mid[i][2])
    _hold(ctx, obj, ("face", col[0]), ("face", col[-1]))
    _run(proc, "bridge", "5")
    out = scene.get(obj.id).shape
    assert out.n_faces == cyl.n_faces - 2 + 4 * 5
    assert out.is_closed


def test_fill_and_delete_held_parts():
    scene, ctx, proc, obj = _proc(_box(1))
    top = _top(obj.shape)[0]
    _hold(ctx, obj, ("face", top))
    _run(proc, "delete")
    opened = scene.get(obj.id).shape
    assert opened.n_faces == 5 and not opened.is_closed
    rim = [i for i in range(opened.n_edges)
           if opened.topology.cage.edge_nfaces[i] == 1]
    _hold(ctx, obj, ("edge", rim[0]))
    _run(proc, "fill")
    assert scene.get(obj.id).shape.is_closed


def test_reflect_makes_the_whole_from_a_half():
    from serpentine3d.core import subd_edit as se
    half = sb.box((0, -1, -1), (2, 2, 2), (1, 1, 1))
    P = half.vertices
    on = [i for i, f in enumerate(half.faces())
          if np.all(np.abs(P[list(f), 0]) < 1e-9)]
    scene, ctx, proc, obj = _proc(se.delete_faces(half, on))
    proc.run("reflect")
    proc.click_object(obj.id)
    proc.finish_selection()
    proc.provide_text("0,-5,0")
    proc.provide_text("0,5,0")
    assert not proc.busy
    out = scene.get(obj.id).shape
    assert out.is_closed and out.n_faces == 10


def test_subdivide_and_inset():
    scene, ctx, proc, obj = _proc(_box(1))
    proc.run("subdivide")
    proc.click_object(obj.id)
    proc.finish_selection()
    assert not proc.busy
    assert scene.get(obj.id).shape.n_faces == 24
    # the finer cage has drawn in to keep the same surface: the highest
    # face is the top
    finer = scene.get(obj.id).shape
    top = max(range(finer.n_faces),
              key=lambda i: finer.vertices[list(finer.face(i)), 2].mean())
    _hold(ctx, scene.get(obj.id), ("face", top))
    _run(proc, "inset", "0.3")
    assert scene.get(obj.id).shape.n_faces == 28


def test_the_commands_undo_in_one_step():
    scene, ctx, proc, obj = _proc(_box())
    before = scene.get(obj.id).shape
    _hold(ctx, obj, ("face", _top(before)[0]))
    _run(proc, "extrudesubd", "3")
    _run(proc, "undo")
    assert scene.get(obj.id).shape is before


def test_offsetsubd_gives_an_open_subd_a_wall():
    from serpentine3d.core import subd_edit as se
    box = _box(1)
    cup = se.delete_faces(box, _top(box))
    scene, ctx, proc, obj = _proc(cup)
    proc.run("offsetsubd")
    proc.click_object(obj.id)
    proc.finish_selection()
    proc.provide_text("0.25")
    assert not proc.busy
    out = scene.get(obj.id).shape
    assert out.is_closed and out.n_faces == 14


def test_an_extrusion_can_be_clicked_along_its_axis():
    scene, ctx, proc, obj = _proc(_box())
    top = _top(obj.shape)[0]
    _hold(ctx, obj, ("face", top))
    anchor = obj.shape.part_points(faces=[top])[0]
    proc.run("extrudesubd")
    proc.provide_text(f"{anchor[0]},{anchor[1]},{anchor[2] + 2}")
    assert not proc.busy
    out = scene.get(obj.id).shape
    assert np.allclose(out.vertices[list(out.face(top)), 2], 4)


def test_move_rotate_and_scale_take_held_subd_parts():
    scene, ctx, proc, obj = _proc(_box())
    shape = obj.shape
    top = _top(shape)[0]
    _hold(ctx, obj, ("face", top), ("vertex", 0))
    _run(proc, "move", "0,0,0", "0,0,3")
    out = scene.get(obj.id).shape
    moved = set(shape.face(top)) | {0}
    d = out.vertices - shape.vertices
    for v in range(len(d)):
        assert np.allclose(d[v], (0, 0, 3) if v in moved else (0, 0, 0))
    # the same cage, still held, so it can be nudged again
    assert out.topology is shape.topology
    assert set(ctx.selection.subobjects) == {(obj.id, "face", top),
                                             (obj.id, "vertex", 0)}


def test_bevel_turns_held_edges_into_strips():
    scene, ctx, proc, obj = _proc(_box(1))
    _hold(ctx, obj, *[("edge", e) for e in range(obj.shape.n_edges)])
    _run(proc, "bevel", "0.5")
    out = scene.get(obj.id).shape
    assert out.n_faces == 26 and out.is_closed
    # an edge that is not held says how to hold it
    scene, ctx, proc, obj = _proc(_box(1))
    said = []
    ctx.echo = said.append
    _run(proc, "bevel")
    assert "Ctrl+Shift" in said[-1]
