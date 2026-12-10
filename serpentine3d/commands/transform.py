"""Transform commands: move, copy, rotate, scale, mirror, array."""

from ..core import geometry as g
from ..core.tessellate import copies_of, each_moved
from ..utils import math3d
from .base import (
    IntReq, NumberReq, OptionReq, PointReq, SelectReq, command,
)


def _ghost(objs, fn):
    """Compound preview of every object transformed by fn(shape)."""
    from ..core.picture import PictureShape
    from ..core.text_object import TextPreview, TextShape
    shapes = [fn(o.shape) for o in objs]
    if len(shapes) == 1 and isinstance(shapes[0], (PictureShape, TextShape)):
        return shapes[0]
    compound = g.make_compound([s.face() if isinstance(s, PictureShape)
                                else s for s in shapes])
    texts = [s for s in shapes if isinstance(s, TextShape)]
    return TextPreview(compound, texts) if texts else compound


def _sheet_ghost(ctx, picks, matrix, size: float = 1.0):
    """What `picks` on a sheet would look like put through `matrix`, as one
    shape to ghost: paper geometry as its shape, everything else as the
    lines it stands on (see `sheet_item_linework`). Worked out on copies,
    so nothing on the sheet moves to show it."""
    import copy
    from types import SimpleNamespace

    from ..core.layout import sheet_item_linework, transform_sheet_item
    from ..core.picture import PictureShape
    shapes = []
    for kind, obj in picks:
        if kind == "object":
            stand_in = SimpleNamespace(shape=obj.shape)
            transform_sheet_item(kind, stand_in, matrix, size, ctx.scene)
            shape = stand_in.shape
            shapes.append(shape.face() if isinstance(shape, PictureShape)
                          else shape)
            continue
        dup = copy.deepcopy(obj)
        transform_sheet_item(kind, dup, matrix, size, ctx.scene)
        for points, closed in sheet_item_linework(kind, dup, ctx.scene):
            pts = [(float(p[0]), float(p[1]), 0.0) for p in points]
            if len(pts) > 1:
                shapes.append(g.make_polyline(pts, closed=closed))
    return g.make_compound(shapes) if shapes else None


def _what_to_transform(ctx, prompt, **kw):
    """(held parts, objects) — whichever of the two is being used.

    Holding part of an object is a way of saying which part you mean, so
    when something is held it is what the command is for and there is
    nothing left to ask: putting the select prompt up anyway would throw it
    away, since a select prompt clears the selection to take its answer.
    That is what used to happen to everything except control points, and it
    left the whole object transformed instead of the part (#29).
    """
    held = ctx.held_parts()
    objs = [] if held else (yield SelectReq(prompt, keep=True, **kw))
    return held, objs


def _tangent_lines(ctx, held, through) -> tuple | None:
    """The lines a held control point can move along and keep its curve
    tangent to the curve its end runs on from (a blend's second point), laid
    through the point the move is taken from: moving along one of them
    moves the point along its tangent."""
    lines = []
    for obj_id, idxs in (held or {}).get("cv", {}).items():
        obj = ctx.scene.get(obj_id)
        if obj is None or obj.kind != "curve":
            continue
        others = [o.shape for o in ctx.scene.visible_objects()
                  if o.kind == "curve" and o.id != obj_id]
        guides = g.tangent_guides(obj.shape, others)
        for i in idxs:
            if i not in guides:
                continue
            along = tuple(float(c) for c in guides[i][1])
            if not any(abs(sum(a * b for a, b in zip(along, d))) > 1 - 1e-9
                       for _, d in lines):
                lines.append((tuple(through), along))
    return tuple(lines) or None


def _copy_choices(ctx, default="No"):
    """Copy=No/Yes, offered for whole objects only. A held face or edge is
    part of its object, so there is no copy to make of it: it is turned,
    scaled or mirrored where it is, and a chip saying otherwise would lie.
    Read before the select prompt, which lets go of what is held."""
    if ctx.held_parts():
        return {}
    return {"Copy": [default, "Yes" if default == "No" else "No"]}


def _preview_of(ctx, held, objs, fn, action=None):
    """Rebuild the pending parents without changing the scene or selection.

    Every candidate starts from the scene's unchanged shapes. Parts sharing
    a parent are combined in the same order as completion, and a refused
    parent is quietly left out of the ghost.
    """
    if not held:
        return _ghost(objs, fn)
    shapes = dict(ctx._moved_control_points(held.get("cv", {}), fn))
    for obj_id, parts in (held.get("subd") or {}).items():
        obj = ctx.scene.get(obj_id)
        if obj is not None:
            shapes[obj_id] = _subd_parts_moved(obj.shape, parts, fn)
    segments = held.get("segment") or {}
    at = _point_map(fn)
    for obj_id, idxs in segments.items():
        obj = ctx.scene.get(obj_id)
        if obj is None:
            continue
        try:
            shapes[obj_id] = g.transform_segments(
                shapes.get(obj_id, obj.shape), idxs, at)
        except g.GeometryError:
            continue
    faces = held.get("face") or {}
    edges = held.get("edge") or {}
    for obj_id in dict.fromkeys(list(faces) + list(edges)):
        obj = ctx.scene.get(obj_id)
        if obj is None:
            continue
        try:
            shape = shapes.get(obj_id, obj.shape)
            if action and action[0] == "move":
                # OCC can adjust input tolerances while drafting. A
                # preview must leave the scene's original BRep untouched.
                shape = g.copy_shape(shape)
            shapes[obj_id] = _solid_parts_shape(
                shape, faces.get(obj_id, []),
                edges.get(obj_id, []), fn, action)
        except g.GeometryError:
            continue
    return g.make_compound(list(shapes.values())) if shapes else None


def _subd_parts_moved(shape, parts, fn):
    """A Sub-D with the cage vertices under its held `parts` ((kind,
    index) pairs) put through `fn`."""
    import numpy as np
    by: dict = {}
    for kind, i in parts:
        by.setdefault("vertex" if kind == "cv" else kind, []).append(i)
    idx = shape.part_vertices(by.get("face", ()), by.get("edge", ()),
                              by.get("vertex", ()))
    V = shape.vertices.copy()
    if len(idx):
        moved = g.transform_points([tuple(p) for p in V[idx]], fn)
        V[idx] = np.asarray(moved, float)
    return shape.with_vertices(V)


def _point_map(fn):
    """`fn`, written for shapes, as the map it makes of bare positions."""
    return lambda p: g.transform_points([tuple(p)], fn)[0]


def _do(ctx, held, objs, fn, verb, tail="", action=None, matrix=None, *,
        copy: bool = False):
    """Apply `fn` to what is held, or to the objects, and say what happened.

    `fn` transforms a shape, which is all a whole object or a control point
    needs. A face or an edge of a solid is reshaped rather than carried, so
    those need to know which transform this is: `action` says, as
    ("move", delta), ("rotate", point, axis, degrees) or ("scale", factor).
    Without one they are left alone and said so, which beats transforming
    the whole solid behind your back. `matrix`, the 4x4 `fn` is, goes with
    each object's new shape (Scene.replace_shape's `moved`). When `copy`
    is True on whole objects, transformed copies are added alongside the
    originals and selected.
    """
    if held:
        _do_to_parts(ctx, held, fn, verb, tail, action)
        return
    if copy:
        groups: dict = {}
        made = [ctx.scene.add_copy(fn(o.shape), o, groups) for o in objs]
        ctx.select_result(made)
        ctx.echo(f"{verb} a copy of {len(made)} object(s){tail}.")
        return
    for o in objs:
        base = o.shape
        ctx.scene.replace_shape(o.id, fn(base), moved=None if matrix is None
                                else (base, matrix))
    ctx.select_result(objs)
    ctx.echo(f"{verb} {len(objs)} object(s){tail}.")


def _apply_paper_matrix(ctx, lv, picks, matrix, size: float = 1.0,
                        *, copy: bool = False) -> int:
    """Apply a 3x3 paper transform matrix to picked sheet items."""
    from ..core.layout import copy_sheet_item, transform_sheet_item
    lay = lv.layout
    done = 0
    for kind, obj in picks:
        if copy:
            obj = copy_sheet_item(lay, kind, obj)
            if obj is None:
                continue
        transform_sheet_item(kind, obj, matrix, size, ctx.scene)
        done += 1
    ctx.scene.notify("layouts")
    return done


