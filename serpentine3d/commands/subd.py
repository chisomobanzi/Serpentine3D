"""Sub-D commands: smooth objects modelled by pushing a polygon cage
around (#75). The cage's maths is core/subd.py; its primitives and
conversions core/subd_build.py."""

from __future__ import annotations

import math

from ..core import geometry as g
from ..core import subd_build as sb
from .base import PointReq, SelectReq, command
from .typed_measure import pick_radius


def _count(ctx, name: str, default: int, low: int = 1, high: int = 64):
    """An integer option chip's value, held to a sensible range."""
    try:
        n = int(float(ctx.opt(name, str(default))))
    except ValueError:
        n = default
    return max(low, min(high, n))


def _made(ctx, shape, what: str):
    obj = ctx.scene.add(shape)
    ctx.echo(f"Created {obj.name}: a Sub-D {what} of {shape.n_faces} "
             f"faces. Ctrl+Shift-click a face, edge or vertex to move it.")
    return obj


@command("subdbox", label="Sub-D box")
def cmd_subdbox(ctx):
    """Sub-D box from a base and height; its surface rounds off inside it."""
    choices = {"XCount": ["2"], "YCount": ["2"], "ZCount": ["2"]}
    c1 = yield PointReq("First corner of base", choices=choices)
    cp = ctx.cplane
    u1, v1, w1 = cp.from_world(c1)
    xdir = tuple(cp.xdir)
    up = tuple(float(a) for a in cp.normal)

    def counts():
        return (_count(ctx, "XCount", 2), _count(ctx, "YCount", 2),
                _count(ctx, "ZCount", 2))

    def _base_to(p):
        u2, v2, _w = cp.from_world(p)
        if abs(u2 - u1) < 1e-9 or abs(v2 - v1) < 1e-9:
            return None
        return g.make_polyline(
            [cp.to_world(u1, v1, w1), cp.to_world(u2, v1, w1),
             cp.to_world(u2, v2, w1), cp.to_world(u1, v2, w1)], closed=True)

    c2 = yield PointReq("Opposite corner of base", rubber_from=c1,
                        preview_fn=_base_to, choices=choices)
    u2, v2, _w = cp.from_world(c2)
    if abs(u2 - u1) < 1e-9 or abs(v2 - v1) < 1e-9:
        ctx.echo("Zero width — no Sub-D box created.")
        return

    def _box_to(p):
        h = cp.from_world(p)[2] - w1
        if abs(h) < 1e-9:
            return None
        return sb.box(c1, (u2 - u1, v2 - v1, h), counts(), xdir, up)

    hp = yield PointReq("Height (click, or type a number)",
                        axis_lock=(c2, up), number_from=(c2, up),
                        rubber_from=c2, preview_fn=_box_to, choices=choices)
    shape = _box_to(hp)
    if shape is None:
        ctx.echo("Zero height — no Sub-D box created.")
        return
    _made(ctx, shape, "box")


@command("subdsphere", label="Sub-D sphere")
def cmd_subdsphere(ctx):
    """Sub-D sphere: a cube's cage fitted so its surface is the sphere."""
    choices = {"Divisions": ["2"]}
    center = yield PointReq("Center of sphere", choices=choices)
    cp = ctx.cplane

    def _sphere_to(p):
        r = math.dist(center, p)
        if r < 1e-9:
            return None
        return sb.sphere(center, r, _count(ctx, "Divisions", 2, high=16),
                         tuple(cp.xdir), tuple(cp.normal))

    rp = yield from pick_radius(ctx, center, tuple(cp.xdir), _sphere_to)
    shape = _sphere_to(rp)
    if shape is None:
        ctx.echo("Zero radius — no Sub-D sphere created.")
        return
    _made(ctx, shape, "sphere")


def _barrel(ctx, what: str, build, choices: dict):
    """Base centre, radius, height: the cylinder's and the cone's way."""
    base = yield PointReq("Center of base", choices=choices)
    cp = ctx.cplane
    up = tuple(float(a) for a in cp.normal)
    w0 = cp.from_world(base)[2]

    def _circle_to(p):
        r = math.dist(base, p)
        return g.make_circle(base, r, up) if r > 1e-9 else None

    rp = yield from pick_radius(ctx, base, tuple(cp.xdir), _circle_to)
    r = math.dist(base, rp)

    def _to(p):
        h = cp.from_world(p)[2] - w0
        if r < 1e-9 or abs(h) < 1e-9:
            return None
        return build(base, r, h, tuple(cp.xdir), up)

    hp = yield PointReq("Height (click, or type a number)",
                        axis_lock=(base, up), number_from=(base, up),
                        preview_fn=_to, choices=choices)
    shape = _to(hp)
    if shape is None:
        ctx.echo(f"Zero radius or height — no Sub-D {what} created.")
        return
    _made(ctx, shape, what)


