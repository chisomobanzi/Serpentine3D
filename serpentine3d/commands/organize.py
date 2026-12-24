"""Organisation: groups, locking, blocks."""

import uuid

from ..core import geometry as g
from .base import (NumberReq, OptionReq, PointReq, SelectReq,
                   TextReq, command)


@command("group")
def cmd_group(ctx):
    """Group objects so that clicking one selects them all."""
    objs = yield SelectReq("Select objects to group", min_count=2)
    gid = uuid.uuid4().hex[:8]
    ctx.scene.update_many([o.id for o in objs], group_id=gid)
    ctx.select_result(objs)
    ctx.echo(f"Grouped {len(objs)} object(s) — clicking one now selects "
             "them all.")


@command("ungroup")
def cmd_ungroup(ctx):
    """Take the selected objects out of their groups."""
    objs = yield SelectReq("Select grouped objects to ungroup")
    n = ctx.scene.update_many([o.id for o in objs if o.group_id],
                              group_id=None)
    ctx.select_result(objs)
    ctx.echo(f"Ungrouped {n} object(s).")


def _sheet_items(lay):
    """Everything a sheet holds, as (kind, item)."""
    from ..core.layout import sheet_pools
    return [(kind, item) for kind, pool in sheet_pools(lay).items()
            for item in pool]


def _sheet_picks(ctx, lv, what: str):
    """What is picked on the sheet, or None after saying how to pick it."""
    lv._prune()
    if not lv.selected:
        ctx.echo(f"Nothing picked on the sheet: click {what} first.")
        return None
    return list(lv.selected)


def _picks_changed(ctx, lv):
    ctx.scene.notify("layouts")
    lv.vp.layoutSelectionChanged.emit()


@command("lock", space="any")
def cmd_lock(ctx):
    """Lock what is picked: still drawn and snapped to, but not pickable.

    On a sheet that is what is picked there, the way move and delete take
    it, which a model pick cannot reach. A detail's frame locked this way is
    not its view: that lock is `detaillock`'s (#130).
    """
    lv = ctx.sheet_view()
    if lv is not None:
        picks = _sheet_picks(ctx, lv, "what to lock")
        if picks is None:
            return
        for _kind, item in picks:
            item.item_locked = True
        lv.selected, lv.corners = [], []
        _picks_changed(ctx, lv)
        ctx.echo(f"Locked {len(picks)} sheet item(s): still drawn, but "
                 "they cannot be picked. 'unlockall' releases them.")
        return
    objs = yield SelectReq("Select objects to lock")
    ctx.scene.update_many([o.id for o in objs], locked=True)
    ctx.selection.clear()
    ctx.echo(f"Locked {len(objs)} object(s) — visible but unselectable. "
             "'unlockall' releases them.")


@command("lockother", label="Lock others", space="any")
def cmd_lockother(ctx):
    """Lock everything except what you picked, as Rhino's LockOther does.

    The other half of isolate. Isolate takes the rest of the drawing off the
    screen; this leaves it up to line the new work against, and only stops
    you picking it, which is what you actually wanted when the thing you
    keep catching is a background curve you have no intention of moving.

    What you picked stays picked, so you can get straight on with it. On a
    sheet it is the rest of that sheet that is locked.
    """
    lv = ctx.sheet_view()
    if lv is not None:
        picks = _sheet_picks(ctx, lv, "what to leave unlocked")
        if picks is None:
            return
        keep = {id(item) for _kind, item in picks}
        n = 0
        for _kind, item in _sheet_items(lv.layout):
            if id(item) not in keep and not item.item_locked:
                item.item_locked = True
                n += 1
        _picks_changed(ctx, lv)
        ctx.echo(f"Locked {n} sheet item(s); {len(picks)} left to work on. "
                 "'unlockall' releases them.")
        return
    objs = yield SelectReq("Select objects to leave unlocked")
    keep = {o.id for o in objs}
    n = ctx.scene.update_many([o.id for o in ctx.scene.all()
                               if o.id not in keep and not o.locked],
                              locked=True)
    # a command normally lets go of the selection on the way out, and here
    # that would leave you holding nothing and everything else unpickable
    ctx.select_result(list(keep))
    ctx.echo(f"Locked {n} object(s); {len(keep)} left to work on. "
             "'unlockall' releases them.")