def _do_to_parts(ctx, held, fn, verb, tail, action):
    """What is rebuilt is let go of, what is not stays held.

    A rebuilt solid or curve renumbers its faces and edges, so holding the
    old index afterwards would leave you holding something else. Anything
    refused was not touched, so it is still there to try another way on,
    which is the whole point of saying no rather than doing something else.
    """
    done, refused, keep = [], [], []
    kind = action[0] if action else None

    cvs = held.get("cv")
    if cvs:
        n = ctx.apply_to_control_points(cvs, fn)
        done.append(f"{n} control point(s)")

    # a Sub-D's held parts move the cage vertices under them, and stay held:
    # its faces, edges and vertices keep their numbers
    for obj_id, parts in (held.get("subd") or {}).items():
        obj = ctx.scene.get(obj_id)
        if obj is None:
            continue
        ctx.scene.replace_shape(obj_id,
                                _subd_parts_moved(obj.shape, parts, fn))
        keep += [(obj_id, k, i) for k, i in parts]
        done.append(f"{len(parts)} Sub-D part(s)")

    segments = held.get("segment")
    if segments:
        n = 0
        at = _point_map(fn)
        for obj_id, idxs in segments.items():
            obj = ctx.scene.get(obj_id)
            if obj is None:
                continue
            try:
                ctx.scene.replace_shape(
                    obj_id, g.transform_segments(obj.shape, idxs, at))
                n += len(idxs)
            except g.GeometryError as exc:
                refused.append(f"{obj.name}: {exc}")
                keep += [(obj_id, "edge", i) for i in idxs]
        if n:
            done.append(f"{n} curve segment(s)")

    # A solid's held faces and edges are one change, not a sequence: moving
    # one part tilts the faces beside it and carries the next some of the
    # way, so moving them in turn double counts (four rim edges up 5 made
    # a box 20 high). geometry.move_parts asks which corners move instead.
    faces = held.get("face") or {}
    edges = held.get("edge") or {}
    doing = verb.lower().rstrip("d")
    for obj_id in dict.fromkeys(list(faces) + list(edges)):
        obj = ctx.scene.get(obj_id)
        if obj is None:
            continue
        fidx = list(faces.get(obj_id, []))
        eidx = list(edges.get(obj_id, []))
        hold = ([(obj_id, "face", i) for i in fidx]
                + [(obj_id, "edge", i) for i in eidx])
        try:
            shape = _solid_parts_shape(obj.shape, fidx, eidx, fn,
                                       action, doing)
            ctx.scene.replace_shape(obj_id, shape)
            if kind != "setpt" and fidx and len(fidx) == len(g.faces_of(obj.shape)):
                done.append(f"{obj.name} (every face held)")
            elif kind in ("move", "setpt"):
                what = []
                if fidx:
                    what.append(f"{len(fidx)} face(s)")
                if eidx:
                    what.append(f"{len(eidx)} solid edge(s)")
                done.append(" and ".join(what))
            else:
                done.append("1 face")
        except g.GeometryError as exc:
            refused.append(f"{obj.name}: {exc}")
            keep += hold

    # control points keep their own indices through a move, so the
    # framework's habit of handing them back still holds for them
    ctx.result_subobjects = list(ctx.result_subobjects) + keep
    if done:
        ctx.echo(f"{verb} " + ", ".join(done) + tail + ".")
    for why in refused:
        ctx.echo(why + ".")
    if not done and not refused:
        ctx.echo("Nothing held could be transformed.")


def _solid_parts_shape(shape, fidx, eidx, fn, action, doing="transform"):
    """The same pure parent rebuild for a preview and a completed edit."""
    if action and action[0] == "setpt":
        return g.set_part_points(
            shape, list(fidx), list(eidx), tuple(action[1]), tuple(action[2]))
    if fidx and len(fidx) == len(g.faces_of(shape)):
        # A band holding every face means the whole parent, for any command.
        return fn(shape)
    if action and action[0] == "move":
        return g.move_parts(shape, fidx, eidx, tuple(action[1]))
    if eidx:
        raise g.GeometryError(
            f"an edge of a solid can be moved, but not {doing}d")
    if len(fidx) > 1:
        # Turning faces in turn would double count shared corners.
        raise g.GeometryError(f"{doing} one face at a time")
    return _face_by_action(shape, fidx[0], action)


def _face_by_action(shape, index, action):
    """One face of a solid put through whichever transform this is."""
    if not action:
        raise g.GeometryError(
            "a face of a solid can be moved, turned or scaled, "
            "but not by this command")
    what = action[0]
    if what == "move":
        return g.move_parts(shape, [index], [], tuple(action[1]))
    if what == "rotate":
        import numpy as np
        _what, point, axis, degrees = action
        normal = np.asarray(g.face_normal(g.faces_of(shape)[index]), float)
        normal = normal / (np.linalg.norm(normal) or 1.0)
        along = np.asarray(axis, float)
        along = along / (np.linalg.norm(along) or 1.0)
        if abs(float(np.dot(normal, along))) > 0.999:
            # turning a plane about its own normal leaves the same plane, so
            # the solid would come back unchanged and the message would be a
            # lie. The gumball does not draw that ring for the same reason.
            raise g.GeometryError(
                "this face lies square to the axis, so turning it about "
                "that axis would not change it")
        return g.tilt_face(shape, index, tuple(point), tuple(axis),
                           float(degrees))
    if what == "scale":
        return g.scale_face(shape, index, float(action[1]))
    raise g.GeometryError(
        "a face of a solid cannot be changed by this command")


def _move_on_paper(ctx, lv):
    """Move what is picked on a sheet, in paper millimetres.

    A corner takes the two edges that meet at it, so `move` reshapes a frame
    from typed coordinates exactly as dragging its grip does. With no corner
    picked, whole sheet items travel instead. The model is untouched either
    way — nothing here is model space.
    """
    if not lv.corners and not lv.selected:
        ctx.echo("Nothing is picked on this sheet — click the geometry, a "
                 "detail frame, an annotation or a corner grip first.")
        return
    what = "corner" if lv.corners else "sheet item"
    p1 = yield PointReq(f"Point to move the {what} from")
    p2 = yield PointReq("Point to move to", rubber_from=p1)
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    moved = lv.move_corners(dx, dy) if lv.corners else \
        lv.move_selected(dx, dy)
    ctx.echo(f"Moved {moved} {what}(s) by {dx:g}, {dy:g} mm on the sheet.")


@command("move", aliases=("m",), space="any",
         per_run_options=("Vertical",))
def cmd_move(ctx):
    """Move objects from one point to another."""
    lv = ctx.sheet_view()
    if lv is not None:
        yield from _move_on_paper(ctx, lv)
        return
    choices = {"Vertical": ["No", "Yes"]}
    held, objs = yield from _what_to_transform(
        ctx, "Select objects to move", choices=choices)
    p1 = yield PointReq("Point to move from", choices=choices)
    # Keep the plane of the base point even if the target is picked in a
    # different pane, or Vertical is enabled after the base was chosen.
    normal = tuple(float(c) for c in ctx.cplane.normal)

    def _offset(p):
        off = tuple(b - a for a, b in zip(p1, p))
        if ctx.opt("Vertical", "No") == "Yes":
            distance = sum(c * n for c, n in zip(off, normal))
            return tuple(distance * n for n in normal)
        return off

    def _preview(p):
        offset = _offset(p)
        return _preview_of(ctx, held, objs, lambda s: g.translate(s, offset),
                           action=("move", offset))

    def _constraints():
        axis = (p1, normal) if ctx.opt("Vertical", "No") == "Yes" else None
        target.axis_lock = axis
        target.number_from = axis

    target = PointReq("Point to move to (click, or type a distance)",
                      rubber_from=p1, choices=choices, preview_fn=_preview,
                      option_changed=_constraints,
                      guides=_tangent_lines(ctx, held, p1))
    _constraints()
    p2 = yield target
    offset = _offset(p2)
    _do(ctx, held, objs, lambda s: g.translate(s, offset), "Moved",
        action=("move", offset), matrix=math3d.translation(offset))


