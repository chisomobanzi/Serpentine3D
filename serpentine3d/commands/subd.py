"""Sub-D commands: smooth objects modelled by pushing a polygon cage
around (#75). The cage's maths is core/subd.py; its primitives and
conversions core/subd_build.py."""

from __future__ import annotations

import math

import numpy as np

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
        ctx.echo("Zero width: no Sub-D box created.")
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
        ctx.echo("Zero height: no Sub-D box created.")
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
        ctx.echo("Zero radius: no Sub-D sphere created.")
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
        ctx.echo(f"Zero radius or height: no Sub-D {what} created.")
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
        ctx.echo("Zero major radius: no Sub-D torus created.")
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
                 "ring's. No Sub-D torus created.")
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
        ctx.echo("Zero width: no Sub-D plane created.")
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
    """Show Sub-Ds smooth or as their cage (Tab).

    The selected ones, or every Sub-D when none is."""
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
    """Make held Sub-D edges sharp, hard or for a number of steps.

    Held faces crease their outline and held vertices become corners."""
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


@command("removecrease", aliases=("uncrease",), label="Remove Sub-D creases")
def cmd_removecrease(ctx):
    """Smooth held Sub-D edges, face outlines and corners again.

    With whole Sub-Ds selected instead, every crease on them goes."""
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


# -- modelling on held parts ---------------------------------------------------

def _need(ctx, held: dict, kinds: tuple, what: str) -> dict:
    """Only the held parts of these kinds, or a word on how to hold them."""
    out = {}
    for oid, parts in held.items():
        mine = {k: v for k, v in parts.items() if k in kinds}
        if mine:
            out[oid] = mine
    if not out:
        ctx.echo(f"Ctrl+Shift-click the Sub-D {what} first, then run "
                 f"{ctx.current_command or 'the command'} again.")
    return out


def _each(ctx, held: dict, edit) -> int:
    """`edit(shape, parts)` on each held Sub-D, its answer put back; how
    many it changed. An edit that cannot be done says why."""
    done = 0
    for oid, parts in held.items():
        obj = ctx.scene.get(oid)
        try:
            out = edit(obj.shape, parts)
        except ValueError as exc:
            ctx.echo(f"{obj.name}: {exc}")
            continue
        if out is not obj.shape:
            ctx.scene.replace_shape(oid, out)
            done += 1
    return done


@command("extrudesubd", aliases=("subdextrude",), label="Extrude Sub-D")
def cmd_extrudesubd(ctx):
    """Pull held Sub-D faces out by a distance, walls and all.

    Held open edges grow a strip. Ctrl+drag on the gumball does it by
    hand."""
    from ..core import subd_edit as se
    held = _need(ctx, _held_subd(ctx), ("face", "edge"), "faces or open "
                 "edges to extrude")
    keep = list(ctx.selection.subobjects)
    if not held:
        return

    def _pulled(shape, parts, d):
        out = shape
        if parts.get("face"):
            out = se.extrude_faces(out, parts["face"], distance=d)
        if parts.get("edge"):
            lim = out.part_points(edges=parts["edge"]).mean(axis=0)
            mid = out.part_points(faces=range(out.n_faces)).mean(axis=0)
            away = lim - mid
            n = np.linalg.norm(away)
            out = se.extrude_edges(out, parts["edge"],
                                   away / n * d if n > 1e-12 else away)
        return out

    # dragged or typed along the held faces' mean normal, from their middle
    oid0, parts0 = next(iter(held.items()))
    first = ctx.scene.get(oid0).shape
    anchor = first.part_points(parts0.get("face", ()),
                               parts0.get("edge", ())).mean(axis=0)
    way = np.zeros(3)
    for f in parts0.get("face", ()):
        axes = first.face_axes(f)
        if axes is not None:
            way += axes[2]
    if np.linalg.norm(way) < 1e-12:
        way = np.asarray(ctx.cplane.normal, float)
    way = way / np.linalg.norm(way)
    anchor_t = tuple(float(c) for c in anchor)
    way_t = tuple(float(c) for c in way)

    def _distance(p):
        return float(np.dot(np.subtract(p, anchor), way))

    def _preview(p):
        d = _distance(p)
        if abs(d) < 1e-12:
            return None
        shapes = [_pulled(ctx.scene.get(oid).shape, parts, d)
                  for oid, parts in held.items()]
        return shapes[0] if len(shapes) == 1 else None

    p = yield PointReq("Extrusion distance (click, or type a number)",
                       axis_lock=(anchor_t, way_t),
                       number_from=(anchor_t, way_t), rubber_from=anchor_t,
                       preview_fn=_preview)
    d = _distance(p)
    if abs(d) < 1e-12:
        ctx.echo("Zero distance: nothing extruded.")
        return
    n = _each(ctx, held, lambda s, p: _pulled(s, p, d))
    ctx.result_subobjects = [e for e in keep if e[1] == "face"]
    ctx.echo(f"Extruded on {n} Sub-D(s).")