@command("subdcylinder", label="Sub-D cylinder")
def cmd_subdcylinder(ctx):
    """Sub-D cylinder; Caps=No leaves it an open tube, as for a cup."""
    choices = {"AroundCount": ["8"], "VerticalCount": ["2"],
               "Caps": ["Yes", "No"], "CreaseRims": ["No", "Yes"]}

    def build(base, r, h, xdir, up):
        return sb.cylinder(
            base, r, h, _count(ctx, "AroundCount", 8, 3),
            _count(ctx, "VerticalCount", 2),
            caps=ctx.opt("Caps", "Yes") == "Yes",
            creased_rims=ctx.opt("CreaseRims", "No") == "Yes",
            xdir=xdir, normal=up)
    yield from _barrel(ctx, "cylinder", build, choices)


@command("subdcone", label="Sub-D cone")
def cmd_subdcone(ctx):
    """Sub-D cone: rings narrowing to a point."""
    choices = {"AroundCount": ["8"], "VerticalCount": ["2"],
               "Caps": ["Yes", "No"]}

    def build(base, r, h, xdir, up):
        return sb.cone(base, r, h, _count(ctx, "AroundCount", 8, 3),
                       _count(ctx, "VerticalCount", 2),
                       caps=ctx.opt("Caps", "Yes") == "Yes",
                       xdir=xdir, normal=up)
    yield from _barrel(ctx, "cone", build, choices)


@command("subdtorus", label="Sub-D torus")
def cmd_subdtorus(ctx):
    """Sub-D torus fitted to its two radii."""
    choices = {"AroundCount": ["8"], "TubeCount": ["6"]}
    center = yield PointReq("Center of torus", choices=choices)
    cp = ctx.cplane
    up = tuple(float(a) for a in cp.normal)

    def _ring_to(p):
        r = math.dist(center, p)
        return g.make_circle(center, r, up) if r > 1e-9 else None

    rp = yield from pick_radius(
        ctx, center, tuple(cp.xdir), _ring_to,
        radius_prompt="Major radius (click, or type a number)",
        diameter_prompt="Major diameter (click, or type a number)")
    r1 = math.dist(center, rp)
    if r1 < 1e-9:
        ctx.echo("Zero major radius — no Sub-D torus created.")
        return
    u, v, w = cp.from_world(center)
    ring = cp.to_world(u + r1, v, w)

    def _torus_to(p):
        r2 = math.dist(ring, p)
        if r2 < 1e-9 or r2 >= r1:
            return None
        return sb.torus(center, r1, r2, _count(ctx, "AroundCount", 8, 3),
                        _count(ctx, "TubeCount", 6, 3),
                        tuple(cp.xdir), up)

    tp = yield from pick_radius(
        ctx, ring, tuple(cp.xdir), _torus_to,
        radius_prompt="Minor (tube) radius (click, or type a number)",
        diameter_prompt="Minor (tube) diameter (click, or type a number)")
    shape = _torus_to(tp)
    if shape is None:
        ctx.echo("The tube's radius must be more than zero and less than the "
                 "ring's — no Sub-D torus created.")
        return
    _made(ctx, shape, "torus")


@command("subdplane", label="Sub-D plane")
def cmd_subdplane(ctx):
    """Open Sub-D sheet whose corners stay where they are put."""
    choices = {"XCount": ["2"], "YCount": ["2"]}
    c1 = yield PointReq("First corner", choices=choices)
    cp = ctx.cplane
    u1, v1, w1 = cp.from_world(c1)

    def _plane_to(p):
        u2, v2, _w = cp.from_world(p)
        if abs(u2 - u1) < 1e-9 or abs(v2 - v1) < 1e-9:
            return None
        return sb.plane(c1, (u2 - u1, v2 - v1),
                        (_count(ctx, "XCount", 2), _count(ctx, "YCount", 2)),
                        tuple(cp.xdir), tuple(cp.normal))

    c2 = yield PointReq("Opposite corner", rubber_from=c1,
                        preview_fn=_plane_to, choices=choices)
    shape = _plane_to(c2)
    if shape is None:
        ctx.echo("Zero width — no Sub-D plane created.")
        return
    _made(ctx, shape, "plane")


@command("tosubd", aliases=("meshtosubd",), label="To Sub-D")
def cmd_tosubd(ctx):
    """Turn meshes, polygon solids and NURBS surfaces into Sub-D cages."""
    choices = {"Quads": ["Yes", "No"]}
    objs = yield SelectReq("Select meshes, solids or surfaces to turn into "
                           "Sub-D", kinds=("mesh", "solid", "surface",
                                           "compound"),
                           choices=choices)
    quads = ctx.opt("Quads", "Yes") == "Yes"
    done = []
    for o in objs:
        try:
            if o.kind == "mesh":
                shape = sb.from_mesh(o.shape, quads=quads)
            else:
                shape = sb.from_brep(o.shape)
        except (ValueError, g.GeometryError) as exc:
            ctx.echo(f"{o.name}: {exc}")
            continue
        done.append(ctx.scene.replace_shape(o.id, shape))
        ctx.echo(f"{o.name}: a Sub-D of {shape.n_faces} faces.")
    ctx.select_result(done)