@command("unlockall", aliases=("unlock",), label="Unlock all")
def cmd_unlockall(ctx):
    """Unlock every locked object, and every locked item on every sheet.

    It does so whichever space it is run from. A detail's view lock is not
    one of them: that is `detaillock`'s. What was selected stays selected, as
    `show` leaves it: locking what was in the way, picking what was behind
    it, then unlocking the rest is the same move."""
    ctx.keep_selection()
    scene = ctx.scene
    held = [item for lay in scene.layouts
            for _kind, item in _sheet_items(lay) if item.item_locked]
    with scene.batched():
        n = scene.update_many([o.id for o in scene.all() if o.locked],
                              locked=False)
        for item in held:
            item.item_locked = False
        if held:
            scene.notify("layouts")
    said = [f"{n} object(s)"] if n or not held else []
    if held:
        said.append(f"{len(held)} sheet item(s)")
    ctx.echo(f"Unlocked {' and '.join(said)}.")
    yield from ()


# ---------------------------------------------------------------- blocks

@command("block", label="Make block")
def cmd_block(ctx):
    """Turn a selection into a reusable block definition + one instance."""
    objs = yield SelectReq("Select objects for the block", min_count=1)
    name = yield TextReq("Block name",
                         default=f"Block {len(ctx.scene.block_defs) + 1}")
    if any(bd["name"].lower() == name.lower()
           for bd in ctx.scene.block_defs.values()):
        ctx.echo(f"A block named '{name}' already exists.")
        return
    bid = uuid.uuid4().hex[:8]
    ctx.scene.block_defs[bid] = {
        "name": name,
        "shapes": [o.shape for o in objs],
    }
    layer_id = objs[0].layer_id
    compound = g.make_compound([o.shape for o in objs])
    for o in objs:
        ctx.scene.remove(o.id)
    inst = ctx.scene.add(compound, name=f"{name} 01", layer_id=layer_id)
    ctx.scene.update(inst.id, block_id=bid)
    ctx.echo(f"Block '{name}' defined ({len(ctx.scene.block_defs[bid]['shapes'])} "
             "shape(s)). Place more copies with 'insert'.")


@command("insert", label="Insert block")
def cmd_insert(ctx):
    """Place a copy of a block at a point you pick."""
    defs = ctx.scene.block_defs
    if not defs:
        ctx.echo("No block definitions yet — create one with 'block'.")
        return
        yield  # pragma: no cover
    names = [bd["name"] for bd in defs.values()]
    choice = yield OptionReq("Block to insert", options=names,
                             default=names[0])
    point = yield PointReq("Insertion point")
    bid, bd = next((k, v) for k, v in defs.items()
                   if v["name"] == choice)
    compound = g.make_compound(bd["shapes"])
    placed = g.translate(compound, point)
    count = sum(1 for o in ctx.scene.all() if o.block_id == bid) + 1
    inst = ctx.scene.add(placed, name=f"{choice} {count:02d}")
    ctx.scene.update(inst.id, block_id=bid)
    ctx.echo(f"Inserted '{choice}' at {point}.")


@command("blocklist", aliases=("blockmanager",), label="Block list",
         mutates=False)
def cmd_blocklist(ctx):
    """List the block definitions and how many copies of each are placed."""
    defs = ctx.scene.block_defs
    if not defs:
        ctx.echo("No block definitions.")
    else:
        lines = []
        for bid, bd in defs.items():
            n = sum(1 for o in ctx.scene.all() if o.block_id == bid)
            lines.append(f"{bd['name']}: {n} instance(s), "
                         f"{len(bd['shapes'])} shape(s)")
        ctx.echo("Blocks — " + "; ".join(lines))
    yield from ()