@command("insertedge", label="Insert Sub-D edge loop")
def cmd_insertedge(ctx):
    """Cut a new edge loop across each held Sub-D edge.

    The loop runs round the ring of quads the edge crosses, a fraction of
    the way along each edge of it."""
    from ..core import subd_edit as se
    from .base import NumberReq
    held = _need(ctx, _held_subd(ctx), ("edge",), "edges to cut a loop "
                 "across")
    if not held:
        return

    def _cut(shape, parts, t):
        keys = [shape.edge_keys()[e] for e in parts["edge"]]
        out = shape
        for k in keys:
            out = se.insert_edge_ring(out, out.edge_keys().index(k), t)
        return out

    def _preview(t):
        try:
            t = float(t)
        except (TypeError, ValueError):
            return None
        if not 0 < t < 1 or len(held) != 1:
            return None
        oid, parts = next(iter(held.items()))
        return _cut(ctx.scene.get(oid).shape, parts, t)

    while True:
        t = yield NumberReq("Where along the edge (0 to 1)", default=0.5,
                            preview_fn=_preview)
        if 0 < float(t) < 1:
            break
        ctx.echo("Somewhere between 0 and 1, not at either end.")
    n = _each(ctx, held, lambda s, p: _cut(s, p, float(t)))
    ctx.echo(f"Inserted an edge loop on {n} Sub-D(s).")


@command("mergefaces", label="Merge Sub-D faces")
def cmd_mergefaces(ctx):
    """Merge held Sub-D faces that touch into one polygon."""
    from ..core import subd_edit as se
    held = _need(ctx, _held_subd(ctx), ("face",), "faces to merge")
    if not held:
        return
        yield  # pragma: no cover
    n = _each(ctx, held, lambda s, p: se.merge_faces(s, p["face"]))
    ctx.echo(f"Merged faces on {n} Sub-D(s).")


@command("dissolve", aliases=("removeedge",), label="Dissolve Sub-D edges")
def cmd_dissolve(ctx):
    """Take held Sub-D edges out, merging the faces either side."""
    from ..core import subd_edit as se
    held = _need(ctx, _held_subd(ctx), ("edge",), "edges to dissolve")
    if not held:
        return
        yield  # pragma: no cover
    n = _each(ctx, held, lambda s, p: se.dissolve_edges(s, p["edge"]))
    ctx.echo(f"Dissolved edges on {n} Sub-D(s).")


@command("bridge", label="Bridge Sub-D faces")
def cmd_bridge(ctx):
    """Join two held Sub-D faces with a curving tube, such as a handle.

    The tube leaves each face square to it and curves between them."""
    from ..core import subd_edit as se
    from .base import IntReq
    held = _need(ctx, _held_subd(ctx), ("face",), "two faces to bridge")
    if not held:
        return
    pairs = [(oid, p["face"]) for oid, p in held.items()]
    if len(pairs) != 1 or len(pairs[0][1]) != 2:
        ctx.echo("Hold exactly two faces of one Sub-D to bridge them. "
                 "(Two Sub-Ds can be joined into one first.)")
        return
    oid, (f1, f2) = pairs[0]
    shape = ctx.scene.get(oid).shape

    def _preview(n):
        try:
            return se.bridge_faces(shape, f1, f2, int(n))
        except (TypeError, ValueError):
            return None

    n = yield IntReq("Segments along the bridge", default=4, minimum=1,
                     preview_fn=_preview)
    try:
        out = se.bridge_faces(shape, f1, f2, int(n))
    except ValueError as exc:
        ctx.echo(str(exc))
        return
    ctx.scene.replace_shape(oid, out)
    ctx.echo(f"Bridged with {int(n)} segment(s).")