def _copy_on_paper(ctx, lv):
    """Copy what is picked on a sheet, in paper millimetres.

    Whole items only, unlike `move`: a corner grip is a way of reshaping the
    frame it belongs to, and a corner on its own is not something there can be
    two of. The originals stay picked, so every repeat is measured from the
    same thing rather than from the copy before it.
    """
    if not lv.selected:
        ctx.echo("Nothing is picked on this sheet — click the geometry, a "
                 "detail frame or an annotation first.")
        return
    items = len(lv.selected)
    p1 = yield PointReq("Point to copy the sheet item from")
    count = 0
    while True:
        p2 = yield PointReq("Point to copy to (Enter to finish)",
                            rubber_from=p1, allow_empty=count > 0)
        if p2 is None:
            break
        lv.copy_selected(p2[0] - p1[0], p2[1] - p1[1])
        count += 1
    ctx.echo(f"Copied {items} sheet item(s) {count} time(s).")


@command("copy", aliases=("co", "cp"), space="any",
         per_run_options=("Vertical",))
def cmd_copy(ctx):
    """Copy objects from one point to as many others as you click."""
    lv = ctx.sheet_view()
    if lv is not None:
        yield from _copy_on_paper(ctx, lv)
        return
    choices = {"Vertical": ["No", "Yes"]}
    objs = yield SelectReq("Select objects to copy", choices=choices,
                           keep=True)
    p1 = yield PointReq("Point to copy from", choices=choices)
    normal = tuple(float(c) for c in ctx.cplane.normal)

    def _offset(p):
        off = tuple(b - a for a, b in zip(p1, p))
        if ctx.opt("Vertical", "No") == "Yes":
            distance = sum(c * n for c, n in zip(off, normal))
            return tuple(distance * n for n in normal)
        return off

    def _preview(p):
        return _ghost(objs, lambda s: g.translate(s, _offset(p)))

    def _constraints():
        axis = (p1, normal) if ctx.opt("Vertical", "No") == "Yes" else None
        target.axis_lock = axis
        target.number_from = axis

    count = 0
    while True:
        target = PointReq("Point to copy to (Enter to finish)",
                          rubber_from=p1, choices=choices,
                          allow_empty=count > 0, preview_fn=_preview,
                          option_changed=_constraints)
        _constraints()
        p2 = yield target
        if p2 is None:
            break
        offset = _offset(p2)
        groups: dict = {}               # this copy's own groups
        for o in objs:
            ctx.scene.add_copy(g.translate(o.shape, offset), o, groups)
        count += 1
    ctx.select_result(objs)
    ctx.echo(f"Copied {len(objs)} object(s) {count} time(s).")


@command("rotate", aliases=("ro",), space="any",
         per_run_options=("Copy",))
def cmd_rotate(ctx):
    """Rotate objects around the CPlane normal.

    Type an angle, or pick a reference direction and drag it to its new
    heading (live preview)."""
    import math

    import numpy as np
    lv = ctx.sheet_view()
    if lv is not None:
        # everything picked turns (#36); paper geometry and pictures are
        # the ones a preview can show while the angle is being dragged
        picks = list(lv.selected)
        if not picks:
            ctx.echo("Nothing picked on the sheet: click geometry, a detail "
                     "frame or an annotation first.")
            return
        objs = [obj for kind, obj in picks if kind == "object"]
        held = []
        copy_choices = {"Copy": ["No", "Yes"]}
    else:
        copy_choices = _copy_choices(ctx)
        held, objs = yield from _what_to_transform(
            ctx, "Select objects to rotate", choices=copy_choices)
    center = yield PointReq("Center of rotation", choices=copy_choices)
    axis = (0.0, 0.0, 1.0) if lv is not None else tuple(ctx.cplane.normal)
    ref = yield PointReq("Angle in degrees, or first reference point",
                         rubber_from=center, allow_number=True,
                         choices=copy_choices)
    if isinstance(ref, float):
        angle = ref
    else:
        v1 = np.subtract(ref, center)
        if np.linalg.norm(v1) < 1e-12:
            ctx.echo("Reference point is on the center — cancelled.")
            return

        def _angle(p):
            v2 = np.subtract(p, center)
            n = np.asarray(axis, float)
            return math.degrees(math.atan2(
                float(np.dot(np.cross(v1, v2), n)), float(np.dot(v1, v2))))

        def _preview(p):
            a = p if isinstance(p, float) else _angle(p)
            return _preview_of(ctx, held, objs,
                               lambda s: g.rotate(s, center, axis, a),
                               action=("rotate", center, axis, a))

        p2 = yield PointReq("Angle, or second reference point",
                            rubber_from=center, allow_number=True,
                            choices=copy_choices, preview_fn=_preview)
        angle = p2 if isinstance(p2, float) else _angle(p2)
    copy = ctx.opt("Copy", "No") == "Yes"
    if lv is not None:
        a = math.radians(angle)
        turn = np.array([[math.cos(a), -math.sin(a)],
                         [math.sin(a), math.cos(a)]])
        pivot = np.array([float(center[0]), float(center[1])])
        matrix = np.eye(3)
        matrix[:2, :2] = turn
        matrix[:2, 2] = pivot - turn @ pivot
        done = _apply_paper_matrix(ctx, lv, picks, matrix, 1.0, copy=copy)
        verb = "Rotated a copy of" if copy else "Rotated"
        ctx.echo(f"{verb} {done} sheet item(s) by {angle:g} degrees.")
    else:
        _do(ctx, held, objs, lambda s: g.rotate(s, center, axis, angle),
            "Rotated", f" by {angle:g} degrees",
            action=("rotate", center, axis, angle),
            matrix=math3d.rotation(center, axis, angle), copy=copy)


def _scale_on_paper(ctx, lv, one_way: bool):
    """Scale what is picked on a sheet, in paper millimetres (#36).

    `scale` and `scale2d` are the same thing on paper, the sheet being a
    plane: a uniform scale, text and offsets growing with it. `scale1d`
    stretches along one direction and leaves text and dimensions their
    size. A detail's frame scales and its drawing scale stays, locked or
    not.
    """
    import math

    import numpy as np
    copy_choices = {"Copy": ["No", "Yes"]}
    picks = list(lv.selected)
    if not picks:
        ctx.echo("Nothing picked on the sheet: click geometry, a detail "
                 "frame or an annotation first.")
        return
    base = yield PointReq("Base point", choices=copy_choices)
    ref = yield PointReq("Scale factor, or first reference point",
                         rubber_from=base, allow_number=True,
                         choices=copy_choices)
    bx, by = float(base[0]), float(base[1])
    if isinstance(ref, float):
        factor = ref
        aim = ctx.aim_direction() if one_way else None
        axis = (aim[1][0], aim[1][1]) if aim is not None else (1.0, 0.0)
    else:
        axis = (float(ref[0]) - bx, float(ref[1]) - by)
        d0 = math.hypot(*axis)
        if d0 < 1e-12:
            ctx.echo("Reference point is on the base point — cancelled.")
            return
        p2 = yield PointReq("Second reference point (or type factor)",
                            rubber_from=base, allow_number=True,
                            choices=copy_choices)
        if isinstance(p2, float):
            factor = p2
        elif one_way:
            # how far along the axis the pick lands, against the reference
            factor = ((float(p2[0]) - bx) * axis[0]
                      + (float(p2[1]) - by) * axis[1]) / (d0 * d0)
        else:
            factor = math.hypot(float(p2[0]) - bx, float(p2[1]) - by) / d0
    if abs(factor) < 1e-9:
        ctx.echo("Zero scale factor — cancelled.")
        return
    if one_way:
        a = np.asarray(axis, float)
        a /= np.linalg.norm(a) or 1.0
        linear = np.eye(2) + (factor - 1.0) * np.outer(a, a)
        size = 1.0
    else:
        linear = np.eye(2) * factor
        size = factor
    matrix = np.eye(3)
    matrix[:2, :2] = linear
    matrix[:2, 2] = np.array([bx, by]) - linear @ np.array([bx, by])
    copy = ctx.opt("Copy", "No") == "Yes"
    done = _apply_paper_matrix(ctx, lv, picks, matrix, size, copy=copy)
    how = " along one direction" if one_way else ""
    verb = "Scaled a copy of" if copy else "Scaled"
    ctx.echo(f"{verb} {done} sheet item(s) by {factor:g}{how}.")