@command("count", mutates=False)
def cmd_count(ctx):
    """Count objects: totals by block, kind and layer (for takeoffs)."""
    objs = ctx.scene.visible_objects()
    by_block = {}
    by_kind = {}
    for o in objs:
        by_kind[o.kind] = by_kind.get(o.kind, 0) + 1
        if o.block_id and o.block_id in ctx.scene.block_defs:
            bname = ctx.scene.block_defs[o.block_id]["name"]
            by_block[bname] = by_block.get(bname, 0) + 1
    parts = [f"{n}× {k}" for k, n in sorted(by_kind.items())]
    ctx.echo(f"{len(objs)} visible object(s): " + ", ".join(parts))
    if by_block:
        ctx.echo("Blocks: " + ", ".join(
            f"{n}× {b}" for b, n in sorted(by_block.items())))
    clouds = [o for o in objs if o.kind == "pointcloud"]
    if clouds:
        points = sum(o.shape.count for o in clouds)
        ctx.echo(f"Points: {points:,} in {len(clouds)} point cloud(s)")
    yield from ()


@command("pointcloud", aliases=("pc",), label="Point cloud")
def cmd_pointcloud(ctx):
    """Report what a point cloud holds, or thin it to a share of its points.

    `info` says what a scan holds; `subsample` keeps an even fraction of
    its points, which is the cheap way to make a scan the laptop can orbit."""
    objs = yield SelectReq("Select point clouds", kinds=("pointcloud",))
    if not objs:
        ctx.echo("No point clouds selected.")
        return
    what = yield OptionReq("Action", options=["info", "subsample"],
                           default="info")
    if what == "info":
        for o in objs:
            c = o.shape
            (x0, y0, z0), (x1, y1, z1) = c.bbox()
            fmt = ctx.scene.format_length
            parts = [f"{c.count:,} points",
                     f"{fmt(x1 - x0)} × {fmt(y1 - y0)} × {fmt(z1 - z0)}",
                     "colour" if c.rgb is not None else "no colour"]
            if c.conf is not None:
                parts.append(f"confidence mean {float(c.conf.mean()):.2f}")
            counts = c.level_counts()
            if counts is not None:
                parts.append("levels " + "/".join(f"{n:,}" for n in counts))
            if c.provenance:
                prov = c.provenance
                parts.append("from " + ", ".join(
                    str(prov[k]) for k in ("backbone", "scale", "session")
                    if prov.get(k)))
            ctx.echo(f"{o.name}: " + "; ".join(parts))
        return
    fraction = yield NumberReq("Fraction of points to keep", default=0.25)
    if not 0 < fraction <= 1:
        ctx.echo("Fraction must be between 0 and 1.")
        return
    for o in objs:
        thinned = o.shape.subsampled(fraction)
        ctx.scene.replace_shape(o.id, thinned)
        ctx.echo(f"{o.name}: {thinned.count:,} points kept.")


def _put_pieces(ctx, o, pieces):
    """Put [(name, shape)] in the scene in place of the object they came
    from, each with its layer, colour, material and user text."""
    with ctx.scene.batched():
        for name, shape in pieces:
            made = ctx.scene.add_from(shape, o)
            ctx.scene.update(made.id, name=name)
        ctx.scene.remove(o.id)


@command("meshtobrep", label="Mesh to polysurface")
def cmd_meshtobrep(ctx):
    """Convert closed meshes into solids with their flat faces and holes.

    The mesh is split into its parts first (as meshparts does). A straight
    extrusion comes back as its outline extruded, holes as true cylinders;
    otherwise coplanar triangles merge into single faces. A piece with too
    little to find stays a mesh. Method=Faceted converts triangle by
    triangle instead, as this command always used to."""
    objs = yield SelectReq("Select meshes to convert", kinds=("mesh",),
                           choices={"Method": ["Recognise", "Faceted"]})
    from ..core.mesh import brep_from_mesh
    if ctx.opt("Method", "Recognise") == "Faceted":
        done = 0
        for o in objs:
            try:
                ctx.scene.replace_shape(o.id, brep_from_mesh(o.shape))
                done += 1
            except g.GeometryError as exc:
                ctx.echo(f"{o.name}: {exc}")
        ctx.echo(f"Converted {done} mesh(es) to BREP.")
        return
    from ..core.mesh import MeshShape
    from ..core.mesh_recognise import convert_pieces
    solids = meshes = 0
    for o in objs:
        results = convert_pieces(o.shape, o.name, ctx.echo)
        if len(results) == 1:
            if results[0][1] is not o.shape:    # else left as it was
                ctx.scene.replace_shape(o.id, results[0][1])
        else:
            _put_pieces(ctx, o, results)
        for _name, shape in results:
            if isinstance(shape, MeshShape):
                meshes += 1
            else:
                solids += 1
    ctx.echo(f"{solids} solid(s) made"
             + (f", {meshes} part(s) left as meshes." if meshes else "."))


