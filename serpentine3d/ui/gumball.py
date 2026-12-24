"""Gumball: on-object move/rotate/scale manipulator.

Handles (aligned to the construction plane, anchored at the selection
centre, constant screen size):
  - axis arrows        -> move along axis
  - plane pads         -> move in plane
  - circles            -> rotate about axis (Shift snaps to 15 degrees)
  - square knobs       -> scale along axis (Shift scales uniformly)

Precision: drag a handle for feel, or click it and type an exact value
(distance / angle / factor) then Enter — the value previews live while
you type. Grid snap rounds move drags to the grid step. Alt-drag any
move handle drags a copy. Escape cancels.
"""

from __future__ import annotations

import math

import numpy as np
from OpenGL import GL
from PySide6.QtCore import Qt

from ..core import geometry as g
from ..utils import math3d
from ..utils.math3d import ray_line_parameter, ray_plane_any

AXIS_COLORS = ((0.86, 0.33, 0.31), (0.42, 0.72, 0.35), (0.35, 0.55, 0.92))
HOVER_COLOR = (1.0, 0.85, 0.3)
PP_COLOR = (0.85, 0.71, 0.29)    # push/pull arrow on a face (brand gold)
FILLET_COLOR = (0.44, 0.74, 0.86)   # fillet radius handle on edges (teal)
PAD_ALPHA = 0.35
SIZE_PX = 78.0            # on-screen gumball radius
SHAFT0, SHAFT1 = 0.18, 1.0
CONE1 = 1.22


def _turned(p, anchor, axis, degrees):
    """`p` turned about the line through `anchor` along `axis`."""
    k = np.asarray(axis, float)
    k = k / (np.linalg.norm(k) or 1.0)
    v = np.asarray(p, float) - anchor
    a = math.radians(degrees)
    return (anchor + v * math.cos(a) + np.cross(k, v) * math.sin(a)
            + k * float(np.dot(k, v)) * (1.0 - math.cos(a)))


def _alt_held(modifiers) -> bool:
    """Alt state, robust to a Qt KeyboardModifiers flag or a plain int."""
    m = getattr(modifiers, "value", modifiers)          # Qt flag -> int
    return bool(int(m) & int(Qt.KeyboardModifier.AltModifier.value))


def _ctrl_held(modifiers) -> bool:
    """Ctrl state, read the same way, for the arrow that extrudes."""
    m = getattr(modifiers, "value", modifiers)          # Qt flag -> int
    return bool(int(m) & int(Qt.KeyboardModifier.ControlModifier.value))


# The filled box on the shaft grows the thing; scale is the hollow box on the
# far side of the pivot, on a dashed leader that mirrors the shaft. Each axis
# then reads as one handle with an end of its own either way, and two boxes
# that look different and sit at opposite ends are never mistaken for each
# other, so neither asks you to hold a key down while you drag.
# DASH0 and SCALE_POS are distances back along -axis: see _leader.
EXT_POS = 0.6
DASH0, SCALE_POS = 0.18, 1.66
ARC_R = 0.82
PAD0, PAD1 = 0.28, 0.5
TAG_AT = 1.42                # the alignment tag, up and right of the pivot
TAG_R = 0.07
ALIGNMENTS = ("object", "cplane", "world", "view")
TAG_COLOR = (0.62, 0.63, 0.68)

# handle ids: ("move",axis) ("pad",axis) ("rot",axis) ("scale",axis)
#             ("ext",axis) — the filled box, where there is something to grow
_ONE_DOF = ("move", "rot", "scale", "ext")   # take a single typed value