@command("scale", aliases=("sc",), space="any",
         per_run_options=("Copy",))
def cmd_scale(ctx):
    """Scale about a base point, by a factor or by dragging a reference.

    Type a factor, or grab a reference point and drag it to its new
    position (live preview)."""
    import math
    lv = ctx.sheet_view()
    if lv is not None:
        yield from _scale_on_paper(ctx, lv, one_way=False)
        return
    copy_choices = _copy_choices(ctx)
    held, objs = yield from _what_to_transform(
        ctx, "Select objects to scale", choices=copy_choices)
    center = yield PointReq("Base point", choices=copy_choices)
    ref = yield PointReq("Scale factor, or first reference point",
                         rubber_from=center, allow_number=True,
                         choices=copy_choices)
    if isinstance(ref, float):
        factor = ref
    else:
        d0 = math.dist(center, ref)
        if d0 < 1e-12:
            ctx.echo("Reference point is on the base point — cancelled.")
            return

        def _factor(p):
            return p if isinstance(p, float) else math.dist(center, p) / d0

        def _preview(p):
            f = _factor(p)
            if f < 1e-9:
                return None
            return _preview_of(ctx, held, objs,
                               lambda s: g.scale(s, center, f),
                               action=("scale", f))

        p2 = yield PointReq("Second reference point (drag to scale)",
                            rubber_from=center, allow_number=True,
                            choices=copy_choices, preview_fn=_preview)
        factor = _factor(p2)
    if abs(factor) < 1e-9:
        ctx.echo("Zero scale factor — cancelled.")
        return
    _do(ctx, held, objs, lambda s: g.scale(s, center, factor),
        "Scaled", f" by {factor:g}", action=("scale", factor),
        matrix=math3d.scaling(center, factor),
        copy=(ctx.opt("Copy", "No") == "Yes"))


@command("scalenu", per_run_options=("Copy",), label="Scale non-uniform")
def cmd_scale_nu(ctx):
    """Scale by a different amount along each axis.

    Type the three factors, or grab a reference point and drag it to where
    it should end up (live preview either way)."""
    copy_choices = _copy_choices(ctx)
    held, objs = yield from _what_to_transform(
        ctx, "Select objects to scale (non-uniform)", choices=copy_choices)
    center = yield PointReq("Base point", choices=copy_choices)

    def _apply(s, factors):
        return g.scale(s, center, 1.0, factors=factors)

    def _preview(factors):
        if not all(abs(f) > 1e-9 for f in factors):
            return None
        return _preview_of(ctx, held, objs, lambda s: _apply(s, factors))

    ref = yield PointReq("X factor, or first reference point",
                         rubber_from=center, allow_number=True,
                         choices=copy_choices,
                         preview_fn=lambda v: _preview((v, 1.0, 1.0)))
    if isinstance(ref, float):
        sx = ref
        sy = yield NumberReq("Y factor", default=1.0, choices=copy_choices,
                             preview_fn=lambda v: _preview((sx, v, 1.0)))
        sz = yield NumberReq("Z factor", default=1.0, choices=copy_choices,
                             preview_fn=lambda v: _preview((sx, sy, v)))
        factors = (sx, sy, sz)
    else:
        span = [r - c for c, r in zip(center, ref)]
        if all(abs(d) < 1e-12 for d in span):
            ctx.echo("Reference point is on the base point — cancelled.")
            return

        def _factors(p):
            # Per axis, and only where the reference point gave one a
            # length to be a ratio of: an axis it does not move along is
            # not being asked about, so it keeps its size.
            return tuple((c - b) / d if abs(d) > 1e-9 else 1.0
                         for b, d, c in zip(center, span, p))

        p2 = yield PointReq("Second reference point (drag to scale)",
                            rubber_from=center, choices=copy_choices,
                            preview_fn=lambda p: _preview(_factors(p)))
        factors = _factors(p2)
    if not all(abs(f) > 1e-9 for f in factors):
        ctx.echo("Zero scale factor — cancelled.")
        return
    _do(ctx, held, objs, lambda s: _apply(s, factors), "Scaled",
        " by " + " × ".join(f"{f:g}" for f in factors),
        matrix=math3d.scaling(center, factors),
        copy=(ctx.opt("Copy", "No") == "Yes"))


def _mirror_on_paper(ctx, lv):
    """Mirror what is picked on a sheet across a line on the paper (#36).

    Kept or not, as in the model. A kept original stays exactly where it
    was and the mirror is a copy.
    """
    import math

    import numpy as np
    mirror_choices = {"Copy": ["Yes", "No"]}
    picks = list(lv.selected)
    if not picks:
        ctx.echo("Nothing picked on the sheet: click geometry, a detail "
                 "frame or an annotation first.")
        return
    p1 = yield PointReq("Start of mirror line", choices=mirror_choices)
    a = np.array([float(p1[0]), float(p1[1])])

    def _reflection(p):
        """The paper map mirroring across p1-p, or None for no line."""
        d = np.array([float(p[0]), float(p[1])]) - a
        if math.hypot(*d) < 1e-9:
            return None
        d /= np.linalg.norm(d)
        reflect = 2.0 * np.outer(d, d) - np.eye(2)
        matrix = np.eye(3)
        matrix[:2, :2] = reflect
        matrix[:2, 2] = a - reflect @ a
        return matrix

    def _preview(p):
        matrix = _reflection(p)
        return None if matrix is None else _sheet_ghost(ctx, picks, matrix)

    p2 = yield PointReq("End of mirror line", rubber_from=p1,
                        choices=mirror_choices, preview_fn=_preview)
    matrix = _reflection(p2)
    if matrix is None:
        ctx.echo("The mirror line has no length — cancelled.")
        return
    done = _apply_paper_matrix(ctx, lv, picks, matrix, 1.0,
                               copy=(ctx.opt("Copy", "Yes") == "Yes"))
    ctx.echo(f"Mirrored {done} sheet item(s).")


@command("mirror", aliases=("mi",), space="any",
         per_run_options=("Copy",))
def cmd_mirror(ctx):
    """Mirror objects across a line you draw, as a copy or in place."""
    lv = ctx.sheet_view()
    if lv is not None:
        yield from _mirror_on_paper(ctx, lv)
        return
    mirror_choices = _copy_choices(ctx, default="Yes")
    held, objs = yield from _what_to_transform(
        ctx, "Select objects to mirror", choices=mirror_choices)
    p1 = yield PointReq("Start of mirror line", choices=mirror_choices)

    def _mirror_normal(p):
        import numpy as np
        line = np.subtract(p, p1)
        normal = np.cross(ctx.cplane.normal, line)
        if np.linalg.norm(normal) < 1e-12:
            normal = np.asarray(ctx.cplane.xdir)
        return tuple(float(c) for c in normal)

    def _preview(p):
        n = _mirror_normal(p)
        return _preview_of(ctx, held, objs, lambda s: g.mirror(s, p1, n))

    p2 = yield PointReq("End of mirror line", rubber_from=p1,
                        choices=mirror_choices, preview_fn=_preview)
    # mirror across the plane through the picked line, perpendicular to
    # the construction plane
    normal = _mirror_normal(p2)
    # Copy=Yes keeps the original, and was asked with the line. Held parts
    # are mirrored where they are: a control point is part of a curve, and
    # a spare copy of a corner on its own is not something a curve can have.
    _do(ctx, held, objs, lambda s: g.mirror(s, p1, normal), "Mirrored",
        matrix=math3d.reflection(p1, normal),
        copy=(ctx.opt("Copy", "Yes") == "Yes"))