@command("meshparts")
def cmd_meshparts(ctx):
    """Split meshes into their parts: each closed piece with what belongs
    to it.

    An STL of an assembly holds far more pieces than parts: open surfaces
    and fragments left by the export. Each closed piece is a part, and
    every other piece joins the smallest part around it. Asks for the
    smallest part to keep separate: a closed piece smaller than that (its
    box's diagonal) joins the part around it too; Enter keeps every one.
    Unlike splitdisjointmesh, which makes one object of every piece."""
    from ..core.mesh_parts import smart_parts
    from .base import LengthReq
    objs = yield SelectReq("Select meshes to split into parts",
                           kinds=("mesh",))
    smallest = yield LengthReq("Smallest part to keep separate (Enter "
                               "keeps every closed piece)", default=0.0,
                               minimum=0.0)
    for o in objs:
        found = smart_parts(o.shape, smallest=float(smallest or 0.0))
        if len(found.parts) == 1 and found.loose is None:
            ctx.echo(f"{o.name} is one part.")
            continue
        pieces = [(f"{o.name} part {k}", part)
                  for k, part in enumerate(found.parts, 1)]
        if found.loose is not None:
            pieces.append((f"{o.name} loose", found.loose))
        _put_pieces(ctx, o, pieces)
        ctx.echo(f"{o.name}: {found.pieces:,} pieces make "
                 f"{len(found.parts):,} parts ({found.closed:,} closed "
                 f"pieces; {found.folded:,} open pieces and fragments "
                 f"joined the part around them"
                 + (f"; {found.cavities:,} hollows kept inside theirs"
                    if found.cavities else "")
                 + (", the rest kept as loose" if found.loose is not None
                    else "") + ").")


@command("splitdisjointmesh")
def cmd_splitdisjointmesh(ctx):
    """Split meshes into their separate pieces, one object each."""
    objs = yield SelectReq("Select meshes to split", kinds=("mesh",))
    from ..core.mesh_recognise import split_pieces
    made = 0
    for o in objs:
        pieces = split_pieces(o.shape)
        if len(pieces) == 1:
            ctx.echo(f"{o.name} is already one piece.")
            continue
        _put_pieces(ctx, o, [(f"{o.name} {k}", piece)
                             for k, piece in enumerate(pieces, 1)])
        made += len(pieces)
        ctx.echo(f"{o.name}: split into {len(pieces)} pieces.")
    if made:
        ctx.echo(f"Made {made} mesh(es).")


@command("breptomesh", aliases=("meshify",), label="To mesh")
def cmd_breptomesh(ctx):
    """Turn surfaces and solids into lightweight meshes."""
    objs = yield SelectReq("Select objects to mesh",
                           kinds=("surface", "solid"))
    from ..core.mesh import mesh_from_brep
    done = 0
    for o in objs:
        try:
            ctx.scene.replace_shape(o.id, mesh_from_brep(o.shape))
            done += 1
        except Exception as exc:                              # noqa: BLE001
            ctx.echo(f"{o.name}: {exc}")
    ctx.echo(f"Converted {done} object(s) to mesh.")


@command("purge")
def cmd_purge(ctx):
    """Remove empty layers and unused block definitions."""
    from ..core.layers import DEFAULT_LAYER_ID
    used_layers = {o.layer_id for o in ctx.scene.all()}
    layers = ctx.scene.layers
    keep = used_layers | {DEFAULT_LAYER_ID, layers.current_id}
    # A layer goes only if nothing in its whole branch is wanted: deleting
    # a parent takes its children with it, and an empty Walls with a busy
    # Walls::Interior under it is not an empty layer.
    doomed = {la.id for la in layers.all()
              if not ({la.id, *(d.id for d in layers.descendants(la.id))}
                      & keep)}
    removed_layers = 0
    for layer_id in [i for i in doomed if layers.get(i).parent not in doomed]:
        removed_layers += len(layers.remove(layer_id))
    used_blocks = {o.block_id for o in ctx.scene.all() if o.block_id}
    removed_blocks = 0
    for bid in list(ctx.scene.block_defs):
        if bid not in used_blocks:
            del ctx.scene.block_defs[bid]
            removed_blocks += 1
    ctx.scene.notify()
    ctx.echo(f"Purged {removed_layers} empty layer(s) and "
             f"{removed_blocks} unused block definition(s).")
    yield from ()