@command("fill", aliases=("fillhole",), label="Fill Sub-D hole")
def cmd_fill(ctx):
    """Close the hole a held open Sub-D edge is on with one face.

    With whole Sub-Ds selected instead, every hole in them closes."""
    from ..core import subd_edit as se
    held = _held_subd(ctx)
    edges = _need(ctx, held, ("edge",), "rim edges of a hole") \
        if held else {}
    if held and not edges:
        return
    if not held:
        objs = yield SelectReq("Select Sub-Ds to close every hole in",
                               kinds=("subd",))
        edges = {}
        for o in objs:
            c = o.shape.topology.cage
            edges[o.id] = {"edge": np.flatnonzero(c.edge_nfaces == 1)
                           .tolist()}

    def _fill(shape, parts):
        keys = [shape.edge_keys()[e] for e in parts["edge"]]
        out = shape
        for k in keys:
            try:
                i = out.edge_keys().index(k)
            except ValueError:
                continue
            if out.topology.cage.edge_nfaces[i] == 1:
                out = se.fill_hole(out, i)
        return out
    n = _each(ctx, edges, _fill)
    ctx.echo(f"Filled holes in {n} Sub-D(s).")


@command("reflect", aliases=("subdmirror",), label="Reflect Sub-D")
def cmd_reflect(ctx):
    """Mirror a Sub-D half across a plane and weld the halves into one."""
    from ..core import subd_edit as se
    objs = yield SelectReq("Select the Sub-D half to reflect",
                           kinds=("subd",))
    p1 = yield PointReq("Start of the mirror plane")
    cp = ctx.cplane

    def _normal(p):
        n = np.cross(np.asarray(cp.normal, float), np.subtract(p, p1))
        if np.linalg.norm(n) < 1e-12:
            return None
        return n / np.linalg.norm(n)

    def _preview(p):
        n = _normal(p)
        if n is None or len(objs) != 1:
            return None
        return se.reflect(objs[0].shape, p1, n)

    p2 = yield PointReq("End of the mirror plane", rubber_from=p1,
                        preview_fn=_preview)
    n = _normal(p2)
    if n is None:
        ctx.echo("The two points are the same: nothing reflected.")
        return
    for o in objs:
        ctx.scene.replace_shape(o.id, se.reflect(o.shape, p1, n))
    ctx.echo(f"Reflected {len(objs)} Sub-D(s).")


@command("subdivide", label="Subdivide Sub-D cage")
def cmd_subdivide(ctx):
    """Make a Sub-D's cage one step finer, keeping its surface exactly."""
    from ..core import subd_edit as se
    objs = yield SelectReq("Select Sub-Ds to subdivide", kinds=("subd",))
    for o in objs:
        ctx.scene.replace_shape(o.id, se.subdivide(o.shape))
    ctx.echo(f"Subdivided {len(objs)} Sub-D(s).")


@command("inset", label="Inset Sub-D faces")
def cmd_inset(ctx):
    """Put a smaller face inside each held Sub-D face.

    A ring of quads joins the two: the start of a boss, a hole or a
    button."""
    from ..core import subd_edit as se
    from .base import NumberReq
    held = _need(ctx, _held_subd(ctx), ("face",), "faces to inset")
    keep = list(ctx.selection.subobjects)
    if not held:
        return

    def _preview(t):
        try:
            t = float(t)
        except (TypeError, ValueError):
            return None
        if not 0 < t < 1 or len(held) != 1:
            return None
        oid, parts = next(iter(held.items()))
        return se.inset_faces(ctx.scene.get(oid).shape, parts["face"], t)

    while True:
        t = yield NumberReq("How far in, as a fraction of the way to the "
                            "middle", default=0.2, preview_fn=_preview)
        if 0 < float(t) < 1:
            break
        ctx.echo("Somewhere between 0 and 1.")
    n = _each(ctx, held, lambda s, p: se.inset_faces(s, p["face"],
                                                     float(t)))
    ctx.result_subobjects = [e for e in keep if e[1] == "face"]
    ctx.echo(f"Inset faces on {n} Sub-D(s).")