@command("arraypolar", label="Polar array")
def cmd_array_polar(ctx):
    """Copy objects round a centre point, evenly spaced over an angle."""
    objs = yield SelectReq("Select objects to array")
    center = yield PointReq("Center of polar array")
    # the ring lies on the plane you are working on, so an array laid out in
    # a Front pane stays in that pane instead of swinging away behind it
    axis = tuple(float(a) for a in ctx.cplane.normal)

    def _ring(count, total):
        step = total / (count if abs(total - 360.0) < 1e-9 else count - 1)
        return g.make_compound(
            [g.rotate(o.shape, center, axis, step * i)
             for i in range(1, count) for o in objs])

    count = yield IntReq("Number of items", default=6, minimum=2,
                         preview_fn=lambda v: _ring(v, 360.0))
    total = yield NumberReq("Angle to fill (degrees)", default=360.0,
                            preview_fn=lambda v: _ring(count, v))
    step = total / (count if abs(total - 360.0) < 1e-9 else count - 1)
    n = 0
    with ctx.scene.batched():           # one notification, not one a copy
        for i in range(1, count):
            groups: dict = {}           # each item's own groups
            for o in objs:
                ctx.scene.add_copy(
                    g.rotate(o.shape, center, axis, step * i), o, groups)
                n += 1
    ctx.echo(f"Created {n} arrayed object(s) around {center}.")


@command("arraypath", aliases=("arraycrv",), label="Array along curve")
def cmd_array_path(ctx):
    """Space copies of objects evenly along a curve."""
    objs = yield SelectReq("Select objects to array")
    paths = yield SelectReq("Select path curve", kinds=("curve",),
                            max_count=1, allow_preselected=False)
    count = yield IntReq("Number of items", default=6, minimum=2)
    how = yield OptionReq("Orientation",
                          options=["Freeform", "Roadlike", "None"],
                          default="Freeform")
    base = yield PointReq("Base point on the object(s)")
    frames = g.sample_curve_frames(paths[0].shape, count)
    # Roadlike's idea of up is the plane you are working on, so a path
    # arrayed in the Front pane keeps its copies standing on that plane
    # rather than on the world's floor.
    up = tuple(float(a) for a in ctx.cplane.normal)
    n = 0
    with ctx.scene.batched():           # one notification, not one a copy
        for frame in frames:
            placement = _path_placement(frames[0], frame, base, how, up)
            if placement is None:       # the copy that lands on the original
                continue
            groups: dict = {}           # each item's own groups
            for o in objs:
                ctx.scene.add_copy(g.apply_matrix(o.shape, placement), o,
                                   groups)
                n += 1
    ctx.echo(f"Placed {n} object(s) along {paths[0].name}.")


def _path_placement(first, frame, base, how, up):
    """Where one arrayed copy goes, as a 4x4, or None if it would not move.

    Turn it from the frame at the head of the path to the frame here, about
    the base point, then set the base point down on the curve. Doing it in
    that order is what keeps the base point exactly on its sample: the
    rotation happens around the base, so it cannot drag the object off.
    """
    import numpy as np

    if how == "Freeform":
        rot = _axes(frame[1], frame[2]) @ _axes(first[1], first[2]).T
    elif how == "Roadlike":
        rot = _yaw_between(first[1], frame[1], up)
    else:
        rot = np.eye(3)
    m = np.eye(4)
    m[:3, :3] = rot
    m[:3, 3] = np.asarray(frame[0], float) - rot @ np.asarray(base, float)
    if np.allclose(m, np.eye(4), atol=1e-12):
        return None
    return m


def _axes(tangent, up):
    """The frame as a rotation matrix: its columns are where x, y and z end
    up, so B_here @ B_start.T is the turn from one frame to the other."""
    import numpy as np

    t = np.asarray(tangent, float)
    u = np.asarray(up, float)
    return np.column_stack([t, u, np.cross(t, u)])


def _yaw_between(t0, t1, up):
    """The part of the turn that happens in plan. Both tangents are flattened
    onto the plane `up` is normal to, and what is left is a rotation about
    `up` alone: the copy swings to follow the path but never leans with it.
    A tangent pointing straight up has no plan direction to follow, so that
    stretch of the path leaves the copy facing the way it was."""
    import numpy as np

    n = np.asarray(up, float)
    n = n / np.linalg.norm(n)
    flat = []
    for t in (t0, t1):
        v = np.asarray(t, float)
        v = v - float(np.dot(v, n)) * n
        norm = np.linalg.norm(v)
        if norm < 1e-9:
            return np.eye(3)
        flat.append(v / norm)
    return _rotation_between(flat[0], flat[1])


@command("array")
def cmd_array(ctx):
    """Copy objects into a grid of rows and columns."""
    objs = yield SelectReq("Select objects to array")
    nx = yield IntReq("Count X", default=2, minimum=1)
    ny = yield IntReq("Count Y", default=1, minimum=1)

    def _grid(dx, dy):
        # The objects' own meshes moved into place, not the copies built:
        # this runs every time the mouse moves. With one spacing still to
        # come the rows or columns fall on top of each other, and on the
        # original, so each place is only drawn once.
        offsets = dict.fromkeys((i * dx, j * dy, 0.0)
                                for i in range(nx) for j in range(ny))
        offsets.pop((0.0, 0.0, 0.0), None)
        return copies_of([o.mesh for o in objs], list(offsets))

    from . import dragging
    from .base import PointReq
    # spacing is centre to centre, so the drag starts at the centre of what
    # is selected: wherever the cursor lands is where the next copy lands
    centre = dragging.middle(objs)
    xdir, ydir = tuple(ctx.cplane.xdir), tuple(ctx.cplane.ydir)
    read_x = dragging.signed_along(centre, xdir)
    read_y = dragging.signed_along(centre, ydir)

    dx = read_x((yield PointReq("Spacing X (click, or type a number)",
                                axis_lock=(centre, xdir),
                                number_from=(centre, xdir),
                                rubber_from=centre,
                                preview_fn=lambda p: _grid(read_x(p), 0.0))))
    dy = 0.0
    if ny > 1:
        dy = read_y((yield PointReq(
            "Spacing Y (click, or type a number)",
            axis_lock=(centre, ydir), number_from=(centre, ydir),
            rubber_from=centre,
            preview_fn=lambda p: _grid(dx, read_y(p)))))
    n = 0
    # One notification for the array, not one per copy: the counts are typed
    # by the user and 40x40 is an ordinary thing to type. See Scene.batched.
    with ctx.scene.batched():
        for i in range(nx):
            for j in range(ny):
                if i == 0 and j == 0:
                    continue
                groups: dict = {}       # each item's own groups
                for o in objs:
                    ctx.scene.add_copy(
                        g.translate(o.shape, (i * dx, j * dy, 0)), o, groups)
                    n += 1
    ctx.echo(f"Created {n} arrayed object(s).")


def _rotation_between(v1, v2):
    """3x3 rotation taking direction v1 to v2 (numpy, Rodrigues)."""
    import numpy as np
    a = np.asarray(v1, float)
    b = np.asarray(v2, float)
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    s = float(np.linalg.norm(v))
    if s < 1e-12:
        if c > 0:
            return np.eye(3)
        # antiparallel: rotate pi about any axis perpendicular to a
        perp = np.cross(a, [1.0, 0.0, 0.0])
        if np.linalg.norm(perp) < 1e-9:
            perp = np.cross(a, [0.0, 1.0, 0.0])
        perp = perp / np.linalg.norm(perp)
        return 2.0 * np.outer(perp, perp) - np.eye(3)
    k = v / s
    kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    angle = float(np.arctan2(s, c))
    import math
    return (np.eye(3) + math.sin(angle) * kx
            + (1 - math.cos(angle)) * (kx @ kx))


def _frame(p1, p2, p3):
    """Orthonormal basis from three points (x along p1->p2)."""
    import numpy as np
    x = np.asarray(p2, float) - np.asarray(p1, float)
    nx = np.linalg.norm(x)
    if nx < 1e-12:
        raise g.GeometryError("Reference points coincide")
    x = x / nx
    v = np.asarray(p3, float) - np.asarray(p1, float)
    z = np.cross(x, v)
    nz = np.linalg.norm(z)
    if nz < 1e-12:
        raise g.GeometryError("Points are collinear")
    z = z / nz
    return np.column_stack([x, np.cross(z, x), z])


def _similarity(rot3, scale, src_origin, dst_origin):
    """4x4 taking src_origin to dst_origin with rotation and scale."""
    import numpy as np
    A = rot3 * float(scale)
    M = np.eye(4)
    M[:3, :3] = A
    M[:3, 3] = np.asarray(dst_origin, float) - A @ np.asarray(src_origin,
                                                              float)
    return M


