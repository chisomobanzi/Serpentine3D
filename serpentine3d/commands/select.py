"""Selection commands: filters, inversion, isolation."""

from .base import OptionReq, SelectReq, TextReq, command


def _select_kind(ctx, kind: str, label: str):
    ids = [o.id for o in ctx.scene.selectable_objects() if o.kind == kind]
    ctx.selection.set(ids)
    ctx.echo(f"Selected {len(ids)} {label}.")


@command("selcrv", aliases=("selcurves",), label="Select curves",
         mutates=False)
def cmd_selcrv(ctx):
    """Select every curve."""
    _select_kind(ctx, "curve", "curve(s)")
    yield from ()


def _curve_is_closed(shape) -> bool:
    """Closed when every piece is: an offset to both sides of a circle is
    two rings in one compound, and one open piece makes the whole open."""
    from ..core import geometry as g
    from ..core import occ
    if shape.ShapeType() != occ.COMPOUND:
        return g.is_closed_curve(shape)
    pieces = g.joined_pieces(shape)
    return bool(pieces) and all(_curve_is_closed(p) for p in pieces)


def _select_curves(ctx, *, closed: bool):
    from ..core.text import TextShape
    # Text and block instances count as curves elsewhere, but neither is a
    # curve to open or close.
    ids = [
        o.id for o in ctx.scene.selectable_objects()
        if o.kind == "curve" and not o.block_id
        and not isinstance(o.shape, TextShape)
        and _curve_is_closed(o.shape) is closed
    ]
    ctx.selection.set(ids)
    label = "closed curve(s)" if closed else "open curve(s)"
    ctx.echo(f"Selected {len(ids)} {label}.")


@command("selclosedcrv", aliases=("selclosedcurves",),
         label="Select closed curves", mutates=False)
def cmd_selclosedcrv(ctx):
    """Select every closed curve."""
    _select_curves(ctx, closed=True)
    yield from ()


@command("selopencrv", aliases=("selopencurves",),
         label="Select open curves", mutates=False)
def cmd_selopencrv(ctx):
    """Select every open curve."""
    _select_curves(ctx, closed=False)
    yield from ()


@command("selhatch", aliases=("selhatches",), label="Select hatches",
         mutates=False)
def cmd_selhatch(ctx):
    """Select every hatch."""
    _select_kind(ctx, "hatch", "hatch(es)")
    yield from ()


@command("selsrf", aliases=("selsurfaces",), label="Select surfaces",
         mutates=False)
def cmd_selsrf(ctx):
    """Select every surface."""
    _select_kind(ctx, "surface", "surface(s)")
    yield from ()


@command("selpt", aliases=("selpoints",), label="Select points",
         mutates=False)
def cmd_selpt(ctx):
    """Select every point."""
    _select_kind(ctx, "point", "point(s)")
    yield from ()


@command("selsolid", aliases=("selsolids",), label="Select solids",
         mutates=False)
def cmd_selsolid(ctx):
    """Select every solid."""
    _select_kind(ctx, "solid", "solid(s)")
    yield from ()


@command("selpointcloud", aliases=("selpc", "selpointclouds"),
         label="Select point clouds", mutates=False)
def cmd_selpointcloud(ctx):
    """Select every point cloud."""
    _select_kind(ctx, "pointcloud", "point cloud(s)")
    yield from ()


@command("sellayer", label="Select by layer", mutates=False)
def cmd_sellayer(ctx):
    """Select every object on the layer you name."""
    name = yield TextReq("Layer name")
    layer = ctx.scene.layers.find_by_name(name)
    if layer is None:
        ctx.echo(f"No layer named '{name}'.")
        return
    ids = [o.id for o in ctx.scene.selectable_objects()
           if o.layer_id == layer.id]
    ctx.selection.set(ids)
    ctx.echo(f"Selected {len(ids)} object(s) on '{layer.name}'.")


@command("selname", label="Select by name", mutates=False)
def cmd_selname(ctx):
    """Select objects whose name contains the given text."""
    text = yield TextReq("Name contains")
    needle = text.lower()
    ids = [o.id for o in ctx.scene.selectable_objects()
           if needle in o.name.lower()]
    ctx.selection.set(ids)
    ctx.echo(f"Selected {len(ids)} object(s) matching '{text}'.")


def _color_key(rgb: tuple[float, float, float]) -> tuple[int, int, int]:
    """Compare display colours at 8-bit RGB precision."""
    return tuple(round(float(c) * 255) for c in rgb[:3])


@command("selcolor", label="Select by colour", mutates=False)
def cmd_selcolor(ctx):
    """Select objects with the same display colour as the picked object(s)."""
    objs = yield SelectReq("Select objects to match colour")
    targets = {_color_key(ctx.scene.color_of(o)) for o in objs}
    ids = [
        o.id for o in ctx.scene.selectable_objects()
        if _color_key(ctx.scene.color_of(o)) in targets
    ]
    ctx.selection.set(ids)
    ctx.echo(f"Selected {len(ids)} object(s) matching colour.")