def delete_held_subd_parts(ctx) -> bool:
    """Delete with Sub-D parts held: the held faces go, and the faces
    round a held vertex or edge. True if that is what Delete meant."""
    from ..core import subd_edit as se
    held = _held_subd(ctx)
    if not held:
        return False
    for oid, parts in held.items():
        obj = ctx.scene.get(oid)
        shape = obj.shape
        gone = set(parts.get("face", ()))
        verts = set(parts.get("vertex", ()))
        edges = [shape.edge_keys()[e] for e in parts.get("edge", ())]
        for i, f in enumerate(shape.faces()):
            if verts.intersection(f) or any(
                    set(k) <= set(f) and _on_edge(f, k) for k in edges):
                gone.add(i)
        try:
            ctx.scene.replace_shape(oid, se.delete_faces(shape, gone))
        except ValueError:
            ctx.scene.remove(oid)
            ctx.echo(f"{obj.name}: every face deleted, so the object went "
                     "with them.")
    ctx.selection.set_subobjects([])
    ctx.echo("Deleted the held Sub-D parts.")
    return True


def _on_edge(face, key) -> bool:
    n = len(face)
    return any(tuple(sorted((face[i], face[(i + 1) % n]))) == key
               for i in range(n))


@command("offsetsubd", aliases=("thickensubd",), label="Offset Sub-D")
def cmd_offsetsubd(ctx):
    """Give a Sub-D a wall, its open edges joined round in a rim.

    Solid=No offsets the surface alone."""
    from ..core import subd_edit as se
    choices = {"Solid": ["Yes", "No"]}
    objs = yield SelectReq("Select Sub-Ds to offset", kinds=("subd",),
                           choices=choices)

    # dragged or typed inward from a point on the first one's surface
    first = objs[0].shape
    at = first.part_points(vertices=[0])[0]
    inward = -se.vertex_normals(first)[0]
    at_t = tuple(float(c) for c in at)
    in_t = tuple(float(c) for c in inward)

    def _distance(p):
        return float(np.dot(np.subtract(p, at), inward))

    def _preview(p):
        d = _distance(p)
        if len(objs) != 1 or abs(d) < 1e-12:
            return None
        return se.offset(first, d, solid=ctx.opt("Solid", "Yes") == "Yes")

    p = yield PointReq("Wall thickness (click, or type a number; negative "
                       "goes out)", choices=choices, axis_lock=(at_t, in_t),
                       number_from=(at_t, in_t), rubber_from=at_t,
                       preview_fn=_preview)
    d = _distance(p)
    if abs(d) < 1e-12:
        ctx.echo("Zero distance: nothing offset.")
        return
    solid = ctx.opt("Solid", "Yes") == "Yes"
    for o in objs:
        out = se.offset(o.shape, d, solid=solid)
        if solid:
            ctx.scene.replace_shape(o.id, out)
        else:
            ctx.scene.add_from(out, o)
    ctx.echo(f"Offset {len(objs)} Sub-D(s).")


@command("bevel", label="Bevel Sub-D edges")
def cmd_bevel(ctx):
    """Bevel held Sub-D edges into strips, so the surface turns tighter.

    Any number of edges may meet at a vertex; the width is how far in from
    each edge the strip's sides run on its faces."""
    from ..core import subd_edit as se
    held = _need(ctx, _held_subd(ctx), ("edge",), "edges to bevel")
    if not held:
        return
    oid0, parts0 = next(iter(held.items()))
    first = ctx.scene.get(oid0).shape
    a, b = first.edge_keys()[parts0["edge"][0]]
    # dragged in from the edge's middle, square to it along a face
    mid = (first.vertices[a] + first.vertices[b]) / 2
    along = first.vertices[b] - first.vertices[a]
    inward = None
    for f in first.faces():
        if a in f and b in f:
            inward = np.asarray(first.vertices[list(f)]).mean(axis=0) - mid
            break
    if inward is None:
        inward = np.asarray(ctx.cplane.normal, float)
    inward = inward - np.dot(inward, along) / np.dot(along, along) * along
    inward = inward / np.linalg.norm(inward)
    mid_t = tuple(float(c) for c in mid)
    in_t = tuple(float(c) for c in inward)

    def _width(p):
        return abs(float(np.dot(np.subtract(p, mid), inward)))

    def _cut(shape, parts, w):
        return se.bevel_edges(shape, parts["edge"], w)

    def _preview(p):
        w = _width(p)
        if w < 1e-12 or len(held) != 1:
            return None
        try:
            return _cut(first, parts0, w)
        except ValueError:
            return None

    p = yield PointReq("Bevel width (click, or type a number)",
                       axis_lock=(mid_t, in_t), number_from=(mid_t, in_t),
                       rubber_from=mid_t, preview_fn=_preview)
    w = _width(p)
    if w < 1e-12:
        ctx.echo("Zero width: nothing bevelled.")
        return
    n = _each(ctx, held, lambda s, parts: _cut(s, parts, w))
    ctx.echo(f"Bevelled edges on {n} Sub-D(s).")