def _subd_in_hand(ctx) -> list:
    """The Sub-Ds selected, or whose parts are held."""
    ids = [o.id for o in ctx.selection.objects() if o.kind == "subd"]
    for oid, _kind, _i in getattr(ctx.selection, "subobjects", ()):
        obj = ctx.scene.get(oid)
        if obj is not None and obj.kind == "subd" and oid not in ids:
            ids.append(oid)
    return ids


@command("subddisplaytoggle", aliases=("subdtoggle",),
         label="Sub-D smooth / box")
def cmd_subddisplaytoggle(ctx):
    """Show Sub-Ds smooth or as their cage (Tab); the selected ones, else
    all of them."""
    ids = _subd_in_hand(ctx) or [o.id for o in ctx.scene.all()
                                 if o.kind == "subd"]
    if not ids:
        ctx.echo("There are no Sub-D objects to toggle.")
        return
        yield  # pragma: no cover
    shapes = [ctx.scene.get(i).shape for i in ids]
    # one way for all of them: box unless every one of them already is
    to = "smooth" if all(s.display == "box" for s in shapes) else "box"
    held = list(ctx.selection.subobjects)
    for i, s in zip(ids, shapes):
        ctx.scene.replace_shape(i, s.with_display(to))
    # still holding what was held: the cage is the same cage
    ctx.result_subobjects = held
    ctx.echo(f"{len(ids)} Sub-D object(s) shown {to}.")


def _held_subd(ctx) -> dict:
    """{obj_id: {"face"|"edge"|"vertex": [index]}} for held Sub-D parts.
    Read before the first question, which would let go of them."""
    out: dict = {}
    for oid, kind, i in getattr(ctx.selection, "subobjects", ()):
        obj = ctx.scene.get(oid)
        if obj is None or obj.kind != "subd":
            continue
        kind = "vertex" if kind == "cv" else kind
        if kind in ("face", "edge", "vertex"):
            out.setdefault(oid, {}).setdefault(kind, []).append(int(i))
    return out


def _sharpness(text: str):
    """How sharp a crease was asked to be: a number of steps, or hard."""
    t = text.strip().lower()
    if t in ("", "hard", "h", "inf", "infinite", "sharp"):
        return math.inf
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v >= 0 else None


@command("crease", label="Crease Sub-D edges")
def cmd_crease(ctx):
    """Crease held Sub-D edges, the outline of held faces, and make held
    vertices corners; a number of steps makes the crease soft."""
    from .base import TextReq
    held = _held_subd(ctx)
    keep = list(ctx.selection.subobjects)
    if not held:
        ctx.echo("Ctrl+Shift-click Sub-D edges, faces or vertices first, "
                 "then run crease.")
        return
    while True:
        ans = yield TextReq("Crease sharpness: Enter for a hard crease, or "
                            "how many steps it holds (e.g. 2)",
                            default="Hard")
        s = _sharpness(str(ans))
        if s is not None:
            break
        ctx.echo(f"'{ans}' is not a sharpness: Hard, or a number.")
    n_edges = n_corners = 0
    for oid, parts in held.items():
        shape = ctx.scene.get(oid).shape
        edges = set(parts.get("edge", ()))
        edges.update(shape.outline_edges(parts.get("face", ())))
        keys = [shape.edge_keys()[e] for e in sorted(edges)
                if 0 <= e < shape.n_edges]
        out = shape.with_creases({k: s for k in keys})
        verts = parts.get("vertex", ())
        if verts:
            out = out.with_corners({v: s for v in verts})
        ctx.scene.replace_shape(oid, out)
        n_edges += len(keys)
        n_corners += len(verts)
    ctx.result_subobjects = keep
    how = "hard" if math.isinf(s) else f"sharpness {s:g}"
    said = [f"{n_edges} edge(s)"] if n_edges else []
    if n_corners:
        said.append(f"{n_corners} corner(s)")
    ctx.echo(f"Creased {' and '.join(said)}, {how}.")


@command("removecrease", aliases=("uncrease",), label="Remove Sub-D crease")
def cmd_removecrease(ctx):
    """Smooth held Sub-D edges, faces' outlines and corners again; with
    whole Sub-Ds selected, every crease on them."""
    held = _held_subd(ctx)
    keep = list(ctx.selection.subobjects)
    if not held:
        objs = yield SelectReq("Select Sub-Ds to take every crease off",
                               kinds=("subd",))
        for o in objs:
            s = o.shape
            ctx.scene.replace_shape(o.id, s.with_creases(
                {k: 0 for k in s.creases}).with_corners(
                {v: 0 for v in s.corners}))
        ctx.echo(f"Took every crease off {len(objs)} Sub-D(s).")
        return
    for oid, parts in held.items():
        shape = ctx.scene.get(oid).shape
        edges = set(parts.get("edge", ()))
        edges.update(shape.outline_edges(parts.get("face", ())))
        keys = [shape.edge_keys()[e] for e in sorted(edges)
                if 0 <= e < shape.n_edges]
        out = shape.with_creases({k: 0 for k in keys})
        out = out.with_corners({v: 0 for v in parts.get("vertex", ())})
        ctx.scene.replace_shape(oid, out)
    ctx.result_subobjects = keep
    ctx.echo("Crease removed.")
