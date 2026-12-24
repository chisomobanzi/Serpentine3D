"""What the capsule shows, worked out without a widget in sight.

The capsule is one floating control over the active pane. Holding nothing it
offers things to make; holding something, the commands that can take it;
while a command runs, that command's question. This module decides which,
and in what order, so the widget only has to draw it and the decisions can
be tested on a bare scene.

The order of commands for a kind is fixed. A button that moved because a
second curve was picked would have to be looked for again every time, which
is the habit the capsule exists to build. A command that wants more than is
held (Loft with one curve) still runs and asks for the rest, as typing it
would, so nothing here is greyed out for a count.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..commands.base import (FileReq, IntReq, NumberReq, PointReq,
                             SelectReq, TextEditorReq, TextReq,
                             offered_number)


@dataclass(frozen=True)
class Verb:
    """A command the capsule can offer: what it runs, what it is called,
    what it takes (None: anything) and the family it is listed under.

    A verb with `children` is a fold, Boolean say: no command of its own,
    a short list under one button."""
    command: str
    label: str
    takes: frozenset | None = None
    family: str = ""
    children: tuple = ()


@dataclass(frozen=True)
class Held:
    """What the selection holds, as the capsule names it.

    `kind` is one object kind (curve, solid, ...), a sub-object kind (edge,
    face, cv), "mixed" for whole objects of more than one kind, "parts" for
    sub-objects of more than one kind, or "nothing".
    """
    kind: str
    count: int
    kinds: frozenset = frozenset()

    @property
    def label(self) -> str:
        if self.kind == "nothing":
            return ""
        one, many = _NAMES.get(self.kind, (self.kind, self.kind + "s"))
        return f"{self.count} {one if self.count == 1 else many}"


@dataclass(frozen=True)
class RunView:
    """A running command's question, laid out for the capsule.

    `field` says whether typing answers it ("point", "number", "text") or
    not (""); `placeholder` is what Enter takes when nothing is typed.
    `accept` names what Enter would do with nothing typed ("Done", "OK"),
    or is empty where Enter has nothing to give. `remembered` says the
    placeholder is the answer you gave last time, not the command's own.
    """
    title: str
    prompt: str
    field: str = ""
    placeholder: str = ""
    options: tuple = ()
    answers: tuple = ()
    default_answer: str | None = None
    accept: str = ""
    picked: int = 0
    remembered: bool = False
    detail: str = ""


_NAMES = {
    "curve": ("curve", "curves"), "surface": ("surface", "surfaces"),
    "solid": ("solid", "solids"), "mesh": ("mesh", "meshes"),
    "point": ("point", "points"),
    "pointcloud": ("point cloud", "point clouds"),
    "compound": ("compound", "compounds"),
    "picture": ("picture", "pictures"), "hatch": ("hatch", "hatches"),
    "edge": ("edge", "edges"), "face": ("face", "faces"),
    "cv": ("control point", "control points"),
    "subd": ("Sub-D", "Sub-Ds"),
    "subdface": ("Sub-D face", "Sub-D faces"),
    "subdedge": ("Sub-D edge", "Sub-D edges"),
    "subdvertex": ("Sub-D vertex", "Sub-D vertices"),
    "mixed": ("object", "objects"), "parts": ("part", "parts"),
}

CURVE = frozenset({"curve"})
SURFACE = frozenset({"surface"})
SOLID = frozenset({"solid"})
BREP = frozenset({"surface", "solid"})
SUBD = frozenset({"subd"})
ANY = None

# Families, in the order the ⋯ list shows them.
FROM_CURVES = "Surfaces from curves"
CURVES = "Curves"
SOLIDS = "Surfaces and solids"
TRANSFORM = "Transform"
DEFORM = "Deform"
ORGANISE = "Organise"
ANALYSE = "Analyse"
SUBDS = "Sub-D"
FAMILIES = (FROM_CURVES, CURVES, SOLIDS, SUBDS, TRANSFORM, DEFORM,
            ORGANISE, ANALYSE)


def _v(command, label, takes, family):
    return Verb(command, label, takes, family)


_VERBS = (
    _v("extrude", "Extrude", CURVE, FROM_CURVES),
    _v("loft", "Loft", CURVE, FROM_CURVES),
    _v("sweep1", "Sweep 1 rail", CURVE, FROM_CURVES),
    _v("sweep2", "Sweep 2 rails", CURVE, FROM_CURVES),
    _v("revolve", "Revolve", CURVE, FROM_CURVES),
    _v("planarsrf", "Planar surface", CURVE, FROM_CURVES),
    _v("edgesrf", "Edge surface", CURVE, FROM_CURVES),
    _v("patch", "Patch", CURVE, FROM_CURVES),
    _v("pipe", "Pipe", CURVE, FROM_CURVES),

    _v("offset", "Offset", CURVE, CURVES),
    _v("join", "Join", frozenset({"curve", "surface", "subd"}), CURVES),
    _v("tweencurves", "Tween", CURVE, CURVES),
    _v("blendcrv", "Blend", CURVE, CURVES),
    _v("rebuild", "Rebuild", CURVE, CURVES),
    _v("divide", "Divide", CURVE, CURVES),
    _v("extend", "Extend", CURVE, CURVES),
    _v("closecrv", "Close", CURVE, CURVES),
    _v("smooth", "Smooth", CURVE, CURVES),
    _v("filletcorners", "Fillet corners", CURVE, CURVES),
    _v("chamfercorners", "Chamfer corners", CURVE, CURVES),
    _v("curveboolean", "Curve boolean", CURVE, CURVES),
    _v("project", "Project", CURVE, CURVES),
    _v("matchcrv", "Match", CURVE, CURVES),
    _v("insertknot", "Insert knot", CURVE, CURVES),

    _v("offsetsrf", "Offset surface", BREP, SOLIDS),
    _v("cap", "Cap", BREP, SOLIDS),
    _v("filletedge", "Fillet edges", BREP, SOLIDS),
    _v("chamferedge", "Chamfer edges", BREP, SOLIDS),
    _v("shell", "Shell", SOLID, SOLIDS),
    _v("section", "Section", BREP, SOLIDS),
    _v("contour", "Contour", BREP, SOLIDS),
    _v("intersect", "Intersect", BREP, SOLIDS),
    _v("unrollsrf", "Unroll", BREP, SOLIDS),
    _v("dupborder", "Border curves", BREP, SOLIDS),
    _v("extractisocurve", "Isocurve", SURFACE, SOLIDS),
    _v("extendsrf", "Extend surface", SURFACE, SOLIDS),
    _v("blendsrf", "Blend surface", SURFACE, SOLIDS),
    _v("untrim", "Untrim", SURFACE, SOLIDS),
    _v("mergeallcoplanarfaces", "Merge coplanar faces", BREP, SOLIDS),
    _v("breptomesh", "To mesh", BREP, SOLIDS),
    _v("meshtobrep", "To B-rep", frozenset({"mesh"}), SOLIDS),
    _v("tosubd", "To Sub-D", frozenset({"mesh", "solid", "surface"}),
       SOLIDS),
    _v("multipipe", "Sub-D pipe", CURVE, FROM_CURVES),
    _v("tonurbs", "To NURBS", SUBD, SUBDS),
    _v("subddisplaytoggle", "Smooth / box", SUBD, SUBDS),
    _v("reflect", "Reflect", SUBD, SUBDS),
    _v("offsetsubd", "Offset", SUBD, SUBDS),
    _v("subdivide", "Subdivide", SUBD, SUBDS),
    _v("removecrease", "Remove creases", SUBD, SUBDS),
    _v("fill", "Fill holes", SUBD, SUBDS),
    _v("split", "Split", frozenset({"curve", "surface", "solid",
                                    "picture", "hatch"}), SOLIDS),
    _v("trim", "Trim", ANY, SOLIDS),
    _v("explode", "Explode", ANY, SOLIDS),
    _v("flip", "Flip", frozenset({"curve", "surface", "solid"}), SOLIDS),
    _v("dir", "Direction", frozenset({"curve", "surface", "solid"}),
       SOLIDS),
    _v("pointson", "Control points", frozenset({"curve", "surface"}),
       SOLIDS),

    _v("mirror", "Mirror", ANY, TRANSFORM),
    _v("array", "Array", ANY, TRANSFORM),
    _v("arraypolar", "Polar array", ANY, TRANSFORM),
    _v("arraypath", "Array along curve", ANY, TRANSFORM),
    _v("copy", "Copy", ANY, TRANSFORM),
    _v("move", "Move", ANY, TRANSFORM),
    _v("rotate", "Rotate", ANY, TRANSFORM),
    _v("scale", "Scale", ANY, TRANSFORM),
    _v("scale1d", "Scale 1D", ANY, TRANSFORM),
    _v("scale2d", "Scale 2D", ANY, TRANSFORM),
    _v("rotate3d", "Rotate 3D", ANY, TRANSFORM),
    _v("orient", "Orient", ANY, TRANSFORM),
    _v("align", "Align", ANY, TRANSFORM),
    _v("distribute", "Distribute", ANY, TRANSFORM),

    _v("twist", "Twist", ANY, DEFORM),
    _v("taper", "Taper", ANY, DEFORM),
    _v("bend", "Bend", ANY, DEFORM),
    _v("flow", "Flow along curve", ANY, DEFORM),

    _v("group", "Group", ANY, ORGANISE),
    _v("ungroup", "Ungroup", ANY, ORGANISE),
    _v("block", "Make block", ANY, ORGANISE),
    _v("hide", "Hide", ANY, ORGANISE),
    _v("lock", "Lock", ANY, ORGANISE),
    _v("isolate", "Isolate", ANY, ORGANISE),
    _v("changelayer", "Change layer", ANY, ORGANISE),
    _v("copytolayer", "Copy to layer", ANY, ORGANISE),
    _v("matchprops", "Match properties", ANY, ORGANISE),
    _v("setusertext", "User text", ANY, ORGANISE),
    _v("boundingbox", "Bounding box", ANY, ORGANISE),
    _v("make2d", "Make 2D", ANY, ORGANISE),

    _v("zoomselected", "Zoom to", ANY, ANALYSE),
    _v("what", "Details", ANY, ANALYSE),
    _v("length", "Length", CURVE, ANALYSE),
    _v("curvature", "Curvature", CURVE, ANALYSE),
    _v("area", "Area", BREP | SUBD, ANALYSE),
    _v("volume", "Volume", SOLID | SUBD, ANALYSE),
    _v("printcheck", "Print check",
       frozenset({"surface", "solid", "mesh", "subd"}), ANALYSE),
)
_BY_COMMAND = {v.command: v for v in _VERBS}

BOOLEAN = Verb("", "Boolean", BREP, SOLIDS, children=(
    _v("booleanunion", "Union", BREP, SOLIDS),
    _v("booleandifference", "Difference", BREP, SOLIDS),
    _v("booleanintersection", "Intersection", BREP, SOLIDS),
    _v("booleansplit", "Split", SOLID, SOLIDS),
))

# What a held edge, face or control point can take. These read the picked
# parts themselves, which the object table above cannot say.
_PART_VERBS = {
    "edge": (_v("filletedge", "Fillet edges", None, SOLIDS),
             _v("chamferedge", "Chamfer edges", None, SOLIDS),
             _v("dupedge", "Duplicate edges", None, SOLIDS)),
    "face": (_v("pushpull", "Push/pull", None, SOLIDS),
             _v("shell", "Shell", None, SOLIDS),
             _v("extractsrf", "Extract", None, SOLIDS),
             _v("dupfaceborder", "Border curves", None, SOLIDS)),
    "cv": (_v("removecontrolpoint", "Remove points", None, CURVES),
           _v("pointsoff", "Points off", None, CURVES)),
    # a Sub-D's parts take the Sub-D tools, not the B-rep ones
    "subdface": (_v("extrudesubd", "Extrude", None, SUBDS),
                 _v("inset", "Inset", None, SUBDS),
                 _v("bridge", "Bridge", None, SUBDS),
                 _v("mergefaces", "Merge", None, SUBDS),
                 _v("crease", "Crease", None, SUBDS)),
    "subdedge": (_v("insertedge", "Insert edge", None, SUBDS),
                 _v("bevel", "Bevel", None, SUBDS),
                 _v("crease", "Crease", None, SUBDS),
                 _v("removecrease", "Uncrease", None, SUBDS),
                 _v("dissolve", "Dissolve", None, SUBDS),
                 _v("fill", "Fill", None, SUBDS)),
    "subdvertex": (_v("crease", "Corner", None, SUBDS),
                   _v("removecrease", "Uncrease", None, SUBDS)),
}


def _row(*commands):
    return tuple(BOOLEAN if c == "boolean" else _BY_COMMAND[c]
                 for c in commands)


# The row each kind shows, in the order it always shows it. Move, Rotate
# and Scale are on the gumball, so the room goes on what only that kind can
# take; everything else that takes it is under ⋯.
_ROWS = {
    "curve": _row("extrude", "loft", "sweep1", "revolve", "offset", "join"),
    "surface": _row("offsetsrf", "join", "split", "cap", "filletedge",
                    "section"),
    "solid": _row("filletedge", "chamferedge", "shell", "boolean",
                  "section"),
    "mesh": _row("meshtobrep", "tosubd", "mirror", "array", "group",
                 "hide"),
    "subd": _row("subddisplaytoggle", "reflect", "offsetsubd", "tonurbs",
                 "mirror", "group"),
}
_GENERAL_ROW = _row("mirror", "array", "group", "hide", "lock")


def _m(command, label, family):
    return Verb(command, label, None, family)


MAKE_CURVES = "Curves"
MAKE_SOLIDS = "Solids"
MAKE_NOTES = "Annotation"
MAKE_SUBD = "Sub-D"

_MAKERS = (
    _m("line", "Line", MAKE_CURVES),
    _m("polyline", "Polyline", MAKE_CURVES),
    _m("curve", "Curve", MAKE_CURVES),
    _m("interpcrv", "Curve through points", MAKE_CURVES),
    _m("circle", "Circle", MAKE_CURVES),
    _m("arc", "Arc", MAKE_CURVES),
    _m("ellipse", "Ellipse", MAKE_CURVES),
    _m("rectangle", "Rectangle", MAKE_CURVES),
    _m("polygon", "Polygon", MAKE_CURVES),
    _m("helix", "Helix", MAKE_CURVES),
    _m("point", "Point", MAKE_CURVES),
    _m("box", "Box", MAKE_SOLIDS),
    _m("sphere", "Sphere", MAKE_SOLIDS),
    _m("cylinder", "Cylinder", MAKE_SOLIDS),
    _m("cone", "Cone", MAKE_SOLIDS),
    _m("torus", "Torus", MAKE_SOLIDS),
    _m("pyramid", "Pyramid", MAKE_SOLIDS),
    _m("subdbox", "Sub-D box", MAKE_SUBD),
    _m("subdsphere", "Sub-D sphere", MAKE_SUBD),
    _m("subdcylinder", "Sub-D cylinder", MAKE_SUBD),
    _m("subdcone", "Sub-D cone", MAKE_SUBD),
    _m("subdtorus", "Sub-D torus", MAKE_SUBD),
    _m("subdplane", "Sub-D plane", MAKE_SUBD),
    _m("text", "Text", MAKE_NOTES),
    _m("dim", "Dimension", MAKE_NOTES),
    _m("leader", "Leader", MAKE_NOTES),
    _m("dot", "Dot", MAKE_NOTES),
)
_MAKER_BY_COMMAND = {m.command: m for m in _MAKERS}

# Holding nothing: the makers people reach for, shown as icons, since a
# circle's shape is what it means. + lists the rest.
_IDLE_ROW = tuple(_MAKER_BY_COMMAND[c] for c in (
    "line", "polyline", "curve", "circle", "rectangle", "polygon",
    "box", "sphere", "cylinder"))


def all_verbs() -> list[Verb]:
    """Every command the capsule can offer for something held."""
    parts = [v for verbs in _PART_VERBS.values() for v in verbs]
    return list(_VERBS) + [BOOLEAN] + parts


def all_makers() -> list[Verb]:
    return list(_MAKERS)


def held_from(selection) -> Held:
    """Name what `selection` holds. Picked edges, faces or control points
    are what is held even though their objects are too: they are the more
    particular answer, and the one the commands read first."""
    parts = list(getattr(selection, "subobjects", ()) or ())
    if parts:
        scene = getattr(selection, "scene", None)

        def kind_of(oid, kind):
            # a Sub-D's face is not a B-rep's: it takes other tools
            obj = scene.get(oid) if scene is not None else None
            if obj is not None and obj.kind == "subd":
                return "subd" + ("vertex" if kind == "cv" else kind)
            return kind
        kinds = frozenset(kind_of(o, kind) for o, kind, _i in parts)
        kind = next(iter(kinds)) if len(kinds) == 1 else "parts"
        return Held(kind, len(parts), kinds)
    objs = selection.objects()
    if not objs:
        return Held("nothing", 0)
    kinds = frozenset(o.kind for o in objs)
    kind = next(iter(kinds)) if len(kinds) == 1 else "mixed"
    return Held(kind, len(objs), kinds)


def _takes(verb: Verb, kinds: frozenset) -> bool:
    return verb.takes is None or kinds <= verb.takes


def verbs_for(held: Held) -> list[Verb]:
    """The row the capsule shows for `held`, in its fixed order."""
    if held.kind == "nothing":
        return list(_IDLE_ROW)
    if held.kind in _PART_VERBS:
        return list(_PART_VERBS[held.kind])
    if held.kind == "parts":
        return []
    row = _ROWS.get(held.kind, _GENERAL_ROW)
    return [v for v in row if _takes(v, held.kinds)]


def more_for(held: Held) -> list[tuple[str, list[Verb]]]:
    """What ⋯ lists: everything else that can take `held`, by family,
    families in a fixed order and empty ones left out. Holding nothing,
    every maker by family."""
    if held.kind == "nothing":
        families = (MAKE_CURVES, MAKE_SOLIDS, MAKE_SUBD, MAKE_NOTES)
        return [(f, [m for m in _MAKERS if m.family == f])
                for f in families]
    if held.kind in _PART_VERBS or held.kind == "parts":
        return []
    shown = set()
    for verb in verbs_for(held):
        shown.update(c.command for c in (verb.children or (verb,)))
    flat = []
    for verb in _VERBS + (BOOLEAN,):
        if _takes(verb, held.kinds):
            flat.extend(verb.children or (verb,))
    groups = []
    for family in FAMILIES:
        verbs = [v for v in flat
                 if v.family == family and v.command not in shown]
        if verbs:
            groups.append((family, verbs))
    return groups


def label_for(command: str, fallback: str) -> str:
    """The capsule's name for `command`, or `fallback` (the registry's)."""
    for verb in all_verbs() + all_makers():
        for one in (verb.children or (verb,)):
            if one.command == command:
                return one.label
    return fallback


def _shown(value) -> str:
    """A default as it would be typed: 360 rather than 360.0."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return f"{round(float(value), 4):g}"
    if isinstance(value, (tuple, list)):
        return ",".join(_shown(c) for c in value)
    return str(value)