class Gumball:
    def __init__(self, viewport):
        self.vp = viewport
        self._enabled = True           # only when there is no config to ask
        self.hover = None
        self.drag = None          # dict with handle, originals, refs
        self._geom_cache = None
        self._sweep_key = None    # what _sweep_sources was last asked about
        self._sweep_cache: list = []
        self._sweep_axes: dict = {}
        self._memo: dict = {}          # sub-object targets, per scene state
        self._align = None             # only when there is no config to ask
        self._menu = None              # the alignment menu while it is open

    # ------------------------------------------------------------ settings

    def _config(self):
        """The settings every pane shares, or None (a bare test viewport)."""
        cfg = self.vp.config
        return cfg if cfg is not None and hasattr(cfg, "set") else None

    def _settings(self, **change) -> dict:
        """The gumball's settings as the one entry they are saved as, with
        `change` applied.

        The on/off switch used to be saved as the whole entry, a bare true
        or false, which left nowhere to keep an alignment beside it: turning
        the gumball off and on again forgot the alignment, and choosing one
        after that raised. A bare switch read here becomes the entry's
        "enabled" and keeps its value.
        """
        entry = self._config().get("gumball", default=None)
        out = (dict(entry) if isinstance(entry, dict)
               else {"enabled": True if entry is None else bool(entry)})
        out.update(change)
        return out

    def _repaint_panes(self):
        """Every pane draws the gumball the settings describe."""
        panes = getattr(getattr(self.vp, "window", lambda: None)(),
                        "all_viewports", None)
        for pane in (panes() if panes else [self.vp]):
            if hasattr(pane, "update"):
                pane.update()

    @property
    def enabled(self) -> bool:
        """Whether the gumball shows on what is picked. Read from the
        settings each time, as the alignment is, so the panes cannot
        disagree about it."""
        cfg = self._config()
        if cfg is None:
            return self._enabled
        entry = cfg.get("gumball", default=True)
        if isinstance(entry, dict):
            return bool(entry.get("enabled", True))
        return bool(entry)

    @enabled.setter
    def enabled(self, value):
        self.set_enabled(value)

    def set_enabled(self, value: bool):
        self._enabled = bool(value)
        cfg = self._config()
        if cfg is not None:
            cfg.set("gumball", self._settings(enabled=self._enabled))
        self._repaint_panes()

    # ------------------------------------------------------------ alignment

    @property
    def align(self) -> str:
        """Which axes the handles follow, as Rhino's GumballAlignment names
        them: "object" (the object's own frame, see `_object_axes`; a held
        face or edge's own frame), "cplane", "world" or "view"."""
        cfg = self._config()
        value = (cfg.get("gumball", "align", default="object")
                 if cfg is not None else self._align)
        return value if value in ALIGNMENTS else "object"

    def set_align(self, value: str):
        if value not in ALIGNMENTS:
            raise ValueError(f"align must be one of {ALIGNMENTS}")
        cfg = self._config()
        if cfg is not None:
            cfg.set("gumball", self._settings(align=value))
        self._align = value
        self._memo.clear()
        self._repaint_panes()

    def menu_rows(self) -> list:
        """(label, value, on, offered) for the alignment menu."""
        current = self.align
        return [("Align to object", "object", current == "object", True),
                ("Align to CPlane", "cplane", current == "cplane", True),
                ("Align to world", "world", current == "world", True),
                ("Align to view", "view", current == "view", True)]

    def tag_position(self):
        """Where the alignment tag sits: up and right of the pivot on the
        glass, clear of the rings and most arrows, at the end of a short
        leader."""
        state = self._draw_anchor()
        if state is None:
            return None
        anchor = np.asarray(state[0], float)
        s = self._size_world(anchor)
        right, up = self.vp._eye().right_up()
        d = right * 0.72 + up * 0.72
        return anchor + d * TAG_AT * s

    def open_menu(self, px, py):
        """Offer every alignment at the cursor, with the current one checked."""
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QAction, QActionGroup
        from PySide6.QtWidgets import QMenu
        vp = self.vp
        if not hasattr(vp, "mapToGlobal"):
            return None
        from .object_chooser import ObjectChooser
        menu = QMenu(vp)
        menu.setStyleSheet(ObjectChooser.STYLE + """
            QMenu::item { padding: 5px 22px 5px 26px; color: #e8e8ea; }
            QMenu::item:selected { background: #4a3f28; color: #f0d9a8; }
            QMenu::item:disabled { color: #6b6c72; }
            QMenu::indicator { width: 12px; height: 12px; left: 8px; }
        """)
        group = QActionGroup(menu)
        group.setExclusive(True)
        for label, value, on, offered in self.menu_rows():
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(on)
            act.setEnabled(offered)
            act.setData(value)
            group.addAction(act)
            menu.addAction(act)
        menu.triggered.connect(lambda a: self.set_align(a.data()))
        menu.aboutToHide.connect(lambda: setattr(self, "_menu", None))
        self._menu = menu
        menu.popup(vp.mapToGlobal(QPoint(int(px), int(py))))
        return menu

    def _foreign_axes(self):
        """The world, CPlane or view axes when asked for, else None."""
        if self.align == "world":
            return (np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]),
                    np.array([0.0, 0.0, 1.0]))
        if self.align == "cplane":
            cp = self._plane()
            return (np.asarray(cp.xdir, float), np.asarray(cp.ydir, float),
                    np.asarray(cp.normal, float))
        if self.align == "view":
            right, up = self.vp._eye().right_up()
            return right, up, np.cross(right, up)
        return None

    def _object_frame(self, shape):
        """An object's geometric frame, without any CPlane-dependent axes."""
        from ..core import occ
        from ..core.hatch import HatchShape
        from ..core.picture import PictureShape
        from ..core.text_object import TextShape

        if isinstance(shape, TextShape):
            frame = shape.frame
            x, y = frame[:3, 0], frame[:3, 1]
            return "axes", (x / np.linalg.norm(x), y / np.linalg.norm(y),
                            np.asarray(shape.plane_normal, float))
        if isinstance(shape, HatchShape):
            return "axes", tuple(shape.frame[:3, i] for i in range(3))
        from ..core.dimension import DimensionShape
        if isinstance(shape, DimensionShape):
            return "axes", shape.frame()[1:]
        if isinstance(shape, PictureShape):
            x = np.asarray(shape.plane["u"], float)
            z = np.cross(x, np.asarray(shape.plane["v"], float))
            if np.linalg.norm(x) < 1e-12 or np.linalg.norm(z) < 1e-12:
                return None
            x, z = x / np.linalg.norm(x), z / np.linalg.norm(z)
            return "axes", (x, np.cross(z, x), z)
        if not isinstance(shape, occ.TopoDS_Shape):
            return None
        kind = shape.ShapeType()
        if kind in (occ.FACE, occ.SHELL):
            faces = g.faces_of(shape)
            if len(faces) == 1:
                try:
                    return "face", np.asarray(g.face_normal(faces[0]), float)
                except g.GeometryError:      # a free-form surface has no frame
                    pass
            return None
        if kind not in (occ.EDGE, occ.WIRE):
            return None
        curves = [occ.edge_adaptor(edge) for edge in g.edges_of(shape)]
        if not curves:
            return None
        if all(curve.GetType() == occ.GeomAbs_CurveType.GeomAbs_Line
               for curve in curves):
            line = curves[0].Line()
            x = np.asarray(g.pnt_tuple(line.Direction()), float)
            origin = np.asarray(g.pnt_tuple(line.Location()), float)
            # A collinear wire is also reported planar, but that arbitrary
            # plane cannot tell us which way its gumball ought to point.
            points = [np.asarray(g.pnt_tuple(curve.Value(t)), float)
                      for curve in curves
                      for t in (curve.FirstParameter(), curve.LastParameter())]
            if all(np.linalg.norm(np.cross(p - origin, x)) < 1e-6
                   for p in points):
                return "line", x
        surface = occ.BRepLib_FindSurface(shape, -1.0, True, False)
        if surface.Found():
            normal = surface.Surface().Pln().Axis().Direction()
            return "curve", np.asarray(g.pnt_tuple(normal), float)
        return None

    def _object_axes(self, obj, cp):
        """One whole object's axes, combined with the live CPlane."""
        frame = self._remembered(("frame", obj.id),
                                lambda: self._object_frame(obj.shape))
        if frame is None:
            return None
        kind, basis = frame
        if kind == "axes":
            return basis
        if kind == "line":
            x = basis
            z = np.asarray(cp.normal, float) - np.dot(cp.normal, x) * x
            if np.linalg.norm(z) < 1e-6:
                z = np.asarray(cp.ydir, float) - np.dot(cp.ydir, x) * x
            z /= np.linalg.norm(z)
        else:
            z = basis
            if kind == "curve" and np.dot(z, cp.normal) < 0:
                z = -z
            for want in (cp.xdir, cp.ydir, (1, 0, 0)):
                x = np.asarray(want, float) - np.dot(want, z) * z
                if np.linalg.norm(x) > 1e-6:
                    break
            x /= np.linalg.norm(x)
        return x, np.cross(z, x), z

    # ----------------------------------------------------------- state

    def active(self) -> bool:
        vp = self.vp
        # A sheet on its own has nothing for a gumball to hold — paper geometry
        # is dragged by its own ink — but inside a detail what is picked is a
        # model object, so it gets the handles the model window gives it.
        on_model = vp.space == "model" or vp._detail_eye() is not None
        if not (self.enabled and on_model and not vp.point_mode):
            return False
        if self.drag is not None:            # a drag stays live to its end
            return True
        return (bool(vp.selection.ids)
                or self._subd_target() is not None
                or self._cv_target() is not None
                or self._pushpull_target() is not None
                or self._multiface_target() is not None
                or self._parts_target() is not None
                or self._segment_target() is not None
                or self._fillet_target() is not None)

    def _subd_target(self):
        """({obj_id: [cage vertex]}, anchor, axes or None) when everything
        held is a part of a Sub-D: its faces, edges or vertices, or the
        cage points shown by PointsOn. The axes are a lone face's own."""
        subs = getattr(self.vp.selection, "subobjects", None)
        if not subs:
            return None
        return self._remembered(("subd", tuple(subs)), self._subd_target_of)

    def _subd_target_of(self):
        parts: dict = {}
        for oid, kind, idx in self.vp.selection.subobjects:
            obj = self.vp.scene.get(oid)
            if obj is None or obj.kind != "subd":
                return None
            if kind not in ("face", "edge", "vertex", "cv"):
                return None
            kind = "vertex" if kind == "cv" else kind
            parts.setdefault(oid, {}).setdefault(kind, []).append(int(idx))
        if not parts:
            return None
        held, at = {}, []
        for oid, got in parts.items():
            shape = self.vp.scene.get(oid).shape
            verts = shape.part_vertices(got.get("face", ()),
                                        got.get("edge", ()),
                                        got.get("vertex", ()))
            if len(verts):
                held[oid] = verts.tolist()
                at.append(shape.part_points(got.get("face", ()),
                                            got.get("edge", ()),
                                            got.get("vertex", ())))
        if not held:
            return None
        axes = None
        only = list(parts.values())
        if len(parts) == 1 and list(only[0]) == ["face"] \
                and len(only[0]["face"]) == 1:
            oid = next(iter(parts))
            axes = self.vp.scene.get(oid).shape.face_axes(only[0]["face"][0])
        return held, np.concatenate(at).mean(axis=0), axes

    def _cv_target(self):
        """({obj_id: [index]}, mean position) for the held control points.

        Only points a pane is showing count. PointsOff leaves the selection
        as it found it, and a handle standing on a point nobody can see is
        not something anybody is still holding.
        """
        subs = getattr(self.vp.selection, "subobjects", None)
        if not subs:
            return None
        held: dict = {}
        at = []
        for oid, kind, idx in subs:
            if kind != "cv" or oid not in self.vp.cv_enabled:
                continue
            obj = self.vp.scene.get(oid)
            pts = None if obj is None else self.vp._cv_points(obj)
            if pts is None or not (0 <= idx < len(pts)):
                continue
            held.setdefault(oid, []).append(int(idx))
            at.append(np.asarray(pts[idx], float))
        if not at:
            return None
        return held, np.mean(at, axis=0)

    def _pushpull_target(self):
        """For a single selected planar face, return
        (obj_id, face_index, centroid, (t1, t2, normal)); else None.

        This is what turns the gumball into a face handle: an axis-aligned
        arrow that moves the face in/out and rebuilds the solid. A planar
        face pushes/pulls along its normal (geometry.push_pull); a curved
        face offsets along its outward direction (geometry.offset_face), so
        e.g. a cylinder's wall grows/shrinks its radius. Returns
        (oid, face_index, centroid, (t1, t2, axis), planar)."""
        subs = getattr(self.vp.selection, "subobjects", None)
        if not subs:
            return None
        faces = [(oid, idx) for (oid, kind, idx) in subs if kind == "face"]
        if len(faces) != 1 or self._parts_target() is not None:
            return None                      # one face, on its own
        return self._remembered(("face", faces[0]),
                                lambda: self._face_target(*faces[0]))

    def _remembered(self, key, compute):
        """`compute()` once per scene revision and held sub-objects, for
        targets paint, hover and hit-testing ask for several times a frame.
        Whole-object targets include their object id in `key`, because
        changing whole-object selection does not change either state value."""
        state = (getattr(self.vp.scene, "revision", 0),
                 tuple(getattr(self.vp.selection, "subobjects", ())))
        hit = self._memo.get(key)
        if hit is not None and hit[0] == state:
            return hit[1]
        value = compute()
        self._memo[key] = (state, value)
        return value

    def _face_target(self, oid, fidx):
        obj = self.vp.scene.get(oid)
        if obj is None:
            return None
        try:
            flist = g.faces_of(obj.shape)
            if not (0 <= fidx < len(flist)):
                return None
            face = flist[fidx]
            try:
                # Flat is where a face lies, not what it was made on: an
                # Edge Surface triangle in one plane is held as flat.
                face = g.as_plane(face)
                axis = np.asarray(g.face_normal(face), float)   # planar
                centroid = np.asarray(g.centroid(face), float)
                planar = True
            except g.GeometryError:          # curved -> offset along outward
                pt, nrm = g.face_point_normal(face)   # sampled on the surface
                centroid = np.asarray(pt, float)
                axis = np.asarray(nrm, float)
                planar = False
            along = g.face_long_direction(face) if planar else None
        except g.GeometryError:
            return None
        length = float(np.linalg.norm(axis))
        if length < 1e-9:
            return None
        axis = axis / length
        # The rings turn the face about t1 and t2, so those want to run
        # with the face's edges: a lid propped along its hinge, not about
        # some line the world axes happened to suggest.
        t1 = None
        if along is not None:
            t1 = np.asarray(along, float)
            t1 = t1 - axis * float(np.dot(t1, axis))
            if np.linalg.norm(t1) < 1e-6:
                t1 = None
        if t1 is None:
            ref = (np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9
                   else np.array([0.0, 1.0, 0.0]))
            t1 = np.cross(axis, ref)
        t1 = t1 / (np.linalg.norm(t1) or 1.0)
        t2 = np.cross(axis, t1)
        return oid, fidx, centroid, (t1, t2, axis), planar

    def _face_axis(self, face):
        """(centroid/sample-point, outward unit normal) for a face, planar
        or curved; None if it has no usable normal."""
        try:
            nrm = np.asarray(g.face_normal(face), float)     # planar
            c = np.asarray(g.centroid(face), float)
        except g.GeometryError:
            pt, nrm = g.face_point_normal(face)              # curved
            c, nrm = np.asarray(pt, float), np.asarray(nrm, float)
        length = float(np.linalg.norm(nrm))
        if length < 1e-9:
            return None
        return c, nrm / length

    def _multiface_target(self):
        """For 2+ selected faces on one solid, return
        (obj_id, [face_index...], anchor, (t1, t2, axis)); else None.

        All the faces offset by the same distance along their own normals
        (geometry.offset_faces) — inflate/deflate a shape, grow a slab from
        both sides, etc. The handle sits at the faces' mean point along the
        summed outward normal (first face's normal if they cancel)."""
        subs = getattr(self.vp.selection, "subobjects", None)
        if not subs:
            return None
        faces = [(oid, idx) for (oid, kind, idx) in subs if kind == "face"]
        if len(faces) < 2 or self._parts_target() is not None:
            return None                      # faces on their own
        oid = faces[0][0]
        idxs = [idx for (o, idx) in faces if o == oid]
        if len(idxs) < 2:                    # need 2+ on the same solid
            return None
        obj = self.vp.scene.get(oid)
        if obj is None:
            return None
        try:
            flist = g.faces_of(obj.shape)
            if any(not (0 <= i < len(flist)) for i in idxs):
                return None
            axes = [self._face_axis(flist[i]) for i in idxs]
        except g.GeometryError:
            return None
        if any(a is None for a in axes):
            return None
        pts = [c for c, _ in axes]
        normals = [n for _, n in axes]
        anchor = np.mean(pts, axis=0)
        axis = np.sum(normals, axis=0)
        if np.linalg.norm(axis) < 1e-6:      # opposing faces cancel
            axis = normals[0]
        axis = axis / (np.linalg.norm(axis) or 1.0)
        ref = (np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9
               else np.array([0.0, 1.0, 0.0]))
        t1 = np.cross(axis, ref)
        t1 = t1 / (np.linalg.norm(t1) or 1.0)
        t2 = np.cross(axis, t1)
        return oid, idxs, anchor, (t1, t2, axis)

    def _segment_target(self):
        """({obj_id: [edge_index...]}, anchor) when what is held is one or
        more segments of curves, else None.

        Rhino's sub-object gumball on a polycurve: Ctrl+Shift-click one side
        of a rectangle and drag it, and the sides it meets stretch after it.
        A held edge of a solid is a fillet handle instead, so this only
        answers when every held edge belongs to a curve, and a held control
        point still comes first.
        """
        subs = getattr(self.vp.selection, "subobjects", None)
        if not subs:
            return None
        return self._remembered(("segments", tuple(subs)),
                                self._segment_target_of)

    def _segment_target_of(self):
        subs = list(getattr(self.vp.selection, "subobjects", ()))
        held: dict = {}
        mids = []
        for oid, kind, idx in subs:
            if kind != "edge":
                return None
            obj = self.vp.scene.get(oid)
            if obj is None or obj.kind != "curve":
                return None
            try:
                elist = g.edges_of(obj.shape)
                if not (0 <= idx < len(elist)):
                    return None
                mids.append(np.asarray(g.centroid(elist[idx]), float))
            except g.GeometryError:
                return None
            held.setdefault(oid, []).append(int(idx))
        if not held:
            return None
        return held, np.mean(mids, axis=0)

    def _parts_target(self):
        """For faces and edges held together on one solid, return
        (obj_id, [face_index...], [edge_index...], anchor); else None.

        A Ctrl+Shift band round part of a solid holds its faces and edges
        together, which a click never did, and none of the other modes
        wanted the mix: one face pushes, several inflate, edges fillet.
        The mix gets a whole gumball whose arrows move the parts as one
        change (geometry.move_parts), so a band round a box's top and the
        edges round it drags the top up once."""
        subs = getattr(self.vp.selection, "subobjects", None)
        if not subs:
            return None
        return self._remembered(("parts", tuple(subs)), self._parts_target_of)

    def _parts_target_of(self):
        subs = list(getattr(self.vp.selection, "subobjects", ()))
        faces = [(oid, idx) for (oid, kind, idx) in subs if kind == "face"]
        edges = [(oid, idx) for (oid, kind, idx) in subs if kind == "edge"]
        if len(faces) < 2 or not edges:
            # one face keeps its own richer handle whatever edges ride
            # along; the mix this is for is what a band across a solid
            # holds, several faces and the edges between them
            return None
        if len({oid for oid, _, _ in subs}) != 1:
            return None                       # one solid at a time
        oid = faces[0][0]
        obj = self.vp.scene.get(oid)
        if obj is None or obj.kind != "solid":
            return None
        try:
            flist = g.faces_of(obj.shape)
            elist = g.edges_of(obj.shape)
            fidx = [i for _, i in faces if 0 <= i < len(flist)]
            eidx = [i for _, i in edges if 0 <= i < len(elist)]
            if not fidx or not eidx:
                return None
            at = [np.asarray(g.centroid(flist[i]), float) for i in fidx]
            at += [np.asarray(g.centroid(elist[i]), float) for i in eidx]
        except g.GeometryError:
            return None
        return oid, fidx, eidx, np.mean(at, axis=0)

    def _fillet_target(self):
        """For one or more selected edges on a single solid, return
        (obj_id, [edge_index...], anchor, (t1, t2, outward)); else None.

        Turns the gumball into an interactive fillet: a single outward
        handle at the edges' midpoint that sets the radius and rebuilds the
        solid live (via geometry.fillet_edges). Any number of edges fillet
        together at one radius."""
        subs = getattr(self.vp.selection, "subobjects", None)
        if not subs:
            return None
        return self._remembered(("fillet", tuple(subs)),
                                self._fillet_target_of)

    def _fillet_target_of(self):
        subs = list(getattr(self.vp.selection, "subobjects", ()))
        edges = [(oid, idx) for (oid, kind, idx) in subs if kind == "edge"]
        if not edges or self._segment_target() is not None:
            return None                       # a curve segment: whole gumball
        if self._parts_target() is not None:
            return None                       # edges with faces: moved, not filleted
        oid = edges[0][0]
        idxs = [idx for (o, idx) in edges if o == oid]   # one solid at a time
        obj = self.vp.scene.get(oid)
        if obj is None:
            return None
        try:
            elist = g.edges_of(obj.shape)
            if any(not (0 <= i < len(elist)) for i in idxs):
                return None
            mids = [np.asarray(g.centroid(elist[i]), float) for i in idxs]
            lo, hi = obj.bbox()
            solid_c = (np.asarray(lo, float) + np.asarray(hi, float)) / 2.0
        except g.GeometryError:
            return None
        anchor = np.mean(mids, axis=0)
        out = anchor - solid_c
        length = float(np.linalg.norm(out))
        out = out / length if length > 1e-9 else np.array([0.0, 0.0, 1.0])
        beside = self._edge_axes(oid, idxs)
        if beside is not None:
            # the arrows that move the edge run along the faces it sits
            # between, so t1 and t2 are those faces' normals
            return oid, idxs, anchor, (beside[0], beside[1], out)
        ref = (np.array([1.0, 0.0, 0.0]) if abs(out[0]) < 0.9
               else np.array([0.0, 1.0, 0.0]))
        t1 = np.cross(out, ref)
        t1 = t1 / (np.linalg.norm(t1) or 1.0)
        t2 = np.cross(out, t1)
        return oid, idxs, anchor, (t1, t2, out)

    def _edge_axes(self, oid, idxs):
        """The unit normals of the two planar faces a lone straight edge
        sits between, or None when the held edges are not that: several,
        curved, or beside a curved face. Those are what make an edge
        movable, and the directions the move arrows point."""
        if len(idxs) != 1:
            return None
        return self._remembered(("edge", oid, idxs[0]),
                                lambda: self._edge_axes_of(oid, idxs[0]))

    def _edge_axes_of(self, oid, eidx):
        obj = self.vp.scene.get(oid)
        if obj is None:
            return None
        try:
            elist = g.edges_of(obj.shape)
            if not (0 <= eidx < len(elist)):
                return None
            g.edge_line(elist[eidx])                # straight, or raises
            beside = g.edge_faces(obj.shape, eidx)
            if len(beside) != 2:
                return None
            flist = g.faces_of(obj.shape)
            axes = [np.asarray(g.face_normal(flist[i]), float)
                    for i in beside]
        except g.GeometryError:
            return None
        axes = [a / (np.linalg.norm(a) or 1.0) for a in axes]
        return axes[0], axes[1]

    def _edge_move_target(self):
        """(obj_id, edge_index) when the held edge can be moved; None."""
        if self.drag is not None:
            return self.drag.get("edge_move")
        ft = self._fillet_target()
        if ft is None or self._edge_axes(ft[0], ft[1]) is None:
            return None
        return ft[0], ft[1][0]

    def handles(self) -> set:
        """Every handle on offer right now, by id.

        A held flat face gets everything that can change the solid: the
        arrow along its normal moves it and the box on that arrow grows
        it; the arrows and pads in its plane slide it and the faces
        beside it lean to keep hold of its edges; the scale boxes taper
        it the same way; the two rings tilt it. The ring about its own
        normal and the box that would scale it along that normal could
        not change a plane, so they are not drawn. A curved face only
        knows how to offset. A held edge keeps its fillet arrow and box,
        and gains an arrow along each face it sits between when it is a
        straight edge between two flat faces.
        """
        d = self.drag
        if d is not None and d.get("pp"):
            return self._face_handles(bool(d.get("pp_planar", True)),
                                      d["axes"])
        if d is not None and d.get("multiface"):
            return {("move", 2)}
        if self._face_mode():
            pp = self._pushpull_target()
            if pp is None:                    # several faces: one arrow
                return {("move", 2)}
            state = self.anchor_and_axes()
            return self._face_handles(bool(pp[4]),
                                      state[1] if state else pp[3])
        if self._fillet_mode():
            out = {("move", 2), ("ext", 2)}
            if self._edge_move_target() is not None:
                out |= {("move", 0), ("move", 1)}
            return out
        if (d is not None and d.get("parts")) or (
                d is None and self._parts_target() is not None):
            # faces and edges together: the three arrows move them as one
            # change; turning or scaling a set as one is not yet something
            # the geometry can do, so no rings or boxes are offered
            return {("move", i) for i in range(3)}
        out = {(kind, i) for kind in ("move", "pad", "rot", "scale")
               for i in range(3)}
        state = self.anchor_and_axes()
        if state is not None:
            out |= {("ext", i) for i in range(3)
                    if self._can_extrude(state[1][i])}
        return out

    @staticmethod
    def _face_verb(handle, grow: bool, out_of_face: bool) -> str:
        kind, _ = handle
        if grow:
            return "extrude face"
        if kind == "rot":
            return "tilt face"
        if kind == "scale":
            return "scale face"
        if kind == "pad" or not out_of_face:
            return "slide face"
        return "move face"

    def _face_handles(self, planar: bool, axes) -> set:
        """A flat face's handles for these axes: the box that extrudes,
        and the two-way arrow, only on an axis straight out of the face;
        no ring or scale box on such an axis, since those could not change
        the plane; everything on every other axis, which slides, lifts,
        tilts or tapers by however much of it lies in the plane. A curved
        face only knows how to offset, so it keeps one arrow."""
        if not planar:
            return {("move", 2)}
        out_of = self._along_normal(axes)
        on = {("move", i) for i in range(3)} | {("pad", i) for i in range(3)}
        on |= {("rot", i) for i in range(3) if i not in out_of}
        on |= {("scale", i) for i in range(3) if i not in out_of}
        on |= {("ext", i) for i in out_of}
        return on

    def _face_normal(self):
        """The held face's outward normal, or None when no face is held."""
        d = self.drag
        if d is not None and d.get("face_normal") is not None:
            return np.asarray(d["face_normal"], float)
        pp = self._pushpull_target()
        if pp is not None:
            return np.asarray(pp[3][2], float)
        mf = self._multiface_target()
        if mf is not None:
            return np.asarray(mf[3][2], float)
        return None

    def _along_normal(self, axes) -> set:
        """Indices of the axes that run straight out of the held face."""
        n = self._face_normal()
        if n is None:
            return set()
        return {i for i in range(3)
                if abs(float(np.dot(np.asarray(axes[i], float), n)))
                > 1.0 - 1e-6}

    def _two_way_axes(self) -> set:
        """Axes whose arrow has a head at each end: the one along a held
        face's normal, because in and out are both something (carve, or
        extrude)."""
        if not self._face_mode():
            return set()
        state = self._draw_anchor()
        return self._along_normal(state[1]) if state is not None else set()

    def _axis_colours(self):
        """Red, green and blue identify the X, Y and Z axes in every frame."""
        return AXIS_COLORS

    def _sweep_sources(self) -> list:
        """Everything held that a filled box could sweep, or an empty list.

        Held edges grow a surface each and leave the object they came off
        alone. A curve keeps itself and hands you a new surface, so the
        curve you were drawing with is still there to go on using. A
        surface is consumed by the solid it becomes: a spare copy of it
        buried in the solid's own face is clutter you cannot see to pick.
        Anything else — a solid, a mesh, a held control point — has
        nothing here to grow.

        The answer is kept from one call to the next, because it reads
        geometry and is asked once a frame and again on every mouse move.
        The selection and the scene revision together say when it can
        have changed.
        """
        sel = self.vp.selection
        subs = list(getattr(sel, "subobjects", []))
        key = (getattr(self.vp.scene, "revision", 0), tuple(sel.ids),
               tuple(subs))
        if self._sweep_key == key:
            return self._sweep_cache
        sources: list = []
        kinds = {k for (_o, k, _i) in subs}
        edges = [(oid, idx) for (oid, kind, idx) in subs if kind == "edge"]
        if "cv" in kinds:
            pass                             # the gumball is on the points
        elif edges:
            for oid, idx in edges:
                obj = self.vp.scene.get(oid)
                if obj is None:
                    continue
                try:
                    elist = g.edges_of(obj.shape)
                except g.GeometryError:
                    continue
                if 0 <= idx < len(elist):
                    sources.append({"src": elist[idx], "cap": False,
                                    "into": None, "layer": obj.layer_id})
        else:
            for obj in sel.objects():
                if obj.kind == "curve":
                    # cap so that a closed curve gives the box you were
                    # after and not the four walls of it; extrude ignores
                    # it when the curve is open.
                    sources.append({"src": obj.shape, "cap": True,
                                    "into": None, "layer": obj.layer_id})
                elif obj.kind == "surface":
                    sources.append({"src": obj.shape, "cap": False,
                                    "into": obj.id, "layer": obj.layer_id})
        self._sweep_key, self._sweep_cache = key, sources
        self._sweep_axes = {}
        return sources

    def _extrude_target(self, handle, modifiers, direction=None):
        """What a translate arrow with Ctrl held would grow, or None.

        A line pulled sideways is a plane, and the gumball is already
        standing on the line with an arrow pointing the way; without this
        the only road from a line to a surface is to leave the gumball,
        type extrude and pick the line again. Ctrl is the whole
        difference.

        With a direction, only what that direction would actually add to
        is given back, so a Ctrl-drag along a line's own length falls
        through to moving it rather than leaving a flattened surface lying
        on top of it.
        """
        if handle[0] != "ext" and not (handle[0] == "move"
                                       and _ctrl_held(modifiers)):
            return None
        sources = self._sweep_sources()
        if direction is not None:
            sources = [s for s in sources
                       if not g.sweep_adds_nothing(s["src"], direction)]
        return sources or None

    def _can_extrude(self, direction=None) -> bool:
        """Is there anything here a filled box could grow?

        Asked per axis, given a direction: a flat surface swept within its
        own plane, or a straight line swept along its own length, comes
        back as what it already was, so no box is drawn on that axis and
        the arrow that moves it is all that is there.
        """
        sources = self._sweep_sources()
        if not sources or direction is None:
            return bool(sources)
        k = tuple(round(float(v), 6) for v in direction)
        hit = self._sweep_axes.get(k)
        if hit is None:
            try:
                hit = any(not g.sweep_adds_nothing(s["src"], k)
                          for s in sources)
            except g.GeometryError:
                # This runs inside paint, once per axis. A shape the
                # geometry cannot measure is not worth a pane that stops
                # drawing for the rest of the session: draw the handle and
                # let the extrude itself say what is wrong with it.
                hit = True
            self._sweep_axes[k] = hit
        return hit

    def _face_mode(self) -> bool:
        """Is the gumball acting as a face push/pull or offset handle now?"""
        if self.drag is not None:
            return bool(self.drag.get("pp") or self.drag.get("multiface"))
        return (self._pushpull_target() is not None
                or self._multiface_target() is not None)

    def _fillet_mode(self) -> bool:
        """Is the gumball acting as an edge fillet handle right now?"""
        if self.drag is not None:
            return bool(self.drag.get("fillet") or self.drag.get("edge_move"))
        return (self._pushpull_target() is None
                and self._fillet_target() is not None)

    def anchor_and_axes(self):
        if self.drag is None:
            sd = self._subd_target()
            if sd is not None:               # a Sub-D's held parts
                if sd[2] is not None and self.align != "world":
                    return sd[1], tuple(np.asarray(a) for a in sd[2])
                cp = self._plane()
                return sd[1], (np.asarray(cp.xdir), np.asarray(cp.ydir),
                               np.asarray(cp.normal))
            cv = self._cv_target()
            if cv is not None:               # a held control point comes first
                cp = self._plane()
                return cv[1], (np.asarray(cp.xdir), np.asarray(cp.ydir),
                               np.asarray(cp.normal))
            pp = self._pushpull_target()
            if pp is not None:               # a held face: its own frame,
                _, _, centroid, basis, _ = pp   # unless told otherwise
                foreign = self._foreign_axes()
                return centroid, (foreign if foreign is not None else basis)
            parts = self._parts_target()
            if parts is not None:            # faces and edges together: a
                cp = self._plane()           # whole gumball on the plane's axes
                return parts[3], (np.asarray(cp.xdir), np.asarray(cp.ydir),
                                  np.asarray(cp.normal))
            mf = self._multiface_target()
            if mf is not None:               # then multi-face offset
                _, _, anchor, basis = mf
                return anchor, basis
            ft = self._fillet_target()
            if ft is not None:               # then edge fillet
                _, _, anchor, basis = ft
                return anchor, basis
        seg = (self._segment_target() if self.drag is None
               else self.drag.get("segments"))
        if seg is not None and self.drag is None:
            anchor = seg[1]                  # a held curve segment: on it
        elif seg is not None:
            anchor = self.drag["anchor"]
        else:
            objs = self.vp.selection.objects()
            if not objs:
                return None
            # Once per frame while you orbit, and again on every mouse move
            # for the hover test — so it asks each object for bounds it has
            # already been asked for. SceneObject.bbox remembers them; the
            # union is one array operation because a per-object numpy loop
            # over a whole drawing costs more than the measuring used to.
            boxes = np.array([o.bbox() for o in objs], float)
            anchor = (boxes[:, 0].min(axis=0) + boxes[:, 1].max(axis=0)) / 2
        if self.align == "world" and self.vp._detail_eye() is None:
            return anchor, (np.array([1.0, 0.0, 0.0]),
                            np.array([0.0, 1.0, 0.0]),
                            np.array([0.0, 0.0, 1.0]))
        if self.align == "view" and self.vp._detail_eye() is None:
            right, up = self.vp._eye().right_up()
            return anchor, (right, up, np.cross(right, up))
        cp = self._plane()
        if (self.align == "object" and self.drag is None and seg is None
                and self.vp._detail_eye() is None and len(objs) == 1
                and not getattr(self.vp.selection, "subobjects", None)):
            axes = self._object_axes(objs[0], cp)
            if axes is not None:
                return anchor, axes
        return anchor, (np.asarray(cp.xdir), np.asarray(cp.ydir),
                        np.asarray(cp.normal))

    def _plane(self):
        """The plane the axes lie in.

        Inside a detail it is the plane the detail looks at, so two arrows lie
        along the view and the third runs away from you — which is the way the
        drawing is being read. The construction plane the model window is set
        to would put all three of them at an angle to a front view.
        """
        eye = self.vp._detail_eye()
        if eye is None:
            return self.vp.cplane
        from .layout_view import detail_plane
        return detail_plane(eye.detail)

    def _project(self, pts):
        """Where gumball geometry lands on screen, frame or no frame.

        The handles are drawn over the drawing rather than in it, so a detail's
        edge does not cut them off the way it cuts off the model they hold: an
        object that nearly fills its window would otherwise have handles nobody
        can reach.
        """
        vp = self.vp
        return vp._eye().project(np.asarray(pts, float), vp.width(),
                                 vp.height(), clipped=False)

    def _view_dir(self, anchor):
        """Which way the eye looks where the gumball is."""
        vp = self.vp
        scr = self._project([anchor])[0]
        _origin, direction = vp._eye().ray_through(
            float(scr[0]), float(scr[1]), vp.width(), vp.height())
        return np.asarray(direction, float)

    def _usable(self, kind, axis, axes, vdir) -> bool:
        """Whether a handle can be dragged from where it is being looked at.

        An arrow pointing straight away from you, and a circle or pad seen
        exactly edge-on, are a ray parallel to the line or the plane it would
        be dragged along: that has no answer, or every answer, so the drag is
        refused. A handle that would be refused is better not drawn and not
        hit at all — in a detail, which looks squarely down one axis, they
        would otherwise lie right on top of the handles that do work.
        """
        if vdir is None:
            return True
        along = abs(float(np.dot(np.asarray(axes[axis], float), vdir)))
        if kind in ("move", "scale", "ext"):
            return along < 1.0 - 1e-6       # the line is not the line of sight
        return along > 1e-6                 # the plane faces you at all

    def _draw_anchor(self):
        """Where the gumball is drawn this frame. During a move/pad drag
        it tracks the geometry (frozen anchor + applied offset); rotate
        and scale keep the anchor as the fixed pivot. An extrude stays put
        too: the curve it is growing from has not gone anywhere.
        """
        if self.drag is None:
            state = self.anchor_and_axes()
            return None if state is None else (state[0], state[1])
        d = self.drag
        anchor = np.asarray(d["anchor"], float)
        if d["handle"][0] in ("move", "pad") and not d.get("extrude"):
            anchor = anchor + d["offset"]
        return anchor, d["axes"]

    def _size_world(self, anchor) -> float:
        """World length that projects to SIZE_PX pixels at the anchor."""
        right, _ = self.vp._eye().right_up()
        scr = self._project(np.stack([anchor, anchor + right]))
        px = float(np.hypot(scr[1, 0] - scr[0, 0], scr[1, 1] - scr[0, 1]))
        if px < 1e-6:
            return 1.0
        return SIZE_PX / px

    # -------------------------------------------------------- painting

    def paint(self, mvp):
        if not self.active():
            return
        if self._fillet_mode():
            self._paint_fillet(mvp)
            return
        state = self._draw_anchor()
        if state is None:
            return
        anchor, axes = state
        s = self._size_world(anchor)
        vdir = self._view_dir(anchor)
        on = self.handles()
        two_way = self._two_way_axes()
        colours = self._axis_colours()
        GL.glDisable(GL.GL_DEPTH_TEST)

        for i in range(3):                    # rings
            if ("rot", i) in on and self._usable("rot", i, axes, vdir):
                self._ring(mvp, anchor, axes[(i + 1) % 3], axes[(i + 2) % 3],
                           s, (*self._colour(("rot", i), colours[i]), 0.85))

        for i in range(3):                    # pads
            if ("pad", i) not in on or not self._usable("pad", i, axes, vdir):
                continue
            u, v = axes[(i + 1) % 3], axes[(i + 2) % 3]
            c0 = anchor + (u + v) * PAD0 * s
            c1 = anchor + u * PAD1 * s + v * PAD0 * s
            c2 = anchor + (u + v) * PAD1 * s
            c3 = anchor + u * PAD0 * s + v * PAD1 * s
            tris = np.asarray([c0, c1, c2, c0, c2, c3], float)
            self._tris(mvp, tris, (*self._colour(("pad", i), colours[i]),
                                   PAD_ALPHA))

        for i in range(3):                    # arrows and the two boxes
            axis = axes[i]
            if ("move", i) in on and self._usable("move", i, axes, vdir):
                color = self._colour(("move", i), colours[i])
                if i in two_way:
                    self._double_arrow(mvp, anchor, axis, s, color)
                else:
                    a0 = anchor + axis * SHAFT0 * s
                    a1 = anchor + axis * SHAFT1 * s
                    self._lines(mvp, np.asarray([a0, a1], float),
                                (*color, 1.0), 2.4)
                    self._cone(mvp, anchor, axis, axes[(i + 1) % 3],
                               axes[(i + 2) % 3], s, (*color, 1.0))
            if ("scale", i) in on and self._usable("scale", i, axes, vdir):
                kc = self._colour(("scale", i), colours[i])
                self._leader(mvp, anchor, axis, s, (*kc, 0.85))
                self._knob(mvp, anchor - axis * SCALE_POS * s, s,
                           (*kc, 1.0), fill=False)
            if ("ext", i) in on and self._usable("ext", i, axes, vdir):
                self._knob(mvp, anchor + axis * EXT_POS * s, s,
                           (*self._colour(("ext", i), colours[i]), 1.0))

        if self.drag is None:                 # the alignment tag
            tag = self.tag_position()
            if tag is not None:
                d = (tag - anchor) / (np.linalg.norm(tag - anchor) or 1.0)
                col = self._colour(("menu", 0), TAG_COLOR)
                self._lines(mvp, np.asarray(
                    [anchor + d * 0.92 * s, tag - d * TAG_R * 1.6 * s],
                    float), (*col, 0.75), 1.2)
                self._ring_at(mvp, tag, TAG_R * s, (*col, 1.0))
        if self._face_mode():                 # a faint square in the plane
            n = self._face_normal()
            u, v = _frame(n if n is not None else axes[2])
            r = PAD0 * s
            c0, c1 = anchor + (u + v) * r, anchor + (u - v) * r
            c2, c3 = anchor - (u + v) * r, anchor - (u - v) * r
            self._lines(mvp, np.asarray([c0, c1, c1, c2, c2, c3, c3, c0],
                                        float),
                        (*self._colour(("move", 2), PP_COLOR), 0.5), 1.4)
        GL.glEnable(GL.GL_DEPTH_TEST)
        self.vp._line_width(1.0)

    def _face_is_planar(self) -> bool:
        if self.drag is not None:
            return bool(self.drag.get("pp")) and self.drag.get("pp_planar",
                                                               True)
        pp = self._pushpull_target()
        return pp is not None and bool(pp[4])

    def _colour(self, handle, base):
        """`base`, or the hover colour while this handle is hot."""
        if self.hover == handle or (self.drag is not None
                                    and self.drag["handle"] == handle):
            return HOVER_COLOR
        return base

    def _ring(self, mvp, anchor, u, v, s, color):
        pts = [anchor + ARC_R * s * (u * math.cos(k / 48 * 2 * math.pi)
                                     + v * math.sin(k / 48 * 2 * math.pi))
               for k in range(49)]
        arr = np.asarray(pts, float)
        segs = np.stack([arr[:-1], arr[1:]], axis=1).reshape(-1, 3)
        self._lines(mvp, segs, color, 1.6)

    def _ring_at(self, mvp, centre, radius, color):
        """A small circle facing you: the alignment tag."""
        right, up = self.vp._eye().right_up()
        pts = [centre + radius * (right * math.cos(k / 20 * 2 * math.pi)
                                  + up * math.sin(k / 20 * 2 * math.pi))
               for k in range(21)]
        arr = np.asarray(pts, float)
        segs = np.stack([arr[:-1], arr[1:]], axis=1).reshape(-1, 3)
        self._lines(mvp, segs, color, 1.4)

    def _double_arrow(self, mvp, anchor, axis, s, color):
        """An arrow with a head at each end, for a handle that goes both
        ways from where it stands."""
        u, v = _frame(axis)
        self._lines(mvp, np.asarray(
            [anchor - axis * SHAFT1 * s, anchor + axis * SHAFT1 * s],
            float), (*color, 1.0), 2.4)
        self._cone(mvp, anchor, axis, u, v, s, (*color, 1.0))
        self._cone(mvp, anchor, -axis, u, v, s, (*color, 1.0))

    def _paint_fillet(self, mvp):
        """A single outward arrow at the selected edges' midpoint whose length
        sets the fillet radius, plus a small quarter-round arc as a hint."""
        state = self._draw_anchor()
        if state is None:
            return
        anchor, axes = state
        s = self._size_world(anchor)
        u, v, n = axes[0], axes[1], axes[2]
        GL.glDisable(GL.GL_DEPTH_TEST)
        hot = (self.hover == ("move", 2)
               or (self.drag is not None
                   and self.drag["handle"] == ("move", 2)))
        col = HOVER_COLOR if hot else FILLET_COLOR
        self._lines(mvp, np.asarray(
            [anchor + n * SHAFT0 * s, anchor + n * SHAFT1 * s], float),
            (*col, 1.0), 2.6)
        self._cone(mvp, anchor, n, u, v, s, (*col, 1.0))
        # quarter-round arc (fillet motif) in the n-u plane at the anchor
        r = 0.42 * s
        pts = []
        for k in range(13):
            a = k / 12 * (math.pi / 2)
            pts.append(anchor + r * (n * math.cos(a) + u * math.sin(a)))
        arr = np.asarray(pts, float)
        segs = np.stack([arr[:-1], arr[1:]], axis=1).reshape(-1, 3)
        self._lines(mvp, segs, (*col, 0.7), 1.6)
        # The edge gets the same filled box as everything else, so it is not
        # the one case left needing the keyboard: the arrow rounds the edge
        # off, the box pulls a surface out of it.
        ext = (HOVER_COLOR if self.hover == ("ext", 2) else PP_COLOR)
        self._knob(mvp, anchor + n * EXT_POS * s, s, (*ext, 1.0))
        if self._edge_move_target() is not None:
            # and an arrow along each face the edge sits between, which
            # moves the edge and lets that face lean to keep hold of it
            vdir = self._view_dir(anchor)
            for i in (0, 1):
                if self._usable("move", i, axes, vdir):
                    self._double_arrow(mvp, anchor, axes[i], s,
                                       self._colour(("move", i), PP_COLOR))
        GL.glEnable(GL.GL_DEPTH_TEST)
        self.vp._line_width(1.0)

    def _cone(self, mvp, anchor, axis, u, v, s, color):
        tip = anchor + axis * CONE1 * s
        base = anchor + axis * SHAFT1 * s
        r = 0.055 * s
        tris = []
        n = 10
        for k in range(n):
            a0 = k / n * 2 * math.pi
            a1 = (k + 1) / n * 2 * math.pi
            p0 = base + r * (u * math.cos(a0) + v * math.sin(a0))
            p1 = base + r * (u * math.cos(a1) + v * math.sin(a1))
            tris.extend([tip, p0, p1])
        self._tris(mvp, np.asarray(tris, float), color)

    def _knob(self, mvp, center, s, color, fill: bool = True):
        """A box facing you: filled to grow the thing, hollow to scale it."""
        cam = self.vp._eye()
        right, up = cam.right_up()
        r = 0.06 * s
        c0 = center - right * r - up * r
        c1 = center + right * r - up * r
        c2 = center + right * r + up * r
        c3 = center - right * r + up * r
        if fill:
            self._tris(mvp, np.asarray([c0, c1, c2, c0, c2, c3], float),
                       color)
            return
        self._lines(mvp, np.asarray([c0, c1, c1, c2, c2, c3, c3, c0],
                                    float), color, 1.8)

    def _leader(self, mvp, anchor, axis, s, color):
        """The dashed run back from the pivot to the scale box.

        It leaves the anchor where the shaft does and goes the other way, so
        the hollow box is not a stray mark floating behind the gumball: the
        dashes say which axis it belongs to and that it is the other end of
        the same handle the arrow is one end of.
        """
        n, run = 6, SCALE_POS - DASH0 - 0.06
        pts = []
        for k in range(n):
            t0 = DASH0 + run * (k / n)
            t1 = t0 + run * 0.55 / n
            pts.extend([anchor - axis * t0 * s, anchor - axis * t1 * s])
        self._lines(mvp, np.asarray(pts, float), color, 1.4)

    def _paper(self, pts):
        """The points to upload: as they are, or where they appear on a sheet.

        The handles are built in the model, like everything a detail shows, so
        on a sheet they come back out through the window that is showing them
        rather than landing on the paper at the model's own numbers. Both
        uploads go through here, so nothing drawn can miss it.
        """
        eye = self.vp._detail_eye()
        return pts if eye is None else eye.to_paper(pts)

    def _lines(self, mvp, pts, color, width):
        from .viewport import rebased
        vp = self.vp
        # On paper the anchor is None and rebased is a plain cast; in the
        # model it is the frame anchor already folded into `mvp`, so far
        # handles hold as still as the geometry they stand on. The handles
        # are built in float64 for the same reason the kernel keeps its
        # coordinates there: the subtraction here needs digits to work on.
        pts = self._paper(pts)
        vp._preview.update(rebased(pts.reshape(-1, 3), vp._frame_anchor))
        vp._set_line_uniforms(mvp, color)
        vp._line_width(width)
        GL.glBindVertexArray(vp._preview.vao)
        GL.glDrawArrays(GL.GL_LINES, 0, len(pts.reshape(-1, 3)))

    def _tris(self, mvp, pts, color):
        from .viewport import rebased
        vp = self.vp
        pts = self._paper(pts)
        vp._preview.update(rebased(pts, vp._frame_anchor))
        vp._set_line_uniforms(mvp, color)
        GL.glBindVertexArray(vp._preview.vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(pts))

    def readout(self):
        """(text, (screen_x, screen_y)) for the value readout, pinned to
        where the drag STARTED — a typed move sends the geometry (and its
        live anchor) off screen, so the readout stays put. None if there
        is nothing to show."""
        d = self.drag
        if d is None:
            return None
        anchor = np.asarray(d["anchor"], float)
        scr = self._project([anchor])[0]
        if scr[2] <= 0:
            return None
        kind = d["handle"][0]
        if d["typed"]:
            unit = {"move": "", "rot": "°", "scale": "×"}.get(kind, "")
            prompt = {"move": "distance", "rot": "angle",
                      "scale": "factor"}.get(kind, "")
            text = f"{prompt}: {d['typed']}{unit}"
        elif d.get("armed"):
            prompt = {"move": "distance", "rot": "angle",
                      "scale": "factor"}.get(kind, "")
            text = f"type a {prompt}, Enter"
        else:
            text = d.get("last_label", "")
        if not text:
            return None
        return text, (int(scr[0]) + 18, int(scr[1]) - 14)

    # ------------------------------------------------------- hit testing

    def hit_test(self, px, py):
        if not self.active():
            return None
        state = self.anchor_and_axes()
        if state is None:
            return None
        anchor, axes = state
        s = self._size_world(anchor)
        vdir = self._view_dir(anchor)     # what is not worth testing for

        def scr(p):
            out = self._project([p])[0]
            return out[:2] if out[2] > 0 else None

        cursor = np.array([px, py])

        def on_ring(i):
            u, v = axes[(i + 1) % 3], axes[(i + 2) % 3]
            best = np.inf
            for k in range(36):
                ang = k / 36 * 2 * math.pi
                p = scr(anchor + ARC_R * s * (u * math.cos(ang)
                                              + v * math.sin(ang)))
                if p is not None:
                    best = min(best, float(np.linalg.norm(p - cursor)))
            return best < 7

        def on_arrow(i, both_ways):
            a = scr(anchor - axes[i] * (CONE1 if both_ways else -SHAFT0) * s)
            b = scr(anchor + axes[i] * CONE1 * s)
            return (a is not None and b is not None
                    and _seg_dist(cursor, a, b) < 8)

        if self._fillet_mode():               # radius arrow, the box on it,
            n = axes[2]                       # and the two that move the edge
            p = scr(anchor + n * EXT_POS * s)
            if p is not None and np.linalg.norm(p - cursor) < 6.5:
                return ("ext", 2)
            a = scr(anchor)
            b = scr(anchor + n * CONE1 * s)
            if a is not None and b is not None and _seg_dist(cursor, a, b) < 8:
                return ("move", 2)
            if self._edge_move_target() is not None:
                for i in (0, 1):
                    if (self._usable("move", i, axes, vdir)
                            and on_arrow(i, True)):
                        return ("move", i)
            return None

        if self.drag is None:
            tag = self.tag_position()
            t = scr(tag) if tag is not None else None
            if t is not None and np.linalg.norm(t - cursor) < 8:
                return ("menu", 0)
        on = self.handles()
        two_way = self._two_way_axes()
        # the boxes (smallest targets first, and the filled one sits on the
        # shaft, so it has to be asked about before the arrow it lies along)
        for kind, along in (("ext", EXT_POS), ("scale", -SCALE_POS)):
            for i in range(3):
                if ((kind, i) not in on
                        or not self._usable(kind, i, axes, vdir)):
                    continue
                p = scr(anchor + axes[i] * along * s)
                if p is not None and np.linalg.norm(p - cursor) < 6.5:
                    return (kind, i)
        for i in range(3):                    # pads
            if ("pad", i) not in on or not self._usable("pad", i, axes, vdir):
                continue
            u, v = axes[(i + 1) % 3], axes[(i + 2) % 3]
            corners = [anchor + (u * a + v * b) * s
                       for a, b in ((PAD0, PAD0), (PAD1, PAD0),
                                    (PAD1, PAD1), (PAD0, PAD1))]
            pts = [scr(c) for c in corners]
            if all(p is not None for p in pts) and _in_poly(cursor, pts):
                return ("pad", i)
        for i in range(3):                    # arrows
            if ("move", i) in on and self._usable("move", i, axes, vdir):
                if on_arrow(i, i in two_way):
                    return ("move", i)
        for i in range(3):                    # rings
            if ("rot", i) in on and self._usable("rot", i, axes, vdir):
                if on_ring(i):
                    return ("rot", i)
        return None

    def update_hover(self, px, py) -> bool:
        new = self.hit_test(px, py)
        if new != self.hover:
            self.hover = new
            return True
        return False

    # ----------------------------------------------------------- dragging

    def begin_drag(self, handle, px, py, modifiers) -> bool:
        if handle == ("menu", 0):
            # A press, not a drag: the menu takes the release. True so the
            # press is spent here and does not go on to pick something.
            self.open_menu(px, py)
            return True
        state = self.anchor_and_axes()
        if state is None:
            return False
        anchor, axes = state
        vp = self.vp
        sd = self._subd_target()
        if sd is not None:
            return self._begin_subd(handle, px, py, modifiers, anchor, axes,
                                    sd)
        cv = self._cv_target()
        seg = None if cv is not None else self._segment_target()
        pp = None if (cv is not None or seg is not None) \
            else self._pushpull_target()
        parts = (None if (cv is not None or seg is not None or pp is not None)
                 else self._parts_target())
        mf = (None if (cv is not None or seg is not None or pp is not None
                       or parts is not None)
              else self._multiface_target())
        ex = (None if (cv is not None or pp is not None or mf is not None
                       or parts is not None)
              else self._extrude_target(handle, modifiers,
                                       axes[handle[1]]))
        if ex is not None:
            seg = None                        # the box grows the segment
        ft = (None if (cv is not None or seg is not None or pp is not None
                       or mf is not None or ex is not None)
              else self._fillet_target())
        if handle[0] == "ext" and ex is None and pp is None:
            # Nothing here grows. Doing nothing beats quietly moving the
            # thing you were trying to grow.
            return False
        grow = False                          # a face growing new walls
        em = None                             # a held edge being moved
        if cv is not None:                    # held control points
            originals = {}
            for oid in cv[0]:
                obj = vp.scene.get(oid)
                if obj is not None:
                    originals[oid] = obj.shape
            if not originals:
                return False
            self.vp.window_checkpoint("gumball " + handle[0])
        elif seg is not None:                 # held curve segments
            originals = {}
            for oid in seg[0]:
                obj = vp.scene.get(oid)
                if obj is not None:
                    originals[oid] = obj.shape
            if not originals:
                return False
            self.vp.window_checkpoint("gumball " + handle[0])
        elif pp is not None:                  # a held face
            planar = bool(pp[4])
            if handle not in self._face_handles(planar, axes):
                return False
            obj = vp.scene.get(pp[0])
            if obj is None:
                return False
            originals = {pp[0]: obj.shape}
            # The box grows the face with new walls; so does Ctrl and the
            # arrow, the shortcut the rest of the gumball already answers.
            out_of = self._along_normal(axes)
            grow = planar and (handle[0] == "ext" or (
                handle[0] == "move" and handle[1] in out_of
                and _ctrl_held(modifiers)))
            self.vp.window_checkpoint(
                self._face_verb(handle, grow, handle[1] in out_of))
        elif parts is not None:               # faces and edges together
            if handle[0] != "move":
                return False                  # arrows only: moved as one
            obj = vp.scene.get(parts[0])
            if obj is None:
                return False
            originals = {parts[0]: obj.shape}
            self.vp.window_checkpoint("move parts")
        elif mf is not None:                  # multi-face offset mode
            if handle != ("move", 2):
                return False
            obj = vp.scene.get(mf[0])
            if obj is None:
                return False
            originals = {mf[0]: obj.shape}
            self.vp.window_checkpoint("push faces")
        elif ex is not None:                  # Ctrl: grow it, do not move it
            # Nothing is built here. A drag that never leaves the anchor has
            # grown nothing, and a surface of no height is not something the
            # drawing should be asked to hold even for a frame.
            originals = {s["into"]: vp.scene.get(s["into"]).shape
                         for s in ex if s["into"] is not None}
            self.vp.window_checkpoint("gumball extrude")
        elif ft is not None:                  # a held edge
            obj = vp.scene.get(ft[0])
            if obj is None:
                return False
            if handle == ("move", 2):         # the radius arrow
                originals = {ft[0]: obj.shape}
                self.vp.window_checkpoint("fillet")
            elif handle in (("move", 0), ("move", 1)):
                em = self._edge_move_target()
                if em is None:
                    return False
                originals = {ft[0]: obj.shape}
                self.vp.window_checkpoint("move edge")
            else:
                return False
        else:
            objs = vp.selection.objects()
            if not objs:
                return False
            copy_mode = bool(modifiers & Qt.KeyboardModifier.AltModifier) and \
                handle[0] in ("move", "pad")
            self.vp.window_checkpoint("gumball " + handle[0])
            if copy_mode:
                new_objs = []
                for o in objs:
                    new_objs.append(vp.scene.add(g.copy_shape(o.shape),
                                                 layer_id=o.layer_id))
                vp.selection.set([o.id for o in new_objs])
                objs = new_objs
            originals = {o.id: o.shape for o in objs}
        origin, direction = vp._eye().ray_through(px, py, vp.width(),
                                                  vp.height())
        kind, i = handle
        ref = None
        if kind in ("move", "scale", "ext"):
            t = ray_line_parameter(origin, direction, anchor, axes[i])
            if t is None:
                return False
            ref = t
        elif kind == "pad":
            hit = ray_plane_any(origin, direction, anchor, axes[i])
            if hit is None:
                return False
            ref = hit
        elif kind == "rot":
            hit = ray_plane_any(origin, direction, anchor, axes[i])
            if hit is None:
                return False
            vec = hit - anchor
            if np.linalg.norm(vec) < 1e-9:
                return False
            ref = vec / np.linalg.norm(vec)
        self.drag = {
            "handle": handle, "anchor": anchor, "axes": axes,
            "originals": originals,
            "cvs": dict(cv[0]) if cv is not None else None,
            "segments": ({k: list(v) for k, v in seg[0].items()}
                         if seg is not None else None),
            "segment_mids": {},
            "parts": ((parts[0], list(parts[1]), list(parts[2]))
                      if parts is not None else None),
            "pp": (pp[0], pp[1]) if pp is not None else None,
            "pp_planar": bool(pp[4]) if pp is not None else True,
            "multiface": (mf[0], list(mf[1])) if mf is not None else None,
            "fillet": ((ft[0], list(ft[1]))
                       if ft is not None and em is None else None),
            "chamfer": ft is not None and em is None and _alt_held(modifiers),
            "edge_move": em,
            "edge_dir": (np.asarray(self._edge_dir(em), float)
                         if em is not None else None),
            "face_grow": grow,
            "face_normal": (np.asarray(pp[3][2], float) if pp is not None
                            else None),
            "turned": 0.0, "reshaped": False, "tilt_axis": None,
            "extrude": ex, "made": {},
            "ref": ref, "last_label": "", "offset": np.zeros(3),
            "typed": "", "armed": False, "moved": False,
        }
        vp.selection.rebuilding = self.rebuilding_id()
        return True

    def _begin_subd(self, handle, px, py, modifiers, anchor, axes, sd):
        """A drag of held Sub-D parts. With Ctrl on an arrow, or on the
        box on it, the held faces are extruded first and the drag moves
        the extruded faces: walls grow behind them as they go, Rhino's
        way of pulling a Sub-D's face out."""
        vp = self.vp
        faces = {}
        for oid, kind, idx in vp.selection.subobjects:
            if kind == "face":
                faces.setdefault(oid, []).append(int(idx))
        grow = bool(faces) and (handle[0] == "ext" or (
            handle[0] == "move" and _ctrl_held(modifiers)))
        if handle[0] == "ext" and not grow:
            return False
        originals = {oid: vp.scene.get(oid).shape for oid in sd[0]
                     if vp.scene.get(oid) is not None}
        if not originals:
            return False
        held = {k: list(v) for k, v in sd[0].items()}
        before = None
        vp.window_checkpoint("gumball extrude" if grow
                             else "gumball " + handle[0])
        if grow:
            from ..core import subd_edit as se
            before = dict(originals)
            for oid, fs in faces.items():
                grown = se.extrude_faces(originals[oid], fs,
                                         offset=(0.0, 0.0, 0.0))
                vp.scene.replace_shape(oid, grown)
                originals[oid] = grown
                held[oid] = grown.part_vertices(fs).tolist()
            handle = ("move", handle[1])
        return self._start(handle, px, py, anchor, axes, originals,
                           subd=held, subd_before=before)

    def _start(self, handle, px, py, anchor, axes, originals, **extra):
        """The drag a part held outside the B-rep paths begins: the same
        reference on the handle as any other, and nothing else to set."""
        vp = self.vp
        origin, direction = vp._eye().ray_through(px, py, vp.width(),
                                                  vp.height())
        kind, i = handle
        if kind in ("move", "scale"):
            ref = ray_line_parameter(origin, direction, anchor, axes[i])
        elif kind == "pad":
            ref = ray_plane_any(origin, direction, anchor, axes[i])
        elif kind == "rot":
            hit = ray_plane_any(origin, direction, anchor, axes[i])
            if hit is None or np.linalg.norm(hit - anchor) < 1e-9:
                ref = None
            else:
                ref = (hit - anchor) / np.linalg.norm(hit - anchor)
        else:
            ref = None
        if ref is None:
            before = extra.get("subd_before")
            for oid, shape in (before or {}).items():
                vp.scene.replace_shape(oid, shape)
            vp.window_discard_checkpoint()
            return False
        self.drag = {
            "handle": handle, "anchor": anchor, "axes": axes,
            "originals": originals, "cvs": None, "segments": None,
            "segment_mids": {}, "parts": None, "pp": None,
            "pp_planar": True, "multiface": None, "fillet": None,
            "chamfer": False, "edge_move": None, "edge_dir": None,
            "face_grow": False, "face_normal": None,
            "turned": 0.0, "reshaped": False, "tilt_axis": None,
            "extrude": None, "made": {},
            "ref": ref, "last_label": "", "offset": np.zeros(3),
            "typed": "", "armed": False, "moved": False,
        }
        self.drag.update(extra)
        vp.selection.rebuilding = None
        return True

    def drag_to(self, px, py, modifiers) -> str:
        d = self.drag
        if d is None or d["typed"]:      # numeric entry overrides the mouse
            return d["last_label"] if d else ""
        vp = self.vp
        anchor, axes = d["anchor"], d["axes"]
        kind, i = d["handle"]
        origin, direction = vp._eye().ray_through(px, py, vp.width(),
                                                  vp.height())
        uniform = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        d["moved"] = True
        if d.get("fillet"):                  # hold Alt to chamfer instead
            d["chamfer"] = _alt_held(modifiers)
        if kind == "pad":
            hit = ray_plane_any(origin, direction, anchor, axes[i])
            if hit is None:
                return d["last_label"]
            if uniform and not any(d.get(key) for key in (
                    "cvs", "pp", "multiface", "fillet", "edge_move",
                    "extrude")):
                start_radius = float(np.linalg.norm(d["ref"] - anchor))
                if start_radius < 1e-9:
                    return d["last_label"]
                factor = max(float(np.linalg.norm(hit - anchor))
                             / start_radius, 0.01)
                self._scale_in_plane_by(anchor, axes[i], factor)
                d["reshaped"] = abs(factor - 1.0) > 1e-9
                d["last_label"] = f"scale {factor:.3f} (in plane)"
                return d["last_label"]
            delta = hit - d["ref"]
            if d.get("pp"):                   # a held face: lift, then slide
                oid, fidx = d["pp"]
                orig = d["originals"].get(oid)
                if self._rebuild(
                        oid, orig, float(np.linalg.norm(delta)),
                        lambda _v: self._face_slid(orig, fidx, delta)):
                    d["offset"] = np.asarray(delta, float)
                    d["reshaped"] = True
                    d["last_label"] = (
                        "slide face " + vp.scene.format_length(
                            float(np.linalg.norm(delta))))
                return d["last_label"]
            d["offset"] = np.asarray(delta, float)
            self._move_by(delta)
            d["last_label"] = ("move "
                               + vp.scene.format_length(float(
                                   np.linalg.norm(delta))))
            return d["last_label"]
        if kind in ("move", "ext"):
            t = ray_line_parameter(origin, direction, anchor, axes[i])
            if t is None:
                return d["last_label"]
            value = t - d["ref"]
            if vp.grid_snap and vp.grid_snap_step > 0:
                value = round(value / vp.grid_snap_step) * vp.grid_snap_step
        elif kind == "rot":
            hit = ray_plane_any(origin, direction, anchor, axes[i])
            if hit is None:
                return d["last_label"]
            vec = hit - anchor
            n = np.linalg.norm(vec)
            if n < 1e-9:
                return d["last_label"]
            vec = vec / n
            cosv = float(np.clip(np.dot(d["ref"], vec), -1, 1))
            sign = float(np.dot(np.cross(d["ref"], vec), axes[i]))
            value = math.degrees(math.acos(cosv)) * (1 if sign >= 0 else -1)
            if uniform:
                value = round(value / 15.0) * 15.0
        elif kind == "scale":
            t = ray_line_parameter(origin, direction, anchor, axes[i])
            if t is None or abs(d["ref"]) < 1e-9:
                return d["last_label"]
            value = t / d["ref"]
        else:
            return d["last_label"]
        return self.apply_scalar(value, uniform=uniform)

    def apply_scalar(self, value: float, uniform: bool = False) -> str:
        """Apply the move/rotate/scale transform for a single value and
        return its label. Shared by mouse drag and typed entry."""
        d = self.drag
        if d is None:
            return ""
        vp = self.vp
        kind, i = d["handle"]
        anchor, axes = d["anchor"], d["axes"]
        if kind in ("move", "ext"):
            if d.get("extrude"):              # the box, or Ctrl and an arrow
                self._extrude_by(axes[i], float(value))
                d["offset"] = np.asarray(axes[i] * value, float)
                label = "extrude " + vp.scene.format_length(float(value))
            elif d.get("pp") and i not in self._along_normal(axes):
                oid, fidx = d["pp"]           # a held face, along an axis
                orig = d["originals"].get(oid)   # that lies in it, or leans
                if not self._rebuild(
                        oid, orig, value,
                        lambda v: self._face_slid(orig, fidx, axes[i] * v)):
                    return d["last_label"]
                d["offset"] = np.asarray(axes[i] * value, float)
                label = "slide face " + vp.scene.format_length(float(value))
            elif d.get("pp"):                 # a held face, in or out
                oid, fidx = d["pp"]
                orig = d["originals"].get(oid)
                planar = d.get("pp_planar", True)
                grow = bool(d.get("face_grow"))
                n = d.get("face_normal")
                sign = (1.0 if n is None
                        else float(np.sign(np.dot(axes[i], n)) or 1.0))
                if not self._rebuild(
                        oid, orig, value, lambda v: self._face_moved(
                            orig, fidx, v * sign, planar, grow)):
                    return d["last_label"]
                d["offset"] = np.asarray(axes[i] * value, float)
                verb = ("extrude face" if grow else "move face" if planar
                        else "offset")
                label = verb + " " + vp.scene.format_length(float(value))
            elif d.get("edge_move"):          # a held edge, along a face
                oid, eidx = d["edge_move"]
                orig = d["originals"].get(oid)
                delta = np.asarray(axes[i] * value, float)
                if not self._rebuild(
                        oid, orig, value,
                        lambda v: g.move_edge(orig, eidx, tuple(delta))):
                    return d["last_label"]
                d["offset"] = delta
                label = "move edge " + vp.scene.format_length(float(value))
            elif d.get("parts"):              # faces and edges, as one change
                oid, fidx, eidx = d["parts"]
                orig = d["originals"].get(oid)
                delta = np.asarray(axes[i] * value, float)
                if not self._rebuild(
                        oid, orig, value,
                        lambda v: g.move_parts(orig, fidx, eidx, tuple(delta))):
                    return d["last_label"]
                d["offset"] = delta
                label = "move parts " + vp.scene.format_length(float(value))
            elif d.get("multiface"):          # offset every selected face
                oid, idxs = d["multiface"]
                orig = d["originals"].get(oid)
                if orig is not None and vp.scene.get(oid) is not None:
                    if abs(value) > 1e-4:
                        try:
                            vp.scene.replace_shape(
                                oid, g.offset_faces(orig,
                                                    {k: value for k in idxs}))
                        except g.GeometryError:
                            pass          # too big — keep last good
                    else:
                        vp.scene.replace_shape(oid, orig)   # 0 → original
                d["offset"] = np.asarray(axes[i] * value, float)
                label = (f"push {len(idxs)} faces "
                         + vp.scene.format_length(float(value)))
            elif d.get("fillet"):             # edge fillet/chamfer, radius=value
                oid, idxs = d["fillet"]
                orig = d["originals"].get(oid)
                radius = float(value)
                chamfer = bool(d.get("chamfer"))
                if orig is not None and vp.scene.get(oid) is not None:
                    if radius > 1e-4:
                        try:
                            edges = [g.edges_of(orig)[k] for k in idxs]
                            vp.scene.replace_shape(
                                oid, g.fillet_edges(orig, radius, edges=edges,
                                                    chamfer=chamfer))
                        except (g.GeometryError, IndexError):
                            pass          # too big — keep last good
                    else:
                        vp.scene.replace_shape(oid, orig)   # 0 → no fillet
                d["offset"] = np.asarray(axes[i] * max(radius, 0.0), float)
                verb = "chamfer" if chamfer else "fillet"
                label = verb + " " + vp.scene.format_length(float(radius))
            else:
                delta = axes[i] * value
                d["offset"] = np.asarray(delta, float)
                self._move_by(delta)
                label = "move " + vp.scene.format_length(float(value))
        elif kind == "rot" and d.get("pp"):   # tilt a held face
            oid, fidx = d["pp"]
            orig = d["originals"].get(oid)
            n = d.get("face_normal")
            axis = np.asarray(axes[i], float)
            if n is not None:                 # about the axis laid into it
                axis = axis - n * float(np.dot(axis, n))
                axis = axis / (np.linalg.norm(axis) or 1.0)
            if not self._rebuild(oid, orig, value, lambda v: g.tilt_face(
                    orig, fidx, tuple(anchor), tuple(axis), v)):
                return d["last_label"]
            d["tilt_axis"] = axis
            d["turned"] = float(value)
            label = f"tilt {value:.1f}°"
        elif kind == "rot":
            self._turn_by(anchor, axes[i], value)
            label = f"rotate {value:.1f}°"
        elif kind == "scale" and d.get("pp"):  # taper a held face
            if abs(value) < 1e-4:
                return d["last_label"]
            oid, fidx = d["pp"]
            orig = d["originals"].get(oid)
            if not self._rebuild(
                    oid, orig, value - 1.0,
                    lambda _v: g.scale_face(
                        orig, fidx, float(value),
                        axis=None if uniform else tuple(axes[i]))):
                return d["last_label"]
            d["reshaped"] = True
            label = f"scale face {value:.3f}" + (" (uniform)" if uniform
                                                 else "")
        elif kind == "scale":
            if abs(value) < 1e-4:
                return d["last_label"]
            if uniform:
                self._scale_by(anchor, None, value)
                label = f"scale {value:.3f} (uniform)"
            else:
                self._scale_by(anchor, axes[i], value)
                label = f"scale {value:.3f}"
        else:
            return d["last_label"]
        d["last_label"] = label
        return label

    # -------------------------------------------------------- numeric entry

    def accepts_typing(self) -> bool:
        return self.drag is not None and self.drag["handle"][0] in _ONE_DOF

    def type_char(self, ch: str) -> bool:
        """Feed a keystroke ('0'..'9', '.', '-', 'back') to numeric entry.
        Returns True if consumed."""
        d = self.drag
        if d is None or d["handle"][0] not in _ONE_DOF:
            return False
        if ch == "back":
            d["typed"] = d["typed"][:-1]
        elif ch in "0123456789.-":
            d["typed"] += ch
        else:
            return False
        self._preview_typed()
        return True

    def _parse_typed(self):
        s = self.drag["typed"]
        if s in ("", "-", ".", "-.", "+"):
            return None
        try:
            return float(s)
        except ValueError:
            return None

    def _preview_typed(self):
        val = self._parse_typed()
        if val is None:
            self._apply(lambda s: s, np.eye(4))   # revert to originals
            self.drag["offset"] = np.zeros(3)
            self.drag["last_label"] = ""
        else:
            self.apply_scalar(val)

    def commit_typed(self) -> bool:
        d = self.drag
        if d is None:
            return False
        val = self._parse_typed()
        if val is None:
            return False
        self.apply_scalar(val)
        self.end_drag()
        return True

    def arm(self):
        """Keep an un-dragged handle click alive so a value can be typed."""
        if self.drag is not None and self.drag["handle"][0] in _ONE_DOF:
            self.drag["armed"] = True

    # What is being held is either whole objects or some of one object's
    # control points, and every handle has to do the same thing to both. A
    # shape transform says nothing about where a single pole should end up,
    # so each of these says it once, in the two ways it has to be said.

    def _apply_points(self, at, whole, matrix=None):
        """Held control points and held curve segments take the transform
        as a point map `at`; whole objects take it as the shape transform
        `whole`, which is the 4x4 `matrix` when one is given."""
        if self.drag.get("subd"):
            self._apply_subd(at)
        elif self.drag.get("cvs"):
            self._apply_cvs(at)
        elif self.drag.get("segments"):
            self._apply_segments(at)
        else:
            self._apply(whole, matrix)

    def _move_by(self, delta):
        d = self.drag
        if d.get("parts"):
            # faces and edges held together move as one change, from the
            # shape the drag began on every time (see _apply_cvs)
            oid, fidx, eidx = d["parts"]
            self._rebuild(oid, d["originals"].get(oid),
                          float(np.linalg.norm(delta)),
                          lambda v: g.move_parts(d["originals"][oid], fidx,
                                                 eidx, tuple(delta)))
            return
        self._apply_points(lambda p: p + delta,
                           lambda s: g.translate(s, tuple(delta)),
                           math3d.translation(delta))

    def _turn_by(self, anchor, axis, degrees):
        self._apply_points(
            lambda p: _turned(p, anchor, axis, degrees),
            lambda s: g.rotate(s, tuple(anchor), tuple(axis), degrees),
            math3d.rotation(anchor, axis, degrees))

    def _scale_by(self, anchor, axis, value):
        """About `anchor`, along `axis`, or every way if `axis` is None."""
        if axis is None:
            self._apply_points(
                lambda p: anchor + (p - anchor) * value,
                lambda s: g.scale(s, tuple(anchor), value),
                math3d.scaling(anchor, value))
        else:
            self._apply_points(
                lambda p: p + axis * float(np.dot(p - anchor, axis))
                * (value - 1.0),
                lambda s: g.scale_along_axis(
                    s, tuple(anchor), tuple(axis), value),
                math3d.axis_scaling(anchor, axis, value))

    def _scale_in_plane_by(self, anchor, normal, value):
        """Scale equally in the plane through `anchor`, preserving normal."""
        anchor = np.asarray(anchor, float)
        normal = np.asarray(normal, float)
        normal = normal / (np.linalg.norm(normal) or 1.0)
        plane = np.eye(3) - np.outer(normal, normal)
        linear = np.eye(3) + (float(value) - 1.0) * plane
        matrix = np.eye(4)
        matrix[:3, :3] = linear
        matrix[:3, 3] = anchor - linear @ anchor
        self._apply_points(lambda p: linear @ p + matrix[:3, 3],
                           lambda s: g.apply_matrix(s, matrix), matrix)

    def _rebuild(self, oid, orig, value, make):
        """Show `make(value)` in place of the held solid, or the original
        at zero. A value the kernel cannot build keeps whatever was showing:
        too far is not an error worth losing the drag over. Return whether
        the scene accepted this value so the handles track the same shape."""
        vp = self.vp
        if orig is None or vp.scene.get(oid) is None:
            return False
        if abs(float(value)) < 1e-9:
            vp.scene.replace_shape(oid, orig)
            return True
        try:
            vp.scene.replace_shape(oid, make(float(value)))
        except (g.GeometryError, IndexError):
            return False
        return True

    @staticmethod
    def _face_moved(orig, fidx, value, planar, grow):
        """The shape with one face carried `value` along its normal.

        Growing puts new walls under the face on its old outline. Moving
        lets the faces beside it stretch to meet it instead, so a chamfer
        stays a chamfer and a leaning wall keeps leaning; when the kernel
        cannot manage that for a flat face, as on a surface or beside a
        face lying flat next to it, the faces beside it follow its corners
        the way a mesh modeller's would. Only a solid falls back to new
        walls after that. A curved face only knows how to offset.
        """
        if not planar:
            return g.offset_face(orig, fidx, value)
        if grow:
            return g.push_pull(orig, fidx, value)
        try:
            return g.offset_face(orig, fidx, value)
        except g.GeometryError:
            pass
        normal = g.face_point_normal(g.faces_of(orig)[fidx])[1]
        try:
            return g.move_face(orig, fidx, tuple(v * value for v in normal))
        except g.GeometryError:
            # the arrow builds no walls on a surface (#176): that is the
            # square's job; a solid keeps its old way out
            if g.shape_kind(orig) != "solid":
                raise
            return g.push_pull(orig, fidx, value)

    def _face_slid(self, orig, fidx, delta):
        """A held face carried by a pad's vector: out along its normal
        first, with the old walls stretching, then along itself, with the
        faces beside it leaning. Either part alone is fine."""
        normal = np.asarray(self.drag["face_normal"], float)
        delta = np.asarray(delta, float)
        out = float(np.dot(delta, normal))
        flat = delta - normal * out
        shape, idx = orig, fidx
        if abs(out) > 1e-9:
            shape = self._face_moved(orig, fidx, out, True, False)
            idx = self._face_like(shape, normal,
                                  np.asarray(self.drag["anchor"], float)
                                  + normal * out)
            if idx is None:
                raise g.GeometryError("Lost the face")
        if np.linalg.norm(flat) > 1e-9:
            shape = g.slide_face(shape, idx, tuple(flat))
        return shape

    @staticmethod
    def _face_like(shape, normal, near):
        """Index of the flat face of `shape` facing `normal` nearest to
        `near`, or None."""
        best_i, best = None, np.inf
        try:
            faces = g.faces_of(shape)
        except g.GeometryError:
            return None
        for i, f in enumerate(faces):
            try:
                fn = np.asarray(g.face_normal(f), float)
                c = np.asarray(g.centroid(f), float)
            except g.GeometryError:
                continue
            fn = fn / (np.linalg.norm(fn) or 1.0)
            if np.dot(fn, normal) < 0.9:
                continue
            score = float(np.linalg.norm(c - near))
            if score < best:
                best, best_i = score, i
        return best_i

    def _edge_dir(self, em):
        oid, eidx = em
        obj = self.vp.scene.get(oid)
        try:
            return g.edge_line(g.edges_of(obj.shape)[eidx])[1]
        except (g.GeometryError, IndexError, AttributeError):
            return (0.0, 0.0, 0.0)

    def _apply_cvs(self, at):
        """Put each held control point where `at` says it goes.

        Measured from the shape the drag began with every time, so what the
        curve looks like depends on the drag so far and not on how many mouse
        moves it took to get here: run the point out and back and the curve is
        the one you started with.
        """
        d = self.drag
        vp = self.vp
        for obj_id, idxs in d["cvs"].items():
            original = d["originals"].get(obj_id)
            obj = vp.scene.get(obj_id)
            if original is None or obj is None:
                continue
            surface = obj.kind == "surface"
            try:
                was = (g.surface_control_points(original)[0] if surface
                       else g.get_control_points(original))
                shape = original
                for i in idxs:
                    to = tuple(float(v) for v in at(np.asarray(was[i], float)))
                    shape = (g.move_surface_control_point(shape, i, to)
                             if surface
                             else g.move_control_point(shape, i, to))
                vp.scene.replace_shape(obj_id, shape)
            except (g.GeometryError, IndexError):
                pass

    def _apply_subd(self, at):
        """Each held cage vertex where `at` puts it, from the cage the drag
        began with (see _apply_cvs). The cage keeps its topology, so the
        new shape shares its subdivision with the old and only the points
        are worked out again."""
        d = self.drag
        for obj_id, idxs in d["subd"].items():
            original = d["originals"].get(obj_id)
            if original is None or self.vp.scene.get(obj_id) is None:
                continue
            V = original.vertices.copy()
            for i in idxs:
                V[i] = at(np.asarray(V[i], float))
            self.vp.scene.replace_shape(obj_id, original.with_vertices(V))

    def _apply_segments(self, at):
        """Put each held segment where `at` says, from the shape the drag
        began with every time (see _apply_cvs), and note where its middle
        went so the selection can find it again when the drag ends."""
        d = self.drag
        vp = self.vp
        for obj_id, idxs in d["segments"].items():
            original = d["originals"].get(obj_id)
            if original is None or vp.scene.get(obj_id) is None:
                continue
            try:
                edges = g.edges_of(original)
                mids = {i: at(np.asarray(g.centroid(edges[i]), float))
                        for i in idxs}
                vp.scene.replace_shape(
                    obj_id, g.transform_segments(original, idxs, at))
            except (g.GeometryError, IndexError):
                continue
            d["segment_mids"][obj_id] = mids

    def _apply(self, fn, matrix=None):
        """Every held object as `fn` makes it from the shape the drag began
        on. When `fn` is the 4x4 `matrix`, that goes with each new shape: a
        renderer holding the old one's mesh moves it rather than meshing
        each step of the drag again."""
        d = self.drag
        vp = self.vp
        for obj_id, original in d["originals"].items():
            if vp.scene.get(obj_id) is None:
                continue
            try:
                vp.scene.replace_shape(
                    obj_id, fn(original),
                    moved=None if matrix is None else (original, matrix))
            except g.GeometryError:
                pass

    def _extrude_by(self, axis, value):
        """Rebuild what the drag is growing, at the distance it stands at now.

        Back at nothing is back at nothing: whatever the drag made goes, so
        that pulling out and changing your mind leaves the drawing as it was
        rather than with a duplicate of the line lying on the line. That is
        also what makes a drag that ends at zero cost nothing to undo.
        """
        d, vp = self.drag, self.vp
        for k, s in enumerate(d["extrude"]):
            oid = d["made"].get(k, s["into"])
            if abs(value) < 1e-9:
                if s["into"] is None and oid is not None:
                    vp.scene.remove(oid)
                    d["made"].pop(k, None)
                elif s["into"] is not None:
                    vp.scene.replace_shape(oid, s["src"])
                continue
            try:
                grown = self._grown(s, axis, value)
            except g.GeometryError:
                continue                     # too far — keep the last good one
            if oid is None:
                d["made"][k] = vp.scene.add(grown, layer_id=s["layer"]).id
            elif vp.scene.get(oid) is not None:
                vp.scene.replace_shape(oid, grown)

    def _grown(self, source, axis, value):
        """One source at this distance, capped if it is a curve that closes.

        A closed curve that does not lie flat has no face to cap with, and it
        is still worth the open extrusion rather than nothing at all.
        """
        try:
            return g.extrude(source["src"], tuple(axis), value,
                             cap=source["cap"])
        except g.GeometryError:
            if not source["cap"]:
                raise
            return g.extrude(source["src"], tuple(axis), value, cap=False)

    def rebuilding_id(self):
        """The object a live drag is rebuilding, or None.

        A fillet, push/pull or multi-face drag calls replace_shape on
        every mouse move, so the picked edge or face indices refer to
        the shape the drag started from, not to whatever is on screen
        this frame. The viewport quiets that object's sub-object
        highlight until the drag settles; end_drag then drops or
        re-points the picks (_clear_filleted_edges, _resync_face).
        """
        d = self.drag
        if not d:
            return None
        for key in ("fillet", "pp", "multiface", "edge_move", "parts"):
            v = d.get(key)
            if v:
                return v[0]
        return None

    def end_drag(self):
        d = self.drag
        changed = d is not None and (
            float(np.linalg.norm(d["offset"])) > 1e-9
            or abs(float(d.get("turned", 0.0))) > 1e-9
            or bool(d.get("reshaped")))
        if d is not None and d.get("subd_before") and not changed:
            # an extrude let go where it began grew walls of no height:
            # put the cage back as it was, and the undo step with it
            for oid, shape in d["subd_before"].items():
                if self.vp.scene.get(oid) is not None:
                    self.vp.scene.replace_shape(oid, shape)
            self.vp.window_discard_checkpoint()
        if changed:
            if d.get("pp") and d.get("pp_planar", True):
                self._resync_face(d)         # curved offsets keep their index
            elif d.get("edge_move"):
                self._resync_edge(d)
            elif d.get("segments"):
                self._resync_segments(d)
            elif d.get("parts"):
                self._resync_parts(d)
            elif d.get("fillet"):
                self._clear_filleted_edges(d)
            elif d.get("made"):
                # You are holding what you just grew, not the line you grew it
                # from: the next thing anyone does is to the new surface.
                made = [i for i in d["made"].values()
                        if self.vp.scene.get(i) is not None]
                if made:
                    self.vp.selection.set(made)
        self.vp.selection.rebuilding = None
        self.drag = None

    def _clear_filleted_edges(self, d):
        """A committed fillet consumes the picked edges (their indices now
        point at unrelated edges of the rebuilt solid), so drop them from the
        sub-object selection rather than leave the handle on stale edges."""
        oid, idxs = d["fillet"]
        sel = self.vp.selection
        for i in idxs:
            if (oid, "edge", i) in sel.subobjects:
                sel.toggle_subobject(oid, "edge", i)

    def _resync_face(self, d):
        """push_pull rebuilds the solid, so the picked face index goes stale.
        Re-point the sub-object selection at the moved face on the new solid
        (nearest same-facing planar face to where it ended up) so repeated
        pulls keep working."""
        oid, old = d["pp"]
        obj = self.vp.scene.get(oid)
        if obj is None:
            return
        normal = np.asarray(d.get("face_normal") if d.get("face_normal")
                            is not None else d["axes"][2], float)
        if d.get("turned"):                  # tilted: it faces a new way now
            axis = d.get("tilt_axis")
            if axis is None:
                axis = d["axes"][d["handle"][1]]
            normal = _turned(normal, np.zeros(3), axis, float(d["turned"]))
        target = np.asarray(d["anchor"], float) + np.asarray(d["offset"], float)
        try:
            faces = g.faces_of(obj.shape)
        except g.GeometryError:
            return
        best_i, best_score = None, np.inf
        for i, f in enumerate(faces):
            try:
                fn = np.asarray(g.face_normal(f), float)
                c = np.asarray(g.centroid(f), float)
            except g.GeometryError:
                continue
            fn = fn / (np.linalg.norm(fn) or 1.0)
            if np.dot(fn, normal) < 0.9:        # same orientation only
                continue
            score = float(np.linalg.norm(c - target))
            if score < best_score:
                best_score, best_i = score, i
        if best_i is None or best_i == old:
            return
        sel = self.vp.selection
        if (oid, "face", old) in sel.subobjects:
            sel.toggle_subobject(oid, "face", old)
        if (oid, "face", best_i) not in sel.subobjects:
            sel.toggle_subobject(oid, "face", best_i)

    def _resync_parts(self, d):
        """Moving parts rebuilds the solid and renumbers its faces and
        edges, so find each held part again on the new solid: a face by
        facing the same way and lying nearest where the drag put it, an
        edge by running the same way likewise. One that cannot be found
        is let go of rather than left pointing at something else."""
        oid, fidx, eidx = d["parts"]
        obj = self.vp.scene.get(oid)
        orig = d["originals"].get(oid)
        if obj is None or orig is None:
            return
        delta = np.asarray(d.get("offset", np.zeros(3)), float)
        sel = self.vp.selection
        held = [e for e in sel.subobjects if e[0] != oid]
        try:
            was_f, now_f = g.faces_of(orig), g.faces_of(obj.shape)
            was_e, now_e = g.edges_of(orig), g.edges_of(obj.shape)
            for i in fidx:
                n = np.asarray(g.face_normal(was_f[i]), float)
                want = np.asarray(g.centroid(was_f[i]), float) + delta
                best, score = None, np.inf
                for j, f in enumerate(now_f):
                    if np.dot(np.asarray(g.face_normal(f), float), n) < 0.9:
                        continue
                    dist = np.linalg.norm(np.asarray(g.centroid(f)) - want)
                    if dist < score:
                        best, score = j, dist
                if best is not None:
                    held.append((oid, "face", best))
            for i in eidx:
                _, e_dir = g.edge_line(was_e[i])
                want = np.asarray(g.centroid(was_e[i]), float) + delta
                best, score = None, np.inf
                for j, e in enumerate(now_e):
                    try:
                        _, d2 = g.edge_line(e)
                    except g.GeometryError:
                        continue
                    if abs(np.dot(np.asarray(d2), np.asarray(e_dir))) < 0.99:
                        continue
                    dist = np.linalg.norm(np.asarray(g.centroid(e)) - want)
                    if dist < score:
                        best, score = j, dist
                if best is not None:
                    held.append((oid, "edge", best))
        except g.GeometryError:
            pass
        sel.set_subobjects(held)

    def _resync_segments(self, d):
        """The curve was put back together, so a held segment's index may
        point at a different segment now: hold the one whose middle is
        where the drag left it."""
        sel = self.vp.selection
        for oid, mids in d["segment_mids"].items():
            obj = self.vp.scene.get(oid)
            if obj is None:
                continue
            try:
                edges = g.edges_of(obj.shape)
                centres = [np.asarray(g.centroid(e), float) for e in edges]
            except g.GeometryError:
                continue
            for old, want in mids.items():
                best = int(np.argmin([np.linalg.norm(c - want)
                                      for c in centres]))
                if best == old:
                    continue
                if (oid, "edge", old) in sel.subobjects:
                    sel.toggle_subobject(oid, "edge", old)
                if (oid, "edge", best) not in sel.subobjects:
                    sel.toggle_subobject(oid, "edge", best)

    def _resync_edge(self, d):
        """Moving an edge rebuilds the solid and the picked index goes
        stale, so find the edge again: the straight one running the same
        way, nearest to where the drag put it."""
        oid, old = d["edge_move"]
        obj = self.vp.scene.get(oid)
        if obj is None:
            return
        want = np.asarray(d["anchor"], float) + np.asarray(d["offset"], float)
        along = np.asarray(d["edge_dir"], float)
        try:
            edges = g.edges_of(obj.shape)
        except g.GeometryError:
            return
        best_i, best_score = None, np.inf
        for i, e in enumerate(edges):
            try:
                mid, direction = g.edge_line(e)
            except g.GeometryError:
                continue
            if abs(float(np.dot(direction, along))) < 0.999:
                continue
            score = float(np.linalg.norm(np.asarray(mid) - want))
            if score < best_score:
                best_score, best_i = score, i
        if best_i is None or best_i == old:
            return
        sel = self.vp.selection
        if (oid, "edge", old) in sel.subobjects:
            sel.toggle_subobject(oid, "edge", old)
        if (oid, "edge", best_i) not in sel.subobjects:
            sel.toggle_subobject(oid, "edge", best_i)

    def cancel_drag(self):
        d = self.drag
        if d is None:
            return
        vp = self.vp
        for obj_id in (d.get("made") or {}).values():
            vp.scene.remove(obj_id)          # nothing grew, so nothing stays
        for obj_id, original in d["originals"].items():
            if vp.scene.get(obj_id) is not None:
                vp.scene.replace_shape(obj_id, original)
        self.vp.window_discard_checkpoint()
        self.vp.selection.rebuilding = None
        self.drag = None


def _frame(axis):
    """Two unit vectors square to `axis` and to each other."""
    axis = np.asarray(axis, float)
    ref = (np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9
           else np.array([0.0, 1.0, 0.0]))
    u = np.cross(axis, ref)
    u = u / (np.linalg.norm(u) or 1.0)
    return u, np.cross(axis, u)


def _seg_dist(p, a, b) -> float:
    ab = b - a
    denom = float(np.dot(ab, ab))
    if denom < 1e-12:
        return float(np.linalg.norm(p - a))
    t = float(np.clip(np.dot(p - a, ab) / denom, 0, 1))
    return float(np.linalg.norm(p - (a + ab * t)))


def _in_poly(p, poly) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if ((a[1] > p[1]) != (b[1] > p[1])):
            x = a[0] + (p[1] - a[1]) / (b[1] - a[1]) * (b[0] - a[0])
            if p[0] < x:
                inside = not inside
    return inside