@command("what", label="Object details", mutates=False)
def cmd_what(ctx):
    """Report details of the selected objects."""
    objs = yield SelectReq("Select objects to describe")
    for o in objs:
        layer = ctx.scene.layers.get(o.layer_id)
        lines = [f"{o.name} — {o.kind}",
                 f"  layer: {layer.name if layer else o.layer_id}"]
        try:
            if o.kind == "curve":
                closed = g.is_closed_curve(o.shape)
                lines.append(f"  length: {g.curve_length(o.shape):.4g}"
                             f"  ({'closed' if closed else 'open'})")
            elif o.kind == "surface":
                lines.append(f"  area: {g.surface_area(o.shape):.4g}")
            elif o.kind == "solid":
                lines.append(f"  area: {g.surface_area(o.shape):.4g}"
                             f"  volume: {g.volume(o.shape):.4g}")
            elif o.kind == "point":
                x, y, z = g.point_coords(o.shape)
                lines.append(f"  at: {x:g}, {y:g}, {z:g}")
            (mn, mx) = g.bbox(o.shape)
            lines.append("  bbox: "
                         f"({mn[0]:.4g}, {mn[1]:.4g}, {mn[2]:.4g}) to "
                         f"({mx[0]:.4g}, {mx[1]:.4g}, {mx[2]:.4g})")
            valid = g.is_valid(o.shape)
            if not valid:
                lines.append("  WARNING: geometry is invalid")
        except Exception as exc:
            lines.append(f"  (analysis failed: {exc})")
        ctx.echo("\n".join(lines))
    if not objs:
        ctx.echo("Nothing selected.")


@command("matchprops", aliases=("matchproperties",),
         label="Match properties")
def cmd_matchprops(ctx):
    """Copy an object's layer, colour, material, print width and hatch.

    From one object to others, the section hatch and print width coming
    over as overrides only where the source had them."""
    src = yield SelectReq("Select source object", max_count=1)
    targets = yield SelectReq("Select objects to change",
                              allow_preselected=False)
    s = src[0]
    targets = [o for o in targets if o.id != s.id]
    # one notification, not one a target; not update_many, since each
    # target gets its own copy of the material
    with ctx.scene.batched():
        for o in targets:
            ctx.scene.update(o.id, layer_id=s.layer_id, color=s.color,
                             material=dict(s.material) if s.material else None,
                             print_width=s.print_width,
                             section_fill=(dict(s.section_fill)
                                           if s.section_fill else None),
                             hatch_style=(dict(s.hatch_style)
                                          if s.hatch_style else None))
    ctx.echo(f"Matched properties on {len(targets)} object(s) from {s.name}.")


@command("linetype", aliases=("lt", "setlinetype"))
def cmd_linetype(ctx):
    """Set the dash style of selected objects (Continuous/Dashed/…/ByLayer)."""
    from ..core import linetype as lt
    objs = yield SelectReq("Select objects to set linetype")
    if not objs:
        ctx.echo("Nothing selected.")
        return
    style = yield OptionReq("Linetype", options=["ByLayer", *lt.LINETYPES],
                            default="ByLayer")
    ctx.scene.update_many([o.id for o in objs], linetype=style)
    ctx.echo(f"Set linetype '{style}' on {len(objs)} object(s).")


@command("printwidth", aliases=("plotweight", "printweight"),
         label="Print width")