def _place(ctx, objs, matrix, copy: bool):
    made = []
    groups: dict = {}
    for o in objs:
        shape = g.apply_matrix(o.shape, matrix)
        if copy:
            made.append(ctx.scene.add_copy(shape, o, groups))
        else:
            ctx.scene.replace_shape(o.id, shape, moved=(o.shape, matrix))
            made.append(o)
    return made


@command("orient", aliases=("o2",), per_run_options=("Copy",))
def cmd_orient(ctx):
    """Remap objects from two reference points to two target points.

    Rotation plus translation. Scale=Yes also matches the point spacing."""
    import math

    import numpy as np
    orient_choices = {"Copy": ["No", "Yes"], "Scale": ["No", "Yes"]}
    objs = yield SelectReq("Select objects to orient", keep=True,
                           choices=orient_choices)
    r1 = yield PointReq("First reference point", choices=orient_choices)
    r2 = yield PointReq("Second reference point", rubber_from=r1,
                        choices=orient_choices)
    t1 = yield PointReq("First target point", rubber_from=r1,
                        choices=orient_choices)

    def _matrix(t2):
        v1 = np.subtract(r2, r1)
        v2 = np.subtract(t2, t1)
        if np.linalg.norm(v1) < 1e-12 or np.linalg.norm(v2) < 1e-12:
            raise g.GeometryError("Reference points coincide")
        s = (np.linalg.norm(v2) / np.linalg.norm(v1)
             if ctx.opt("Scale", "No") == "Yes" else 1.0)
        return _similarity(_rotation_between(v1, v2), s, r1, t1)

    def _preview(p):
        m = _matrix(p)
        return _ghost(objs, lambda s: g.apply_matrix(s, m))

    t2 = yield PointReq("Second target point", rubber_from=t1,
                        choices=orient_choices, preview_fn=_preview)
    copy = ctx.opt("Copy", "No") == "Yes"
    made = _place(ctx, objs, _matrix(t2), copy)
    ctx.select_result(made)
    verb = "Oriented a copy of" if copy else "Oriented"
    ctx.echo(f"{verb} {len(made)} object(s)"
             + (" (scaled to fit)." if ctx.opt("Scale", "No") == "Yes"
                else "."))


@command("orient3pt", aliases=("o3",), per_run_options=("Copy",),
         label="Orient 3 points")
def cmd_orient3pt(ctx):
    """Remap objects from three reference points to three target points
    (full 3D reorientation)."""
    copy_choices = {"Copy": ["No", "Yes"]}
    objs = yield SelectReq("Select objects to orient", keep=True,
                           choices=copy_choices)
    r1 = yield PointReq("First reference point", choices=copy_choices)
    r2 = yield PointReq("Second reference point", rubber_from=r1,
                        choices=copy_choices)
    r3 = yield PointReq("Third reference point", rubber_from=r2,
                        choices=copy_choices)

    def _slide(p):
        # the first target only settles where the objects go, not how they
        # turn — so show them sliding across, and let the next two pick up
        # the rotation
        shift = tuple(a - b for a, b in zip(p, r1))
        return _ghost(objs, lambda s: g.translate(s, shift))

    t1 = yield PointReq("First target point",
                        choices=copy_choices,
                        preview_fn=_slide)
    t2 = yield PointReq("Second target point", rubber_from=t1,
                        choices=copy_choices)

    def _matrix(t3):
        rot = _frame(t1, t2, t3) @ _frame(r1, r2, r3).T
        return _similarity(rot, 1.0, r1, t1)

    def _preview(p):
        m = _matrix(p)
        return _ghost(objs, lambda s: g.apply_matrix(s, m))

    t3 = yield PointReq("Third target point", rubber_from=t2,
                        choices=copy_choices, preview_fn=_preview)
    copy = ctx.opt("Copy", "No") == "Yes"
    made = _place(ctx, objs, _matrix(t3), copy)
    ctx.select_result(made)
    verb = "Oriented a copy of" if copy else "Oriented"
    ctx.echo(f"{verb} {len(made)} object(s) onto the target frame.")


@command("rotate3d", aliases=("ro3",), per_run_options=("Copy",),
         label="Rotate 3D")
def cmd_rotate3d(ctx):
    """Rotate objects around any axis you pick as two points.

    Type an angle, or point at a reference direction and swing it round to
    where it should end up (live preview)."""
    import math

    import numpy as np
    copy_choices = _copy_choices(ctx)
    held, objs = yield from _what_to_transform(
        ctx, "Select objects to rotate", choices=copy_choices)
    p1 = yield PointReq("Start of rotation axis", choices=copy_choices)
    p2 = yield PointReq("End of rotation axis", rubber_from=p1,
                        choices=copy_choices)
    axis = tuple(np.subtract(p2, p1))
    if float(np.linalg.norm(axis)) < 1e-12:
        ctx.echo("Zero-length axis — cancelled.")
        return
    unit = np.asarray(axis, float)
    unit /= np.linalg.norm(unit)

    def _round_the_axis(p):
        """The part of the direction p1 -> p that goes round the axis.

        `rotate` can skip this: it turns about the construction plane
        normal and its reference points are picked on that plane, so they
        are square to the axis already. Here the axis is any two points in
        space, so a reference picked well along it is mostly naming the
        axis itself, and the leftover would report a turn of almost
        nothing however far round the second pick went.
        """
        v = np.subtract(p, p1)
        return v - np.dot(v, unit) * unit

    ref = yield PointReq("Angle in degrees, or first reference point",
                         rubber_from=p1, allow_number=True,
                         choices=copy_choices)
    if isinstance(ref, float):
        angle = ref
    else:
        v1 = _round_the_axis(ref)
        if float(np.linalg.norm(v1)) < 1e-9:
            ctx.echo("Reference point is on the axis — cancelled.")
            return

        def _angle(p):
            v2 = _round_the_axis(p)
            return math.degrees(math.atan2(
                float(np.dot(np.cross(v1, v2), unit)), float(np.dot(v1, v2))))

        def _preview(p):
            a = p if isinstance(p, float) else _angle(p)
            return _preview_of(ctx, held, objs,
                               lambda s: g.rotate(s, p1, axis, a))

        p3 = yield PointReq("Angle, or second reference point",
                            rubber_from=p1, allow_number=True,
                            choices=copy_choices, preview_fn=_preview)
        angle = p3 if isinstance(p3, float) else _angle(p3)
    _do(ctx, held, objs, lambda s: g.rotate(s, p1, axis, angle),
        "Rotated", f" by {angle:g} degrees around the picked axis",
        matrix=math3d.rotation(p1, axis, angle),
        copy=(ctx.opt("Copy", "No") == "Yes"))


@command("setpt", aliases=("setpoints",), label="Set points")
def cmd_setpt(ctx):
    """Force chosen coordinates of every control point to one value.

    It is the classic way to flatten walls onto a level (Z) or line things
    up on an axis."""
    held = {kind: parts for kind, parts in ctx.held_parts().items()
            if kind in ("segment", "face", "edge")}
    objs = [] if held else (yield SelectReq(
        "Select curves, surfaces or points", kinds=("curve", "surface", "point")))

    def _axes():
        return (ctx.opt("X", "No") == "Yes", ctx.opt("Y", "No") == "Yes",
                ctx.opt("Z", "Yes") == "Yes")

    def _preview(point):
        axes = _axes()
        if not any(axes):
            return None
        return _preview_of(
            ctx, held, objs, lambda shape: g.set_points(shape, point, axes),
            action=("setpt", point, axes))

    target = yield PointReq(
        "Target point",
        choices={"X": ["No", "Yes"], "Y": ["No", "Yes"],
                 "Z": ["Yes", "No"]}, preview_fn=_preview)
    axes = _axes()
    if not any(axes):
        ctx.echo("All axes set to No — nothing to do.")
        return
    tags = "".join(a for a, on in zip("XYZ", axes) if on)
    if held:
        _do(ctx, held, [], lambda shape: g.set_points(shape, target, axes),
            f"Set {tags} on", action=("setpt", target, axes))
        return
    n = 0
    for o in objs:
        try:
            ctx.scene.replace_shape(o.id, g.set_points(o.shape, target, axes))
            n += 1
        except g.GeometryError as exc:
            ctx.echo(f"{o.name}: {exc}")
    ctx.echo(f"Set {tags} on {n} object(s).")