def answered_elsewhere(processor) -> bool:
    """Whether the running command's question has a window of its own (a
    path its file chooser, typography the text editor), so a minimised
    capsule has nothing to open for."""
    return isinstance(processor.request, (FileReq, TextEditorReq))


def running_from(processor) -> RunView | None:
    """The running command's question for the capsule, or None when no
    command is running."""
    cd, req = processor.active, processor.request
    if cd is None or req is None:
        return None
    if isinstance(req, (FileReq, TextEditorReq)):
        field = ""                     # a dialog of its own answers these
    elif isinstance(req, PointReq):
        field = "point"
    elif isinstance(req, (NumberReq, IntReq)):
        field = "number"
    elif isinstance(req, TextReq):
        field = "text"
    else:
        field = ""
    default = getattr(req, "default", None)
    number = offered_number(req, processor.ctx)
    if number is not None:
        default = number                 # how far, not where that lands
    picked = processor.picked_count if isinstance(req, SelectReq) else 0
    if isinstance(req, SelectReq):
        accept = ("Done" if picked and picked >= req.min_count else "")
    elif isinstance(req, PointReq):
        accept = ("Done" if req.allow_empty
                  else "OK" if default is not None else "")
    elif field and default is not None:
        accept = "OK"
    else:
        accept = ""
    # "Fillet radius (start,end or u:r;u:r for variable)": the brackets
    # are help on typing, which the command line still shows in full. The
    # capsule keeps the question and puts the help in its tooltip.
    whole = " ".join(req.prompt.split()).rstrip(":")
    short = re.sub(r"\s*\([^()]*\)\s*$", "", whole) or whole
    return RunView(
        title=label_for(cd.name, cd.label),
        prompt=short,
        detail=whole if short != whole else "",
        field=field,
        placeholder=_shown(default) if field else "",
        options=tuple(tuple(o) for o in processor.option_chips()),
        answers=tuple(processor.keyword_chips()),
        default_answer=processor.keyword_default(),
        remembered=processor.recalled(),
        accept=accept,
        picked=picked)