@command("tonurbs", aliases=("subdtonurbs",), label="To NURBS")
def cmd_tonurbs(ctx):
    """Turn Sub-Ds into NURBS, a solid when the Sub-D is closed.

    B-spline faces sewn together, exact where the cage is regular."""
    from ..core import subd_nurbs as sn
    choices = {"DeleteInput": ["Yes", "No"]}
    objs = yield SelectReq("Select Sub-Ds to turn into NURBS",
                           kinds=("subd",), choices=choices)
    keep = ctx.opt("DeleteInput", "Yes") == "No"
    made = []
    for o in objs:
        try:
            brep, dev = sn.to_brep(o.shape)
        except g.GeometryError as exc:
            ctx.echo(f"{o.name}: {exc}")
            continue
        if keep:
            made.append(ctx.scene.add_from(brep, o))
        else:
            made.append(ctx.scene.replace_shape(o.id, brep))
        lo, hi = o.shape.bbox()
        size = float(np.linalg.norm(np.subtract(hi, lo))) or 1.0
        new = made[-1]
        ctx.echo(f"{o.name}: {len(g.faces_of(brep))} NURBS faces, a "
                 f"{new.kind}, within {ctx.scene.format_length(dev)} of the "
                 f"Sub-D ({dev / size:.2%} of its size).")
    ctx.select_result(made)


@command("multipipe", label="Sub-D pipe")
def cmd_multipipe(ctx):
    """Wrap curves in smooth Sub-D tubes, joined where the curves meet.

    Curves meeting end to end make one tube, and where three or more meet
    the tubes are joined at the node: a fork's tines, a frame, a handle.
    Sides sets how many faces round each tube has; Caps=No leaves free
    ends open."""
    choices = {"Sides": ["4", "6", "8", "3"], "Caps": ["Yes", "No"]}
    objs = yield SelectReq("Select curves to pipe", kinds=("curve",),
                           choices=choices)

    def _tubes(r, notes=None):
        return sb.pipe_network([o.shape for o in objs], r,
                               int(ctx.opt("Sides", "4")),
                               caps=ctx.opt("Caps", "Yes") == "Yes",
                               notes=notes)

    # the radius dragged out from where the first curve starts, as a
    # sphere's is from its centre
    start = g.curve_endpoints(objs[0].shape)[0]

    def _preview(p):
        r = math.dist(start, p)
        if r <= 1e-9:
            return None
        try:
            made = _tubes(r)
        except (g.GeometryError, ValueError):
            return None
        return made[0] if len(made) == 1 else None

    rp = yield from pick_radius(ctx, start, tuple(ctx.cplane.xdir), _preview,
                                radius_prompt="Pipe radius (click, or type "
                                              "a number)",
                                diameter_prompt="Pipe diameter (click, or "
                                                "type a number)",
                                choices=choices)
    r = math.dist(start, rp)
    if r <= 1e-9:
        ctx.echo("Zero radius: no pipe made.")
        return
    notes: list = []
    try:
        tubes = _tubes(r, notes)
    except (g.GeometryError, ValueError) as exc:
        ctx.echo(str(exc))
        return
    layer = objs[0].layer_id
    made = [ctx.scene.add(shape, layer_id=layer) for shape in tubes]
    ctx.select_result(made)
    ctx.echo(f"Piped {len(objs)} curve(s) into {len(made)} Sub-D(s).")
    for note in notes:
        ctx.echo(note)