def cmd_printwidth(ctx):
    """Set the pen width selected objects plot with, or ByLayer.

    A width of their own in millimetres, Default for the printer's, or
    ByLayer to take their layer's again."""
    objs = yield SelectReq("Select objects to set print width")
    if not objs:
        ctx.echo("Nothing selected.")
        return
    answer = yield TextReq("Print width in mm, Default or ByLayer",
                           default="ByLayer")
    text = (answer or "ByLayer").strip().lower().removesuffix("mm").strip()
    if text in ("bylayer", "by layer"):
        width, said = None, "ByLayer"
    elif text == "default":
        width, said = 0.0, "Default"
    else:
        try:
            width = max(0.0, float(text))
        except ValueError:
            ctx.echo(f"Not a print width: '{answer}'.")
            return
        said = f"{width:g} mm"
    ctx.scene.update_many([o.id for o in objs], print_width=width)
    ctx.echo(f"Set print width {said} on {len(objs)} object(s).")


@command("setusertext", aliases=("setattributeusertext",),
         label="Set user text")
def cmd_setusertext(ctx):
    """Set a key of user text on the selected objects, as Rhino's
    SetUserText does.

    The key, then its value; no value takes the key away. A key already
    there under another case is the same key, and keeps its spelling."""
    from ..core import user_text
    objs = yield SelectReq("Select objects to set user text on")
    if not objs:
        ctx.echo("Nothing selected.")
        return
    key = ((yield TextReq("Key")) or "").strip()
    if not key:
        ctx.echo("A key needs a name.")
        return
    value = yield TextReq(f"Value for {key} (Enter for none, which takes "
                          "the key away)", default="")
    with ctx.scene.batched():
        for o in objs:
            ctx.scene.update(o.id, user_text=user_text.with_value(
                o.user_text, key, value))
    ctx.echo(f"Set {key} = {value} on {len(objs)} object(s)." if value
             else f"Took {key} off {len(objs)} object(s).")


@command("getusertext", label="Get user text", mutates=False)
def cmd_getusertext(ctx):
    """Report the user text on the selected objects: one key, or all.

    As Rhino's GetUserText does: one key's value, or with Enter every
    key."""
    from ..core import user_text
    objs = yield SelectReq("Select objects to read user text from")
    if not objs:
        ctx.echo("Nothing selected.")
        return
    key = ((yield TextReq("Key (Enter for all of them)", default=""))
           or "").strip()
    for o in objs:
        text = o.user_text or {}
        if key:
            held = user_text.key_in(text, key)
            ctx.echo(f"{o.name}: {held} = {text[held]}" if held is not None
                     else f"{o.name} has no {key}.")
        elif text:
            ctx.echo("\n".join([f"{o.name}:", *(f"  {k} = {v}"
                                                for k, v in text.items())]))
        else:
            ctx.echo(f"{o.name} has no user text.")


@command("sectionhatch", aliases=("sectionstyle",), label="Section hatch")
def cmd_sectionhatch(ctx):
    """Set how a section cut through selected objects is filled.

    ByLayer, or a hatch of their own, which starts from the first one's
    layer's angle, spacing and colour."""
    from ..core.layers import section_fill_dict
    from ..core.layout import pattern_label, pattern_named, section_fills_of
    objs = yield SelectReq("Select objects to set section hatch")
    if not objs:
        ctx.echo("Nothing selected.")
        return
    pattern = yield OptionReq(
        "Section hatch",
        options=["ByLayer", *(pattern_label(p)
                              for p in section_fills_of(ctx.scene))],
        default="ByLayer")
    if pattern == "ByLayer":
        ctx.scene.update_many([o.id for o in objs], section_fill=None)
        ctx.echo(f"{len(objs)} object(s) hatched by layer.")
        return
    layer = ctx.scene.layers.get(objs[0].layer_id)
    angle, spacing = layer.hatch_angle, layer.hatch_spacing
    pattern = pattern_named(ctx.scene, pattern) or pattern
    if pattern.lower() not in ("none", "solid"):
        angle = yield NumberReq("Hatch angle (degrees)", default=angle)
        spacing = yield NumberReq("Hatch spacing on paper (mm)",
                                  default=spacing, minimum=0.2)
    fill = section_fill_dict(pattern, angle, spacing, layer.hatch_color,
                             layer.cut_line_width, layer.cut_line_color,
                             layer.hatch_background)
    # one notification, not one an object; each gets its own copy
    with ctx.scene.batched():
        for o in objs:
            ctx.scene.update(o.id, section_fill=dict(fill))
    ctx.echo(f"Section hatch {fill['pattern']} on {len(objs)} object(s).")