@command("projecttocplane", aliases=("flatten",), label="Project to CPlane")
def cmd_projecttocplane(ctx):
    """Flatten curves/surfaces/points onto the construction plane."""
    objs = yield SelectReq("Select objects to flatten",
                           kinds=("curve", "surface", "point"))
    origin = tuple(ctx.cplane.origin)
    normal = tuple(ctx.cplane.normal)
    n = 0
    for o in objs:
        try:
            ctx.scene.replace_shape(
                o.id, g.project_to_plane(o.shape, origin, normal))
            n += 1
        except g.GeometryError as exc:
            ctx.echo(f"{o.name}: {exc}")
    ctx.echo(f"Flattened {n} object(s) onto the CPlane.")


@command("scale1d", space="any", per_run_options=("Copy",), label="Scale 1D")
def cmd_scale1d(ctx):
    """Stretch objects along one direction only.

    Type a factor and it stretches the way the cursor is pointing, or set
    the axis with a reference point and drag that to where it should end
    up."""
    import math
    lv = ctx.sheet_view()
    if lv is not None:
        yield from _scale_on_paper(ctx, lv, one_way=True)
        return
    copy_choices = _copy_choices(ctx)
    held, objs = yield from _what_to_transform(
        ctx, "Select objects to scale in one direction",
        choices=copy_choices)
    base = yield PointReq("Base point", choices=copy_choices)

    def _stretch(axis, factor):
        _do(ctx, held, objs,
            lambda s: g.scale_along_axis(s, base, axis, factor),
            "Scaled", f" by {factor:g} along the axis",
            matrix=math3d.axis_scaling(base, axis, factor),
            copy=(ctx.opt("Copy", "No") == "Yes"))

    ref = yield PointReq("Scale factor, or first reference point",
                         rubber_from=base, allow_number=True,
                         choices=copy_choices)
    if isinstance(ref, float):
        # The number says how much, never which way. The cursor has been
        # saying which way all along, and where there is no cursor to ask
        # — a batch, or the bridge — the CPlane's own x direction does.
        if abs(ref) < 1e-9:
            ctx.echo("Zero scale factor — cancelled.")
            return
        aim = ctx.aim_direction()
        _stretch(aim[1] if aim is not None else tuple(ctx.cplane.xdir), ref)
        return
    axis = tuple(b - a for a, b in zip(base, ref))
    d0 = math.dist(base, ref)
    if d0 < 1e-12:
        ctx.echo("Reference point is on the base point — cancelled.")
        return

    def _factor(p):
        if isinstance(p, float):
            return p
        # project the pick onto the axis to get the new length
        v = [c - b for b, c in zip(base, p)]
        along = sum(x * a for x, a in zip(v, axis)) / d0
        return along / d0

    def _preview(p):
        f = _factor(p)
        if abs(f) < 1e-9:
            return None
        return _preview_of(ctx, held, objs,
                           lambda s: g.scale_along_axis(s, base, axis, f))

    p2 = yield PointReq("New reference point (or type factor)",
                        rubber_from=base, allow_number=True,
                        choices=copy_choices, preview_fn=_preview)
    factor = _factor(p2)
    if abs(factor) < 1e-9:
        ctx.echo("Zero scale factor — cancelled.")
        return
    _stretch(axis, factor)


@command("scale2d", space="any", per_run_options=("Copy",), label="Scale 2D")
def cmd_scale2d(ctx):
    """Scale in the CPlane only (thickness along the CPlane normal is
    kept)."""
    import math
    lv = ctx.sheet_view()
    if lv is not None:
        yield from _scale_on_paper(ctx, lv, one_way=False)
        return
    copy_choices = _copy_choices(ctx)
    held, objs = yield from _what_to_transform(
        ctx, "Select objects to scale in the CPlane", choices=copy_choices)
    base = yield PointReq("Base point", choices=copy_choices)
    normal = tuple(ctx.cplane.normal)

    def _apply(s, f):
        return g.scale_along_axis(g.scale(s, base, f), base, normal, 1.0 / f)

    ref = yield PointReq("Scale factor, or first reference point",
                         rubber_from=base, allow_number=True,
                         choices=copy_choices)
    if isinstance(ref, float):
        factor = ref
    else:
        d0 = math.dist(base, ref)
        if d0 < 1e-12:
            ctx.echo("Reference point is on the base point — cancelled.")
            return

        def _factor(p):
            return p if isinstance(p, float) else math.dist(base, p) / d0

        def _preview(p):
            f = _factor(p)
            return None if abs(f) < 1e-9 \
                else _preview_of(ctx, held, objs, lambda s: _apply(s, f))

        p2 = yield PointReq("Second reference point (drag to scale)",
                            rubber_from=base, allow_number=True,
                            choices=copy_choices, preview_fn=_preview)
        factor = _factor(p2)
    if abs(factor) < 1e-9:
        ctx.echo("Zero scale factor — cancelled.")
        return
    _do(ctx, held, objs, lambda s: _apply(s, factor), "Scaled",
        f" by {factor:g} in the CPlane",
        matrix=math3d.axis_scaling(base, normal, 1.0 / factor)
        @ math3d.scaling(base, factor),
        copy=(ctx.opt("Copy", "No") == "Yes"))


def _distribute_shifts(
    intervals: list[tuple[float, float]],
    mode: str = "Gap",
) -> list[float]:
    """Return signed 1D shifts along the axis to evenly distribute `intervals`."""
    n = len(intervals)
    if n < 3:
        return [0.0] * n
    order = sorted(
        range(n),
        key=lambda i: ((intervals[i][0] + intervals[i][1]) / 2.0, intervals[i][0], i),
    )
    shifts = [0.0] * n
    first, last = order[0], order[-1]
    if mode == "Centers":
        c0 = (intervals[first][0] + intervals[first][1]) / 2.0
        c1 = (intervals[last][0] + intervals[last][1]) / 2.0
        step = (c1 - c0) / (n - 1)
        for k in range(1, n - 1):
            idx = order[k]
            ck = (intervals[idx][0] + intervals[idx][1]) / 2.0
            shifts[idx] = (c0 + k * step) - ck
        return shifts

    # Gap mode: equal clear gap between outermost objects' inner edges
    span = intervals[last][0] - intervals[first][1]
    interior_w = sum(intervals[order[k]][1] - intervals[order[k]][0] for k in range(1, n - 1))
    gap = (span - interior_w) / (n - 1)
    cursor = intervals[first][1] + gap
    for k in range(1, n - 1):
        idx = order[k]
        a, b = intervals[idx]
        shifts[idx] = cursor - a
        cursor += (b - a) + gap
    return shifts


def _pick_direction_axis(preview_for_axis, choices):
    """Pick two points to define a unit distribution direction vector."""
    import math
    p1 = yield PointReq("Start of direction axis", choices=choices)

    def _axis_from(p2):
        v = tuple(b - a for a, b in zip(p1, p2))
        length = math.hypot(*v)
        if length < 1e-9:
            return None
        return tuple(c / length for c in v)

    def _preview(p2):
        axis = _axis_from(p2)
        return None if axis is None else preview_for_axis(axis)

    p2 = yield PointReq(
        "End of direction axis",
        rubber_from=p1,
        preview_fn=_preview,
        choices=choices,
    )
    return _axis_from(p2)


def _drawn_extent(dm, axis_unit) -> tuple[float, float] | None:
    """Where a display mesh begins and ends along `axis_unit`: the object's
    own extent to within its meshing tolerance, and quick enough to measure
    again with every move of the mouse, where the B-rep's exact extent can
    take most of a second for a hundred filleted solids. None if nothing is
    drawn."""
    import numpy as np
    d = np.asarray(axis_unit, np.float64)
    along = []
    if len(dm.local):
        along.append(dm.vertices @ d)
    if len(dm.local_edges):
        along.append(dm.edge_segments.reshape(-1, 3) @ d)
    if len(dm.local_points):
        along.append(dm.points.reshape(-1, 3) @ d)
    if not along:
        return None
    return (float(min(a.min() for a in along)),
            float(max(a.max() for a in along)))


def _move_units(objs):
    """The things Distribute and Align move: a group is one, its members
    moving together, and every other object is one of its own."""
    units: dict = {}
    for o in objs:
        key = ("group", o.group_id) if o.group_id else ("object", o.id)
        units.setdefault(key, []).append(o)
    return list(units.values())