@command("sellast", label="Select last", mutates=False)
def cmd_sellast(ctx):
    """Select the object added to the model most recently."""
    objs = ctx.scene.all()
    if objs:
        ctx.selection.set([objs[-1].id])
        ctx.echo(f"Selected {objs[-1].name}.")
    else:
        ctx.echo("Scene is empty.")
    yield from ()


@command("invert",
         aliases=("selinv",), label="Invert selection", mutates=False)
def cmd_invert(ctx):
    """Select everything that is not selected, and deselect the rest."""
    current = set(ctx.selection.ids)
    ids = [o.id for o in ctx.scene.selectable_objects()
           if o.id not in current]
    ctx.selection.set(ids)
    ctx.echo(f"Selection inverted: {len(ids)} object(s).")
    yield from ()


@command("isolate")
def cmd_isolate(ctx):
    """Hide everything except the objects you pick, until Unisolate."""
    from ..core import clipping
    objs = yield SelectReq("Select objects to isolate")
    keep = {o.id for o in objs}
    hidden = [o.id for o in ctx.scene.all()
              if o.id not in keep and o.visible]
    in_sight = clipping.in_sight(ctx.scene)
    ctx.scene.update_many(hidden, visible=False)
    ctx._isolated = getattr(ctx, "_isolated", [])
    ctx._isolated.extend(hidden)
    ctx.echo(f"Isolated {len(keep)} object(s); {len(hidden)} hidden. "
             "Run 'unisolate' to restore.")
    # a hidden clipping plane still cuts what is left in sight
    note = clipping.still_cuts(clipping.hidden_since(ctx.scene, in_sight))
    if note:
        ctx.echo(note)


@command("unisolate")
def cmd_unisolate(ctx):
    """Show again everything that Isolate hid."""
    # what was picked among the isolated stays picked, as `show` leaves it
    ctx.keep_selection()
    hidden = getattr(ctx, "_isolated", [])
    n = ctx.scene.update_many((i for i in hidden if ctx.scene.get(i)),
                              visible=True)
    ctx._isolated = []
    ctx.echo(f"Restored {n} object(s).")
    yield from ()


@command("selfilter", aliases=("selectionfilter",),
         label="Selection filter", mutates=False)
def cmd_selfilter(ctx):
    """Restrict viewport picking to one kind of object (Off = anything).
    'selfiltertoggle' (F6-style) pauses/resumes without forgetting."""
    kind = yield OptionReq(
        "Selectable objects",
        options=["Off", "Curves", "Surfaces", "Solids", "Meshes", "SubDs",
                 "Points"],
        default="Off")
    sel = ctx.selection
    if kind == "Off":
        sel.filter_active = False
        sel.filter_kinds = set()
        ctx.echo("Selection filter off — clicking selects anything.")
    else:
        sel.filter_kinds = {kind.lower().rstrip("es") if kind == "Meshes"
                            else kind.lower().rstrip("s")}
        sel.filter_active = True
        ctx.echo(f"Selection filter: only {kind.lower()} are clickable "
                 "(sel* commands ignore the filter).")
    if ctx.window is not None:
        ctx.window._update_status()


@command("selfiltertoggle", aliases=("sft",),
         label="Toggle selection filter", mutates=False)
def cmd_selfiltertoggle(ctx):
    """Pause/resume the selection filter without changing its kind."""
    sel = ctx.selection
    if not sel.filter_kinds:
        ctx.echo("No selection filter set — choose one with 'selfilter'.")
    else:
        sel.filter_active = not sel.filter_active
        state = "on" if sel.filter_active else "paused"
        kinds = ", ".join(sorted(sel.filter_kinds))
        ctx.echo(f"Selection filter {state} ({kinds}).")
    if ctx.window is not None:
        ctx.window._update_status()
    yield from ()


@command("seldup", label="Select duplicates", mutates=False)
def cmd_seldup(ctx):
    """Select later duplicates of identical, identically-placed objects."""
    from ..core import geometry as g

    def _key(o):
        (mn, mx) = g.bbox(o.shape)
        if o.kind == "solid":
            meas = g.volume(o.shape)
        elif o.kind == "surface":
            meas = g.surface_area(o.shape)
        elif o.kind == "curve":
            meas = g.curve_length(o.shape)
        else:
            meas = 0.0
        return (o.kind,
                tuple(round(v, 4) for v in (*mn, *mx)),
                round(meas, 4))

    seen, dups = set(), []
    for o in ctx.scene.selectable_objects():
        k = _key(o)
        if k in seen:
            dups.append(o.id)
        else:
            seen.add(k)
    ctx.selection.set(dups)
    ctx.echo(f"Selected {len(dups)} duplicate object(s)."
             if dups else "No duplicates found.")
    yield from ()


@command("selprev", label="Select previous", mutates=False)
def cmd_selprev(ctx):
    """Restore the previous selection."""
    prev = [i for i in ctx.selection.previous_ids
            if ctx.scene.get(i) is not None]
    if not prev:
        ctx.echo("No previous selection.")
    else:
        ctx.selection.set(prev)
        ctx.echo(f"Restored {len(prev)} object(s).")
    yield from ()