def _reorder(scene, objs, mode: str):
    orders = [o.draw_order for o in scene.all()] or [0]
    hi, lo = max(orders), min(orders)
    # one notification, not one an object; not update_many, since each
    # object lands at its own order
    with scene.batched():
        for i, o in enumerate(objs):
            if mode == "front":
                scene.update(o.id, draw_order=hi + 1 + i)
            elif mode == "back":
                scene.update(o.id, draw_order=lo - 1 - i)
            elif mode == "forward":
                scene.update(o.id, draw_order=o.draw_order + 1)
            elif mode == "backward":
                scene.update(o.id, draw_order=o.draw_order - 1)


@command("bringtofront", aliases=("bf",), label="Bring to front")
def cmd_bringtofront(ctx):
    """Draw the selected objects on top of overlapping ones."""
    objs = yield SelectReq("Select objects to bring to front")
    if objs:
        _reorder(ctx.scene, objs, "front")
        ctx.echo(f"Brought {len(objs)} object(s) to front.")


@command("sendtoback", aliases=("sb",), label="Send to back")
def cmd_sendtoback(ctx):
    """Draw the selected objects behind overlapping ones."""
    objs = yield SelectReq("Select objects to send to back")
    if objs:
        _reorder(ctx.scene, objs, "back")
        ctx.echo(f"Sent {len(objs)} object(s) to back.")


@command("bringforward", aliases=("bringforwards",),
         label="Bring forward")
def cmd_bringforward(ctx):
    """Nudge the selected objects one step towards the front."""
    objs = yield SelectReq("Select objects to bring forward")
    if objs:
        _reorder(ctx.scene, objs, "forward")
        ctx.echo(f"Brought {len(objs)} object(s) forward.")


@command("sendbackward", aliases=("sendbackwards",),
         label="Send backward")
def cmd_sendbackward(ctx):
    """Nudge the selected objects one step towards the back."""
    objs = yield SelectReq("Select objects to send backward")
    if objs:
        _reorder(ctx.scene, objs, "backward")
        ctx.echo(f"Sent {len(objs)} object(s) backward.")


def _resolve_layer(ctx, raw_name: str):
    """The layer called `raw_name`, made if it is missing; None if blank."""
    name = raw_name.strip()
    if not name:
        ctx.echo("No layer name given.")
        return None
    layer = ctx.scene.layers.find_by_name(name)
    if layer is None:
        layer = ctx.scene.layers.create(name)
        ctx.echo(f"Created layer {layer.name}.")
    return layer


@command("changelayer", aliases=("tolayer",), label="Change layer")
def cmd_changelayer(ctx):
    """Move objects to a layer by name (created if missing)."""
    objs = yield SelectReq("Select objects to move to a layer")
    name = yield TextReq("Layer name")
    layer = _resolve_layer(ctx, name)
    if layer is None:
        return
    ctx.scene.update_many([o.id for o in objs], layer_id=layer.id)
    ctx.scene.notify("layers")
    ctx.echo(f"Moved {len(objs)} object(s) to {layer.name}.")


@command("copytolayer", label="Copy to layer")
def cmd_copytolayer(ctx):
    """Copy objects to a layer by name (created if missing)."""
    objs = yield SelectReq("Select objects to copy to a layer")
    name = yield TextReq("Layer name")
    layer = _resolve_layer(ctx, name)
    if layer is None:
        return
    copies = ctx.scene.copy_to_layer([o.id for o in objs], layer.id)
    # the originals stay selected, as after Copy and the layer menu's Copy
    ctx.select_result(objs)
    ctx.echo(f"Copied {len(copies)} object(s) to {layer.name}.")


@command("audit", label="Check geometry", mutates=False)
def cmd_audit(ctx):
    """Check every object's geometry for validity."""
    bad = []
    for o in ctx.scene.all():
        try:
            if not g.is_valid(o.shape):
                bad.append(o.name)
        except Exception:
            bad.append(o.name)
    if bad:
        ctx.echo(f"{len(bad)} invalid object(s): " + ", ".join(bad))
    else:
        ctx.echo(f"All {len(ctx.scene.all())} object(s) are valid.")
    yield from ()