def _exact_extent(o, axis_unit) -> tuple[float, float]:
    """Where object `o` begins and ends along `axis_unit`, exactly. Along a
    world axis that is its own box, kept on the object and most likely read
    already (the gumball reads it); any other way the B-rep is measured
    turned, which takes most of a second for a hundred filleted solids."""
    k = max(range(3), key=lambda i: abs(axis_unit[i]))
    if all(abs(axis_unit[i]) < 1e-12 for i in range(3) if i != k):
        mn, mx = o.bbox()
        return ((float(mn[k]), float(mx[k])) if axis_unit[k] > 0
                else (-float(mx[k]), -float(mn[k])))
    return g.extent_along(o.shape, axis_unit)


def _quick_extent(o, axis_unit) -> tuple[float, float]:
    """Where `o` begins and ends along `axis_unit` by what is drawn, quick
    enough for every move of the mouse; exactly when nothing is drawn."""
    return _drawn_extent(o.mesh, axis_unit) or _exact_extent(o, axis_unit)


def _move_each(ctx, objs, deltas) -> int:
    """Move each object by its own offset (`deltas`, by id) in one undo
    step; returns how many moved."""
    import math
    moved = 0
    with ctx.scene.batched():
        for o in objs:
            delta = deltas[o.id]
            if math.hypot(*delta) < 1e-9:
                continue
            base = o.shape
            ctx.scene.replace_shape(
                o.id,
                g.translate(base, delta),
                moved=(base, math3d.translation(delta)),
            )
            moved += 1
    return moved


@command("distribute")
def cmd_distribute(ctx):
    """Space 3+ objects evenly along a CPlane axis or picked direction."""
    # One sticky Mode, offered at every prompt the command asks.
    mode_choice = {"Mode": ["Gap", "Centers"]}
    objs = yield SelectReq(
        "Select objects to distribute",
        min_count=3,
        keep=True,
        choices=mode_choice,
    )
    units = _move_units(objs)
    if len(units) < 3:
        ctx.echo(f"Distribute needs 3 things to space out, and a group "
                 f"counts as one: these are {len(units)}.")
        return
    cp = ctx.cplane
    cplane_axes = {
        "XAxis": tuple(float(a) for a in cp.xdir),
        "YAxis": tuple(float(a) for a in cp.ydir),
        "ZAxis": tuple(float(a) for a in cp.normal),
    }

    def _mode():
        mode = ctx.opt("Mode", "Gap")
        return mode if mode in ("Gap", "Centers") else "Gap"

    def _world_deltas(axis_unit, extent=_exact_extent):
        """{object id: how far it moves}, every member of a unit alike."""
        intervals = []
        for unit in units:
            ends = [extent(o, axis_unit) for o in unit]
            intervals.append((min(lo for lo, _hi in ends),
                              max(hi for _lo, hi in ends)))
        shifts = _distribute_shifts(intervals, mode=_mode())
        return {o.id: tuple(s * a for a in axis_unit)
                for unit, s in zip(units, shifts) for o in unit}

    def _preview(axis_unit):
        # measured and drawn from the objects' own meshes, moved into
        # place as the array ghost does: nothing is built again as the
        # mouse moves, and a mesh or picture shows along with the rest
        deltas = _world_deltas(axis_unit, _quick_extent)
        return each_moved([o.mesh for o in objs], [deltas[o.id] for o in objs])

    choice = yield OptionReq(
        "Space them along",
        options=["XAxis", "YAxis", "ZAxis", "Direction"],
        default="XAxis",
        choices=mode_choice,
        preview_fn=lambda opt: (
            _preview(cplane_axes[opt]) if opt in cplane_axes else None
        ),
    )

    if choice == "Direction":
        axis_unit = yield from _pick_direction_axis(_preview, mode_choice)
        if axis_unit is None:
            ctx.echo("Zero direction length — cancelled.")
            return
    else:
        axis_unit = cplane_axes[choice]

    moved = _move_each(ctx, objs, _world_deltas(axis_unit))
    ctx.select_result(objs)
    ctx.echo(f"Distributed {len(objs)} object(s) ({choice}, {_mode()}; {moved} moved).")


ALIGN_MODES = [
    "Bottom", "Concentric", "HorizCenter", "Left", "Right", "Top", "VertCenter",
]


def _align_deltas(
    bounds: list[tuple[float, float, float, float]],
    mode: str,
    target_uv: tuple[float, float] | None = None,
) -> list[tuple[float, float]]:
    """Compute per-object (du, dv) CPlane shifts for `mode`."""
    if not bounds:
        return []
    all_u0 = min(b[0] for b in bounds)
    all_u1 = max(b[1] for b in bounds)
    all_v0 = min(b[2] for b in bounds)
    all_v1 = max(b[3] for b in bounds)
    tu = (all_u0 + all_u1) / 2.0 if target_uv is None else float(target_uv[0])
    tv = (all_v0 + all_v1) / 2.0 if target_uv is None else float(target_uv[1])

    deltas: list[tuple[float, float]] = []
    for u0, u1, v0, v1 in bounds:
        uc, vc = (u0 + u1) / 2.0, (v0 + v1) / 2.0
        if mode == "Left":
            ref = all_u0 if target_uv is None else tu
            deltas.append((ref - u0, 0.0))
        elif mode == "Right":
            ref = all_u1 if target_uv is None else tu
            deltas.append((ref - u1, 0.0))
        elif mode == "Bottom":
            ref = all_v0 if target_uv is None else tv
            deltas.append((0.0, ref - v0))
        elif mode == "Top":
            ref = all_v1 if target_uv is None else tv
            deltas.append((0.0, ref - v1))
        elif mode == "HorizCenter":
            deltas.append((0.0, tv - vc))
        elif mode == "VertCenter":
            deltas.append((tu - uc, 0.0))
        elif mode == "Concentric":
            deltas.append((tu - uc, tv - vc))
        else:
            deltas.append((0.0, 0.0))
    return deltas


@command("align")
def cmd_align(ctx):
    """Align objects' bounding boxes in the active CPlane."""
    objs = yield SelectReq("Select objects to align", keep=True)
    units = _move_units(objs)
    cp = ctx.cplane
    xdir = tuple(float(a) for a in cp.xdir)
    ydir = tuple(float(a) for a in cp.ydir)

    def _bounds(extent):
        """(u0, u1, v0, v1) of each unit along the CPlane's X and Y, from
        the origin, as a picked target point is read."""
        bounds = []
        for unit in units:
            us = [extent(o, xdir) for o in unit]
            vs = [extent(o, ydir) for o in unit]
            bounds.append((min(lo for lo, _hi in us), max(hi for _lo, hi in us),
                           min(lo for lo, _hi in vs), max(hi for _lo, hi in vs)))
        return bounds

    def _world_deltas(bounds, mode, target=None):
        """{object id: how far it moves}, every member of a unit alike."""
        tuv = None if target is None else (
            sum(p * a for p, a in zip(target, xdir)),
            sum(p * a for p, a in zip(target, ydir)))
        return {o.id: tuple(du * x + dv * y for x, y in zip(xdir, ydir))
                for unit, (du, dv) in zip(units, _align_deltas(bounds, mode, tuv))
                for o in unit}

    drawn = []

    def _preview(mode, target=None):
        # read from what is drawn, as Distribute's ghost is, and once: the
        # axes stay put while the mode and the point change
        if not drawn:
            drawn.extend(_bounds(_quick_extent))
        deltas = _world_deltas(drawn, mode, target)
        return each_moved([o.mesh for o in objs], [deltas[o.id] for o in objs])

    mode = yield OptionReq(
        "Alignment type",
        options=ALIGN_MODES,
        default="Left",
        preview_fn=lambda opt: _preview(opt),
    )
    target = yield PointReq(
        "Alignment point (Enter to align to selection)",
        allow_empty=True,
        preview_fn=lambda p: _preview(mode, p),
    )
    moved = _move_each(ctx, objs, _world_deltas(_bounds(_exact_extent), mode, target))
    ctx.select_result(objs)
    ctx.echo(f"Aligned {len(objs)} object(s) ({mode}; {moved} moved).")
