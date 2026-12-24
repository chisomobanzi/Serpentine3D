"""Paper-space rendering and interaction, hosted by the Viewport.

Paper coordinates are millimetres, origin at the sheet's bottom-left.
The layout "camera" is a pan (mm) + zoom (pixels per mm).
"""

from __future__ import annotations

import math

import numpy as np
from OpenGL import GL
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (QColor, QFont, QPainter, QPainterPath, QPen,
                           QPolygonF)

from ..core import hlr, linetype
from ..core.layers import screen_width_for
from ..utils.math3d import look_at, ortho, perspective
from . import section_caps as _caps
from . import theme

PAPER_COLOR = (0.94, 0.94, 0.92, 1.0)
PAPER_SHADOW = (0.05, 0.05, 0.06, 0.5)
MARGIN_COLOR = (0.55, 0.55, 0.58, 0.8)
BORDER_COLOR = (0.25, 0.28, 0.32, 1.0)
BORDER_ACTIVE = (0.85, 0.64, 0.25, 1.0)
LINE_VISIBLE = (0.10, 0.10, 0.12, 1.0)
LINE_HIDDEN = (0.45, 0.45, 0.5, 1.0)
HATCH_INK = (0.25, 0.27, 0.32, 1.0)       # a cut's hatch lines, in ink
CUT_OUTLINE = (0.05, 0.05, 0.07, 1.0)     # the line round a cut face, in ink
DIM_COLOR = (0.20, 0.30, 0.55, 1.0)
POINT_MARK_PX = 4.0                     # half a point's cross, on screen
ZOOM_PAD = 1.05                         # air around what a zoom was asked for
# The modes that draw the model itself rather than a hidden-line pass over
# it. Named, because anything that wants what the hidden-line pass worked
# out has to skip the same details, or it makes the pass happen anyway.
MODES_3D = ("wireframe", "shaded", "ghosted")


# How far a locked sheet item's ink goes towards the paper, on screen only,
# as a locked object in the model goes grey: it is there, but not for picking.
LOCKED_FADE = 0.6


def _faded(color) -> tuple:
    """`color` faded towards the paper, for a locked sheet item."""
    return (*(c + (p - c) * LOCKED_FADE
              for c, p in zip(color[:3], PAPER_COLOR)), color[3])


def _cut_ink(color) -> tuple:
    """The (r, g, b, a) a cut line draws in on screen: its section's
    colour, or with none the ink a cut has always been outlined in."""
    return CUT_OUTLINE if color is None else (*color[:3], 1.0)


def point_marks(points, size: float) -> np.ndarray:
    """A cross for each point, as (M, 2, 3) segments in the points' own units.

    Squared to the page rather than drawn as an x, so it reads as a crosshair
    over the place it marks and not as a mark of its own.
    """
    segs = []
    for p in points:
        x, y, z = float(p[0]), float(p[1]), float(p[2])
        segs.append([[x - size, y, z], [x + size, y, z]])
        segs.append([[x, y - size, z], [x, y + size, z]])
    return np.asarray(segs, float).reshape(-1, 2, 3)


def sheet_line_width(print_mm: float, default: float) -> float:
    """The pixels a line on a sheet is drawn with: its print width the way
    a layer's is on screen, or `default` for one left to the printer."""
    return screen_width_for(print_mm) if print_mm > 0 else default


def hlr_visible_segments(by_obj, to_paper, is_picked,
                         picked_ink=None) -> list:
    """A detail's visible line work as (ink, segments), in the order to draw.

    `by_obj` is what the hidden-line pass carried out: one (object id,
    linetype name, polylines) for each object it drew. Grouping the polylines
    by the ink they take rather than by the object they came from keeps the
    drawing to two uploads however many objects are in it, and the picked ink
    comes last, so where a picked object shares an edge with one that is not,
    what you see is that it is picked.

    A linetype is dashed here rather than by the line renderer, so it dashes
    the same on screen as it does on paper — and a picked object keeps its
    dashes, since going gold says it is picked and not that it is solid.
    """
    from ..core import linetype as _lt

    plain, gold = [], []
    for oid, name, polys in by_obj:
        pattern = _lt.pattern_for(name)
        into = gold if oid is not None and is_picked(oid) else plain
        for poly in polys:
            p = to_paper(poly[:, :2])
            if len(p) < 2:
                continue
            if pattern:
                pairs = _lt.dash_polyline(p, pattern)
                if len(pairs):
                    into.append(np.asarray(pairs, np.float32))
            else:
                into.append(np.stack([p[:-1], p[1:]], axis=1))
    out = []
    for segs, ink in ((plain, LINE_VISIBLE),
                      (gold, picked_ink or (*theme.SELECTION_COLOR, 1.0))):
        if segs:
            out.append((ink, np.concatenate(segs).astype(np.float32)))
    return out


def detail_direction(detail) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(view_dir_towards_viewer, right, up) for a detail camera."""
    ce = math.cos(detail.elevation)
    d = np.array([ce * math.cos(detail.azimuth),
                  ce * math.sin(detail.azimuth),
                  math.sin(detail.elevation)])
    z_up = np.array([0.0, 0.0, 1.0])
    cross = np.cross(-d, z_up)
    if np.linalg.norm(cross) < 1e-6:
        right = np.array([-math.sin(detail.azimuth),
                          math.cos(detail.azimuth), 0.0])
    else:
        right = cross / np.linalg.norm(cross)
    up = np.cross(right, -d)
    return d, right, up


def detail_plane(detail):
    """The construction plane a detail looks at.

    Its picks already land on this plane — they are unprojected out of the same
    basis — so drawing on it throws nothing away.
    """
    from ..core.cplane import CPlane
    from ..core.layout import detail_basis
    d, right, _up = detail_basis(detail)
    return CPlane(origin=detail.target, normal=d, xdir=right, name="Detail")


class PaperEye:
    """The page seen as a camera: paper millimetres on the plane z = 0,
    looked at straight down. What smart guides need to work on bare paper,
    where the sheet's snap index can project but has no line of sight."""

    projection = "parallel"

    def __init__(self, layout_view):
        self.lv = layout_view

    def project(self, points, width: int, height: int,
                clipped: bool = True) -> np.ndarray:
        arr = np.asarray(points, float).reshape(-1, 3)
        ppm = self.lv.px_per_mm
        out = np.ones((len(arr), 3))
        out[:, 0] = width / 2 + (arr[:, 0] - self.lv.pan[0]) * ppm
        out[:, 1] = height / 2 - (arr[:, 1] - self.lv.pan[1]) * ppm
        return out

    def ray_through(self, px: float, py: float, width: int,
                    height: int) -> tuple[np.ndarray, np.ndarray]:
        x, y = self.lv.screen_to_paper(px, py)
        return np.array([x, y, 10.0]), np.array([0.0, 0.0, -1.0])

    def right_up(self) -> tuple[np.ndarray, np.ndarray]:
        return np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0])


class DetailEye:
    """A detail seen as a camera, so the model can be reached through it.

    Snapping and picking both ask a camera the same two questions — where does
    this model point land on screen, and what does this pixel look along — and
    measure the answers in viewport pixels. Through a detail the projection is
    two steps, the model onto the paper and the paper onto the screen, and it
    has to be the same two steps a pick runs backwards or a snap would not sit
    under the cursor that found it.
    """

    projection = "parallel"          # a detail is an orthographic window

    def __init__(self, layout_view, detail):
        self.lv = layout_view
        self.detail = detail

    def _eye_distance(self) -> float:
        """How far back the viewer stands, as the drawing puts it."""
        det = self.detail
        return (max(det.w, det.h) * det.scale_denom * 4 + 1000) * 0.5

    def project(self, points, width: int, height: int,
                clipped: bool = True) -> np.ndarray:
        """Model points -> (N, 3) of screen x, screen y, depth from the eye.

        `clipped` off asks where a point would appear if the frame did not cut
        it off, which is what the gumball wants: it is drawn over the drawing
        rather than in it, and a handle you cannot reach because the object
        nearly fills the window is no handle.
        """
        from ..core.layout import detail_basis
        det = self.detail
        arr = np.asarray(points, float).reshape(-1, 3)
        d, right, up = detail_basis(det)
        rel = arr - np.asarray(det.target, float)
        u = (rel @ right) / det.scale_denom
        v = (rel @ up) / det.scale_denom
        out = np.empty((len(arr), 3))
        ppm = self.lv.px_per_mm     # the paper transform, one call for all
        out[:, 0] = width / 2 + (det.x + det.w / 2 + u - self.lv.pan[0]) * ppm
        out[:, 1] = height / 2 - (det.y + det.h / 2 + v - self.lv.pan[1]) * ppm
        out[:, 2] = self._eye_distance() - rel @ d
        # A detail clips what it shows to its own rectangle, so a point
        # outside it is not under the cursor however close the paper says it
        # came. Behind the eye is how everything here says "not pickable".
        if clipped:
            outside = (np.abs(u) > det.w / 2) | (np.abs(v) > det.h / 2)
            out[outside, 2] = -1.0
        return out

    def ray_through(self, px: float, py: float, width: int,
                    height: int) -> tuple[np.ndarray, np.ndarray]:
        """Line of sight through a pixel: (origin behind the model, view dir).

        Parallel, so every pixel looks the same way and only the origin moves —
        set back far enough that everything the detail draws is in front of it,
        the way a camera at a distance is.
        """
        from ..core.layout import detail_basis, detail_unproject
        d, _right, _up = detail_basis(self.detail)
        paper = self.lv.screen_to_paper(px, py)
        on_plane = np.asarray(detail_unproject(self.detail, *paper), float)
        return on_plane + d * self._eye_distance(), -d

    def right_up(self) -> tuple[np.ndarray, np.ndarray]:
        from ..core.layout import detail_basis
        _d, right, up = detail_basis(self.detail)
        return right, up

    def to_paper(self, points) -> np.ndarray:
        """Model points as the paper millimetres they are drawn at.

        The first of the two steps `project` takes, on its own: anything drawn
        on a sheet in the model's own coordinates has to be brought out onto
        the paper before the sheet's own transform can put it on screen.
        """
        from ..core.layout import detail_project
        arr = np.asarray(points, float).reshape(-1, 3)
        out = np.zeros_like(arr)
        for i, p in enumerate(arr):
            out[i, :2] = detail_project(self.detail, p)
        return out


class LayoutView:
    def __init__(self, viewport):
        self.vp = viewport
        self.pan = np.array([0.0, 0.0])      # paper mm at viewport centre
        self.px_per_mm = 2.0
        self.entered_detail: str | None = None
        self.ghost_detail = None                 # detail a command is sizing
        self._ghost_note = None
        self._ghost_hatch = None                 # hatch a command is placing
        self._ghost_picture = None
        self.selected: list = []                 # [(kind, obj)] on this sheet
        self.corners: list = []                  # [(detail, index)] grips
        self.box: tuple | None = None            # live band, screen px
        self._box_add = False
        self._drag: tuple | None = None          # (mode, corners, picks)
        self._press_hit: tuple | None = None
        self._press_corner: tuple | None = None
        self._drag_last: tuple | None = None
        self._drag_moved = False
        self._drag_checkpoint: str | None = None
        self._fitted_for: str | None = None
        self._hlr_cache: dict = {}
        from .paper_gumball import PaperGumball
        # A sheet's own handles. The model window's gumball holds model
        # objects, including the ones seen through a detail; this one holds
        # the paper itself, which is a different thing to take hold of.
        self.gumball = PaperGumball(self)

    # ------------------------------------------------------------ transforms

    @property
    def layout(self):
        for lay in self.vp.scene.layouts:
            if lay.id == self.vp.space:
                return lay
        return None

    def fit(self):
        lay = self.layout
        if lay is None:
            return
        w, h = self.vp.width(), self.vp.height()
        self.px_per_mm = min(w / (lay.paper_w * 1.15),
                             h / (lay.paper_h * 1.15))
        self.pan = np.array([lay.paper_w / 2, lay.paper_h / 2])

    def paper_to_screen(self, x: float, y: float) -> tuple[float, float]:
        w, h = self.vp.width(), self.vp.height()
        sx = w / 2 + (x - self.pan[0]) * self.px_per_mm
        sy = h / 2 - (y - self.pan[1]) * self.px_per_mm
        return sx, sy

    def screen_to_paper(self, sx: float, sy: float) -> tuple[float, float]:
        w, h = self.vp.width(), self.vp.height()
        x = (sx - w / 2) / self.px_per_mm + self.pan[0]
        y = -(sy - h / 2) / self.px_per_mm + self.pan[1]
        return x, y

    def note_snap(self, sx: float, sy: float, snaps,
                  radius_px: float = 12.0):
        """Shared paper snap query (name retained for existing callers)."""
        return self._snaps().pick(sx, sy, snaps, radius_px)

    def _snaps(self):
        if not hasattr(self, "_paper_snaps"):
            from .paper_snaps import PaperSnaps
            self._paper_snaps = PaperSnaps(self)
        return self._paper_snaps

    def _paper_mvp(self) -> np.ndarray:
        """Ortho MVP mapping paper mm -> clip space."""
        w, h = self.vp.width(), self.vp.height()
        half_w = w / 2 / self.px_per_mm
        half_h = h / 2 / self.px_per_mm
        # float32 on purpose: paper coordinates are small, and _set_mvp
        # hands this straight to the GPU.
        return ortho(self.pan[0] - half_w, self.pan[0] + half_w,
                     self.pan[1] - half_h, self.pan[1] + half_h,
                     -10, 10).astype(np.float32)

    # -------------------------------------------------------------- zooming

    def zoom_paper(self, x0: float, y0: float, x1: float, y1: float):
        """Frame that rectangle of paper, in millimetres."""
        w, h = self.vp.width(), self.vp.height()
        rw = max(abs(x1 - x0), 1e-3)
        rh = max(abs(y1 - y0), 1e-3)
        self.px_per_mm = float(np.clip(min(w / (rw * ZOOM_PAD),
                                           h / (rh * ZOOM_PAD)), 0.05, 100))
        self.pan = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
        lay = self.layout
        if lay is not None and self.vp.isVisible():
            # Count the sheet as fitted, or the first paint after switching to
            # it would fit it over the top of this and the zoom would never be
            # seen at all.
            #
            # Only once the view is on screen, though. A pane built a moment
            # ago still reports the size it was constructed at, and an extra
            # viewport opened straight onto a sheet zooms before the window
            # has decided how big it is — a fit worked out from that size is
            # wrong by however much the layout is about to change it, and the
            # first paint is the one that knows better.
            self._fitted_for = lay.id
        self.vp.update()

    def sheet_bounds(self) -> tuple | None:
        """The page, and everything on it.

        The page alone is nearly always the same answer. It is not when a
        border has been dragged off the edge, and that is exactly the case
        where a way back to it is wanted — a zoom that cannot show you the
        thing you have lost is no way back.
        """
        lay = self.layout
        if lay is None:
            return None
        from ..core.layout import sheet_item_bounds
        box = [0.0, 0.0, float(lay.paper_w), float(lay.paper_h)]
        for kind, pool in self._pools(lay).items():
            for obj in pool:
                x0, y0, x1, y1 = sheet_item_bounds(
                    kind, obj, self.vp.scene)
                box = [min(box[0], x0), min(box[1], y0),
                       max(box[2], x1), max(box[3], y1)]
        return tuple(box)

    def zoom_extents(self) -> bool:
        """Show all of whatever is showing: the page, or a detail's model."""
        det = self._entered()
        if det is not None:
            lo, hi = self.vp.scene.bbox()
            self._zoom_detail_box(det, lo, hi)
            return True
        bounds = self.sheet_bounds()
        if bounds is None:
            return False
        self.zoom_paper(*bounds)
        return True

    def zoom_selected(self) -> bool:
        """Frame what is picked. False when nothing is.

        Which selection that means is the question `sheet_view` answers for
        every other command: the sheet's own items on bare paper, the model
        objects inside a detail.
        """
        det = self._entered()
        if det is not None:
            box = self.vp.selected_bbox()
            if box is None:
                return False
            self._zoom_detail_box(det, *box)
            return True
        self._prune()
        if not self.selected:
            return False
        from ..core.layout import sheet_item_bounds
        boxes = [sheet_item_bounds(k, o, self.vp.scene)
                 for k, o in self.selected]
        self.zoom_paper(min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes))
        return True

    def zoom_window(self, p1, p2) -> bool:
        """Frame the window two picked points span.

        On bare paper they are paper points, because that is the only thing a
        point there can be; inside a detail they are model points, for the
        same reason in reverse.
        """
        det = self._entered()
        if det is not None:
            from ..core.layout import detail_project
            ax, ay = detail_project(det, p1)
            bx, by = detail_project(det, p2)
            self._zoom_detail_rect(det, ax, ay, bx, by)
            return True
        self.zoom_paper(p1[0], p1[1], p2[0], p2[1])
        return True

    def zoom_steps(self, steps: float) -> bool:
        """Zoom about the middle of the view by the wheel's own amount.

        Through `wheel`, so that typing `zoom In` and rolling the wheel are
        one behaviour and not two that have to agree.
        """
        ok = self.wheel(steps, self.vp.width() / 2, self.vp.height() / 2)
        self.vp.update()
        return ok

    def view_target(self):
        """The detail a named view turns: the one you are inside, else the
        one detail picked on the sheet, else None.

        The sheet itself has no camera, and the pane's model camera is out
        of sight behind it, so there is nothing else for Top or Perspective
        to mean here (#131). Two picked details are not a choice between
        them, as in Properties.
        """
        det = self._entered()
        if det is not None:
            return det
        self._prune()
        picked = [o for k, o in self.selected if k == "detail"]
        return picked[0] if len(self.selected) == len(picked) == 1 else None

    def go_to_view(self, name: str) -> str:
        """Turn `view_target` to a named view, one undo step as in
        Properties, and say what happened for the command line."""
        from ..core.layout import detail_aimed_at
        det = self.view_target()
        label = name.capitalize()
        if det is None:
            return "Double-click a detail, or pick one, to turn its view."
        if det.locked:
            return ("The detail is locked, so its view stays. "
                    "Run detaillock to unlock it.")
        fields = detail_aimed_at(det, name, self.vp.scene.bbox())
        if fields:
            self.vp.window_checkpoint("detail view")
            for key, value in fields.items():
                setattr(det, key, value)
            self.vp.scene.notify("layouts")
        return f"{label} view in the detail."

    def _zoom_detail_rect(self, det, x0: float, y0: float,
                          x1: float, y1: float) -> bool:
        """Aim and scale a detail so that piece of its paper fills the frame.

        Millimetres at the scale the detail is at now, which is what comes
        back from projecting model points through it.
        """
        if det.locked:
            return False
        from ..core.layout import detail_unproject
        # Re-aimed before it is re-scaled: unprojecting reads the scale, so a
        # target worked out at the new one would name a different point.
        det.target = detail_unproject(det, (x0 + x1) / 2, (y0 + y1) / 2)
        grow = max(abs(x1 - x0) / det.w, abs(y1 - y0) / det.h)
        if grow > 1e-9:            # a point has no size to fill a frame with
            det.scale_denom = max(det.scale_denom * grow * ZOOM_PAD, 1e-6)
        self._hlr_cache.pop(det.id, None)
        self.vp.scene.notify("layouts")
        self.vp.update()
        return True

    def _zoom_detail_box(self, det, lo, hi) -> bool:
        """Frame a model bounding box inside a detail.

        All eight corners, since a detail looking at an angle turns the box
        on the page and the near corners are not the wide ones.
        """
        from ..core.layout import detail_project
        pts = [detail_project(det, (x, y, z))
               for x in (lo[0], hi[0]) for y in (lo[1], hi[1])
               for z in (lo[2], hi[2])]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return self._zoom_detail_rect(det, min(xs), min(ys),
                                      max(xs), max(ys))

    # ------------------------------------------------------------- painting

    def paint(self):
        lay = self.layout
        if lay is None:
            return
        if self._fitted_for != lay.id:
            self.fit()
            self._fitted_for = lay.id
        vp = self.vp
        mvp = self._paper_mvp()

        # paper sheet + shadow
        self._fill_rect(mvp, 3, -3, lay.paper_w, lay.paper_h, PAPER_SHADOW)
        self._fill_rect(mvp, 0, 0, lay.paper_w, lay.paper_h, PAPER_COLOR)
        m = lay.margin
        self._stroke_rect(mvp, m, m, lay.paper_w - 2 * m,
                          lay.paper_h - 2 * m, MARGIN_COLOR, dashed=True)

        for detail in lay.details:
            self._paint_detail(lay, detail, mvp)
        self._paint_ghost_detail(mvp)

        self._paint_pictures(lay, mvp)

        # after the details: a border or a bubble drawn over a view is meant
        # to be seen, the same way the annotations on top of it are
        self._paint_objects(lay, mvp)

    def _paint_pictures(self, lay, mvp):
        """Embedded pictures that belong to the sheet, including its ghost."""
        from ..core.picture import PictureShape
        pictures = [obj.shape for obj in lay.objects
                    if isinstance(obj.shape, PictureShape)]
        if self._ghost_picture is not None:
            pictures.append(self._ghost_picture)
        if pictures:
            GL.glDisable(GL.GL_DEPTH_TEST)
            self.vp._draw_pictures(pictures, mvp)
            GL.glEnable(GL.GL_DEPTH_TEST)

    def _object_ink(self, obj) -> tuple:
        """What colour to draw paper geometry in, picked or not.

        Picked geometry goes gold, the way it does in the model, rather than
        getting a dashed box like the annotations: two lines that overlap share
        a box, and the whole point of picking one is knowing which you have.
        """
        if any(k == "object" and o is obj for k, o in self.selected):
            return (*theme.SELECTION_COLOR, 1.0)
        ink = (*obj.color, 1.0) if obj.color else LINE_VISIBLE
        return _faded(ink) if obj.item_locked else ink

    def _point_mark_size(self) -> float:
        """Half the width of a point's cross, in paper millimetres.

        Fixed on screen rather than on the paper: a point mark says where
        something is and has no size of its own, so zooming into the page must
        not grow it into a plus sign the size of the drawing.
        """
        return POINT_MARK_PX / max(self.px_per_mm, 1e-6)

    def _paint_objects(self, lay, mvp):
        """Geometry drawn on the paper itself, in millimetres."""
        mark = self._point_mark_size()
        for obj in lay.objects:
            pattern = linetype.pattern_for(obj.linetype)
            segs = []
            for pts in obj.polylines:
                if pattern:
                    segs += [np.stack(pair) for pair
                             in linetype.dash_polyline(pts, pattern)]
                else:
                    segs.append(np.stack([pts[:-1], pts[1:]], axis=1))
            color = self._object_ink(obj)
            if segs:
                # a lineweight is millimetres on the printed sheet, so it scales
                # with the zoom; floored at a pixel, because 0.25mm on a whole
                # page is a quarter of one and a border you cannot see is worse
                # than a border a shade too heavy
                width = max(1.0, obj.lineweight * self.px_per_mm)
                self._draw_segs(mvp, np.concatenate(
                    [s.reshape(-1, 2, 3) for s in segs]), color, width)
            # a point object has no edges, so nothing above draws it: it is a
            # cross of its own, at the weight a mark takes rather than the
            # object's lineweight, which is about ink and this is not ink
            marks = point_marks(obj.points, mark)
            if len(marks):
                self._draw_segs(mvp, marks, color, 1.6)

    def _paint_detail_body(self, detail, paper_mvp):
        """The view inside a detail's rectangle, however it is drawn."""
        if detail.display_mode in MODES_3D:
            self._paint_detail_3d(detail, detail.display_mode)
        else:
            self._paint_detail_hlr(detail, paper_mvp)

    def set_ghost_detail(self, detail):
        """The detail a running command is still sizing, or None.

        A detail's hidden lines are cached under its id like any other's, so a
        ghost that never got placed would leave the whole model's linework
        behind it — that goes when the ghost does.
        """
        old = self.ghost_detail
        if old is detail:
            return
        if old is not None:
            lay = self.layout
            if lay is None or not any(d is old for d in lay.details):
                self._hlr_cache.pop(old.id, None)
        self.ghost_detail = detail
        self.vp.update()

    def _paint_ghost_detail(self, paper_mvp):
        """The detail a command is still drawing, so the frame is not a guess.

        Gold and dashed: nothing on the sheet is gold until it is real.
        """
        detail = self.ghost_detail
        if detail is None or detail.w < 1 or detail.h < 1:
            return
        self._paint_detail_body(detail, paper_mvp)
        self._stroke_rect(paper_mvp, detail.x, detail.y, detail.w, detail.h,
                          (*theme.SELECTION_COLOR, 1.0), dashed=True,
                          width=1.6)

    def _paint_detail(self, lay, detail, paper_mvp):
        self._paint_detail_body(detail, paper_mvp)
        entered = detail.id == self.entered_detail
        if detail.show_border or entered:
            color = BORDER_ACTIVE if entered else BORDER_COLOR
            if detail.item_locked and not entered:
                color = _faded(color)
            self._stroke_rect(paper_mvp, detail.x, detail.y, detail.w,
                              detail.h, color, width=2.2 if entered else 1.2)

    def detail_matrices(self, detail, px_w: float,
                        px_h: float) -> tuple[np.ndarray, np.ndarray]:
        d, right, up = detail_direction(detail)
        target = np.asarray(detail.target, float)
        if detail.perspective:
            eye = target + d * detail.perspective_distance
            proj = perspective(45.0, px_w / max(px_h, 1),
                               detail.perspective_distance * 0.001,
                               detail.perspective_distance * 100 + 1000)
        else:
            span = max(detail.w, detail.h) * detail.scale_denom * 4 + 1000
            eye = target + d * span * 0.5
            half_w = detail.w / 2 * detail.scale_denom
            half_h = detail.h / 2 * detail.scale_denom
            proj = ortho(-half_w, half_w, -half_h, half_h, 0.01, span * 2)
        view = look_at(eye, target, up)
        return proj, view

    def _paint_detail_3d(self, detail, mode):
        vp = self.vp
        ratio = vp.devicePixelRatioF()
        x0, y0 = self.paper_to_screen(detail.x, detail.y)
        x1, y1 = self.paper_to_screen(detail.x + detail.w,
                                      detail.y + detail.h)
        px = int(min(x0, x1) * ratio)
        py = int((vp.height() - max(y0, y1)) * ratio)
        pw = max(int(abs(x1 - x0) * ratio), 1)
        ph = max(int(abs(y0 - y1) * ratio), 1)
        GL.glEnable(GL.GL_SCISSOR_TEST)
        GL.glScissor(px, py, pw, ph)
        GL.glViewport(px, py, pw, ph)
        GL.glClearColor(0.98, 0.98, 0.97, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
        proj, view = self.detail_matrices(detail, pw, ph)
        mvp64 = proj @ view
        with vp._into_detail(pw / ratio, ph / ratio, ratio,
                             None if detail.perspective
                             else detail.scale_denom,
                             self.px_per_mm, detail.id):
            vp._draw_objects(mvp64, view, mode_override=mode,
                             light_background=True,
                             hidden_layers=detail.hidden_layers,
                             hidden_objects=detail.hidden_objects)
        GL.glDisable(GL.GL_SCISSOR_TEST)
        GL.glViewport(0, 0, int(vp.width() * ratio),
                      int(vp.height() * ratio))

    def _detail_hlr(self, detail) -> dict:
        vp = self.vp
        # The clipping planes that cut this detail, which a layer's
        # visibility can change without the scene's revision moving.
        clips = tuple(f for f in vp._clip_frames(detail.id) if f[2])
        key = (vp.scene.revision, round(detail.azimuth, 6),
               round(detail.elevation, 6), tuple(detail.target),
               detail.perspective, detail.section_offset,
               tuple(detail.hidden_layers), tuple(detail.hidden_objects),
               vp.scene.showing_only, clips)
        cached = self._hlr_cache.get(detail.id)
        if cached is not None and cached[0] == key:
            return cached[1]
        d, right, up = detail_direction(detail)
        from ..core.mesh import MeshShape
        from ..core.pointcloud import PointCloudShape
        left_out = detail.left_out(vp.scene)
        # A clipping plane is not drawn on a sheet, only what it cut.
        objs = [o for o in vp.scene.visible_objects()
                if not isinstance(o.shape, (MeshShape, PointCloudShape))
                and o.id not in left_out and not o.clip_plane]
        # A hatch is drawn by the sheet itself, in its colour and on its
        # background, under the linework (#91): a hidden-line pass has one
        # ink and no fills. Editable text is filled the same way, but over
        # the linework, on its background when it has one, which hides what
        # lies behind the lettering as it does on screen.
        from ..core.hatch import HatchShape
        from ..core.text_object import TextShape
        hatch_objs = [o for o in objs if isinstance(o.shape, HatchShape)]
        text_objs = [o for o in objs if isinstance(o.shape, TextShape)
                     and o.shape.fill() is not None]
        objs = [o for o in objs
                if o not in hatch_objs and o not in text_objs]
        hatches = [_flat_hatch(o, detail.target, right, up)
                   for o in hatch_objs]
        texts = []
        for o in text_objs:
            if o.shape.background:
                texts.append(_flat_background(o, detail.target, right, up))
            texts.append(_flat_hatch(o, detail.target, right, up))
        axes = np.stack([np.asarray(right, float), np.asarray(up, float)], 1)
        text_frames = {
            o.id: (o.shape.frame_box() - np.asarray(detail.target,
                                                    float)) @ axes
            for o in text_objs}
        # a Sub-D is drawn by its NURBS, cached on it
        from ..core.geometry import hidden_line_form
        forms = [(o, hidden_line_form(o.shape)) for o in objs]
        objs = [o for o, s in forms if s is not None]
        shapes = [s for _o, s in forms if s is not None]
        layer_types = vp._layer_linetypes()                 # once, not per object
        lts = [vp._effective_linetype(o, layer_types)
               for o in objs]                               # aligned to shapes
        pws = [vp.scene.print_width_of(o) for o in objs]    # plot pen, aligned

        cut_regions = []
        cut_by_obj = []
        target = np.asarray(detail.target, float)
        sectioned = (bool(shapes) and detail.section_offset is not None
                     and not detail.perspective)

        def owned(owners, regions):
            # What each cut face is made of, carried out beside it: a cut
            # is filled with the material of the thing it went through,
            # and this is the only place that still knows which that was.
            cut_regions.extend(regions)
            cut_by_obj.extend((objs[i].id, vp.scene.hatch_of(objs[i]), region)
                              for i, region in zip(owners, regions))

        planes = _caps.cap_planes(clips) if shapes else []
        if planes:
            # The planes first, the way the GPU cuts every other view
            # (#94); a section of the detail's own then cuts what they
            # left, and their cut faces stop where it starts.
            also = []
            if sectioned:
                at = target + d * float(detail.section_offset)
                also.append(_half_space(at, d, right, up, _reach(shapes, at)))
            shapes, regions, owners = _clip_cut(
                shapes, [not o.clip_plane for o in objs], planes, target,
                right, up, also)
            owned(owners, regions)
        if sectioned:
            shapes, regions, owners = _section_cut(
                shapes, target, d, right, up,
                detail.section_offset)   # shapes 1:1 with input, keeps order
            owned(owners, regions)

        if not shapes:
            data = {"visible": [], "hidden": [], "cut": cut_regions,
                    "cut_by_obj": cut_by_obj, "hatches": hatches,
                    "texts": texts, "text_frames": text_frames,
                    "visible_lt": [], "visible_by_obj": [], "visible_groups": []}
            self._hlr_cache[detail.id] = (key, data)
            return data

        # One HLR pass over everything (correct occlusion), visible edges split
        # per shape so each object keeps its own linetype even when hidden by
        # a solid in front of it.
        res = hlr.hlr_project_safe(shapes, origin=detail.target,
                                   view_dir=d, x_dir=right)
        by_shape = res.get("visible_by_shape") or []
        by_obj = []                 # (object id, linetype name, polylines)
        entries = []                # (print width mm, linetype name, polylines)
        if by_shape:
            for i, obj in enumerate(objs):
                name = lts[i] if i < len(lts) else "Continuous"
                polys = hlr.edges_to_polylines(
                    by_shape[i] if i < len(by_shape) else [])
                by_obj.append((obj.id, name, polys))
                entries.append((pws[i] if i < len(pws) else 0.0, name, polys))
        else:                                   # older worker: no split
            # Nothing to say which object any of it came from, so it belongs to
            # no object: it draws, and nothing in it can go gold, and it plots
            # at the device default because no layer owns it.
            polys = hlr.edges_to_polylines(res["visible"] + res["outline"])
            by_obj = [(None, "Continuous", polys)]
            entries = [(0.0, "Continuous", polys)]
        visible = []
        lt_groups: dict = {}
        for _oid, name, polys in by_obj:
            (visible if name == "Continuous"
             else lt_groups.setdefault(name, [])).extend(polys)
        from ..core.layout import merge_line_groups
        data = {"visible": visible,
                "hidden": hlr.edges_to_polylines(res["hidden"]),
                "cut": cut_regions,
                "cut_by_obj": cut_by_obj,
                "hatches": hatches,
                "texts": texts,
                "text_frames": text_frames,
                "visible_lt": [(n, p) for n, p in lt_groups.items()],
                "visible_by_obj": by_obj,
                "visible_groups": merge_line_groups(entries)}
        self._hlr_cache[detail.id] = (key, data)
        return data

    def _paint_detail_hlr(self, detail, paper_mvp):
        data = self._detail_hlr(detail)
        cx = detail.x + detail.w / 2
        cy = detail.y + detail.h / 2
        s = 1.0 / detail.scale_denom

        # clip to the detail rectangle
        vp = self.vp
        ratio = vp.devicePixelRatioF()
        x0, y0 = self.paper_to_screen(detail.x, detail.y)
        x1, y1 = self.paper_to_screen(detail.x + detail.w,
                                      detail.y + detail.h)
        GL.glEnable(GL.GL_SCISSOR_TEST)
        GL.glScissor(int(min(x0, x1) * ratio),
                     int((vp.height() - max(y0, y1)) * ratio),
                     max(int(abs(x1 - x0) * ratio), 1),
                     max(int(abs(y0 - y1) * ratio), 1))
        self._fill_rect(paper_mvp, detail.x, detail.y, detail.w, detail.h,
                        (0.985, 0.985, 0.975, 1.0))

        def to_paper(poly2d):
            out = np.zeros((len(poly2d), 3), np.float32)
            out[:, 0] = cx + poly2d[:, 0] * s
            out[:, 1] = cy + poly2d[:, 1] * s
            return out

        # hatches first, fill and all, so every other line lies over them
        self._paint_detail_hatches(paper_mvp, data, cx, cy, s)
        # hidden lines first so coincident visible edges draw over them
        if detail.display_mode == "hidden":
            segs_h = []
            for poly in data["hidden"]:
                p = to_paper(poly[:, :2])
                segs_h.append(hlr.dash_segments(p, dash=1.6, gap=1.0))
            segs_h = [s for s in segs_h if len(s)]
            if segs_h:
                allh = np.concatenate(segs_h)
                self._draw_segs(paper_mvp, allh, LINE_HIDDEN, 1.0)
        # Visible edges, in the inks they take: a hidden-line detail has no
        # faces to tint, so ink is the only way it can show what is picked.
        picked = self.vp.selection.is_selected
        held = (*theme.HELD_SELECTION_COLOR, 1.0) \
            if self.vp.selection.held else None
        # each at its print width, as the plot draws it: thick walls and
        # thin furniture read apart on the sheet before it is printed
        scene = self.vp.scene
        by_width: dict = {}
        for entry in data.get("visible_by_obj", []):
            obj = scene.get(entry[0]) if entry[0] is not None else None
            mm = scene.print_width_of(obj) if obj is not None else 0.0
            by_width.setdefault(mm, []).append(entry)
        for mm, entries in by_width.items():
            for ink, segs in hlr_visible_segments(entries, to_paper, picked,
                                                  held):
                self._draw_segs(paper_mvp, segs, ink,
                                sheet_line_width(mm, 1.6))
        # section-cut faces: each hatched and outlined the way whatever it
        # was cut from says
        regions = data.get("cut") or []
        if regions:
            from ..core.layout import section_drawing
            # Solid comes back on its own and is flooded by the painter
            # afterwards, in `_paint_cut_fills`: GL has lines, and a face
            # with a bore in it is not a thing lines can fill.
            lines, outlines, _floods = section_drawing(
                regions, cx, cy, s, self._region_fills(data))
            for color, segs in lines:
                self._draw_segs(paper_mvp, np.asarray(
                    [[[a[0], a[1], 0], [b[0], b[1], 0]] for a, b in segs],
                    np.float32),
                    HATCH_INK if color is None else (*color, 1.0), 1.0)
            for color, width_mm, rings in outlines:
                outline = []
                for loop in rings:
                    ring = np.asarray([(x, y, 0.0) for x, y in loop] +
                                      [(loop[0][0], loop[0][1], 0.0)],
                                      np.float32)
                    outline.append(np.stack([ring[:-1], ring[1:]], axis=1))
                self._draw_segs(paper_mvp, np.concatenate(outline),
                                _cut_ink(color), screen_width_for(width_mm))
            picked = self._picked_cuts(data, cx, cy, s)
            if picked:
                gold = (*theme.SELECTION_COLOR, 1.0)
                outline = []
                for loop in picked:
                    ring = np.asarray([(x, y, 0.0) for x, y in loop] +
                                      [(loop[0][0], loop[0][1], 0.0)],
                                      np.float32)
                    outline.append(np.stack([ring[:-1], ring[1:]], axis=1))
                self._draw_segs(paper_mvp, np.concatenate(outline), gold,
                                2.2)
        # text last, so its background hides the lines behind it
        self._paint_detail_hatches(paper_mvp, data, cx, cy, s, "texts")
        GL.glDisable(GL.GL_SCISSOR_TEST)

    # ------------------------------------------------------- QPainter texts

    def paint_overlay(self, painter: QPainter):
        """Text drawn with QPainter after the GL pass."""
        lay = self.layout
        if lay is None:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint_cut_fills(painter)
        # detail scale labels
        for detail in lay.details:
            if not detail.show_label:
                continue
            sx, sy = self.paper_to_screen(detail.x + 1.5, detail.y + 1.5)
            painter.setPen(QPen(QColor(90, 95, 105)))
            painter.setFont(QFont("sans", max(int(2.6 * self.px_per_mm), 7)))
            label = detail.scale_text(self.vp.scene.units)
            if detail.locked:
                # its view: the frame's own lock is shown by its fading
                label += "  [view locked]"
            painter.drawText(int(sx), int(sy) - 2, label)
        self._paint_selection(painter)
        from . import annot_paint
        scene = self.vp.scene
        idx = 1
        for i, l in enumerate(scene.layouts):
            if l.id == lay.id:
                idx = i + 1
        annot_paint.draw_all(
            painter,
            lambda x, y: self.paper_to_screen(x, y),
            self.px_per_mm, lay, scene,
            sheet_index=idx, sheet_count=max(len(scene.layouts), 1),
            faded=True)
        if self._ghost_note is not None:
            painter.save()
            painter.setOpacity(.55)
            annot_paint.draw_note(painter, self.paper_to_screen,
                                  self.px_per_mm, self._ghost_note, scene)
            painter.restore()
        if self._ghost_hatch is not None:
            painter.save()
            painter.setOpacity(.7)
            annot_paint.draw_hatch(painter, self.paper_to_screen,
                                   self.px_per_mm, self._ghost_hatch, scene)
            painter.restore()
        # Last of all, over the ink and under nothing: a handle is a thing to
        # take hold of, so a detail's own linework must not cover it.
        self.gumball.paint(painter)
        self._paint_box(painter)        # last: the band sits over everything

    def _paint_cut_fills(self, painter):
        """Cut faces whose material is solid, flooded rather than lined.

        The rest of a cut goes out with the detail in GL, which draws
        lines; a face with a bore in it is not something lines can fill,
        so it comes back over here to the painter. Under the labels and
        the annotations, the way a detail's own ink is. A flood is opaque,
        so the cut lines GL drew are stroked again over it, every one of
        them in its own pen: the order the plot draws them in. A face with
        a background of its own (#91) is flooded here too, and its hatch
        drawn again over the flood.
        """
        from ..core.layout import section_drawing
        from . import annot_paint
        lay = self.layout
        details = list(lay.details)
        if self.ghost_detail is not None:
            details.append(self.ghost_detail)
        for detail in details:
            # Same test the GL pass makes, so asking a shaded detail what
            # it cut does not set a hidden-line pass going for nothing. A
            # detail with no section of its own can still be cut, by a
            # clipping plane (#94), so it is what it cut that decides.
            if detail.display_mode in MODES_3D or detail.perspective:
                continue
            data = self._detail_hlr(detail)
            if not data.get("cut"):
                continue
            fills = self._region_fills(data)
            if not any(f.pattern == "solid" or f.background is not None
                       or getattr(f.definition, "solid", False)
                       or _has_dots(f.definition) for f in fills):
                continue
            lines, outlines, floods = section_drawing(
                data.get("cut") or [], detail.x + detail.w / 2,
                detail.y + detail.h / 2, 1.0 / detail.scale_denom, fills,
                min_dot=self._min_dot(), snap=self._snap_dot)
            x0, y0 = self.paper_to_screen(detail.x, detail.y + detail.h)
            x1, y1 = self.paper_to_screen(detail.x + detail.w, detail.y)
            painter.save()
            painter.setClipRect(int(x0), int(y0),
                                int(x1 - x0), int(y1 - y0))
            for color, rings in floods:
                annot_paint.fill_cut_solid(painter, self.paper_to_screen,
                                           [rings], color)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for color, segs in lines:
                painter.setPen(QPen(QColor.fromRgbF(
                    *(HATCH_INK[:3] if color is None else color[:3])), 1.0))
                for a, b in segs:
                    painter.drawLine(QPointF(*self.paper_to_screen(*a)),
                                     QPointF(*self.paper_to_screen(*b)))
            for color, width_mm, rings in outlines:
                path = QPainterPath()
                for ring in rings:
                    path.addPolygon(QPolygonF(
                        [QPointF(*self.paper_to_screen(x, y))
                         for x, y in ring]))
                    path.closeSubpath()
                painter.setPen(QPen(QColor.fromRgbF(*_cut_ink(color)[:3]),
                                    screen_width_for(width_mm)))
                painter.drawPath(path)
            picked = self._picked_cuts(
                data, detail.x + detail.w / 2, detail.y + detail.h / 2,
                1.0 / detail.scale_denom)
            if picked:
                path = QPainterPath()
                for ring in picked:
                    path.addPolygon(QPolygonF(
                        [QPointF(*self.paper_to_screen(x, y))
                         for x, y in ring]))
                    path.closeSubpath()
                painter.setPen(QPen(QColor.fromRgbF(
                    *theme.SELECTION_COLOR[:3]), 2.2))
                painter.drawPath(path)
            painter.restore()

    def _picked_cuts(self, data, cx, cy, s) -> list:
        """The rings, on the paper, of every cut face of a picked object:
        a solid a plane has cut can show nothing else of itself on a
        sheet, so its cut is what goes gold when it is picked."""
        picked = self.vp.selection.is_selected
        out = []
        for oid, _pattern, region in data.get("cut_by_obj") or []:
            if oid is None or not picked(oid):
                continue
            out.extend([(cx + x * s, cy + y * s) for x, y in ring]
                       for ring in region if len(ring) >= 3)
        return out

    def hatch_looks(self, data, key="hatches") -> list:
        """(colour, background, solid) for each of a detail's hatches,
        aligned with its `hatches` (or `texts`), as the scene says now; a
        hatch that has gone draws in ink on nothing. Text is a solid one in
        ink, and its background a solid one in paper white."""
        from ..core.text_object import TextShape
        scene = self.vp.scene
        out = []
        for oid, *_drawn in data.get(key) or []:
            if isinstance(oid, tuple):          # ("background", object id)
                out.append(((1.0, 1.0, 1.0), None, True, 0.0))
                continue
            obj = scene.get(oid)
            if obj is None:
                out.append((None, None, False, 0.0))
                continue
            if isinstance(obj.shape, TextShape):
                out.append((None, None, True, scene.print_width_of(obj)))
                continue
            color, ground = scene.hatch_look_of(obj)
            out.append((color, ground,
                        bool(getattr(obj.shape, "solid", False)),
                        scene.print_width_of(obj)))
        return out

    def _paint_detail_hatches(self, paper_mvp, data, cx, cy, s,
                              key="hatches"):
        from ..core.layout import detail_hatches
        hatches = data.get(key) or []
        if not hatches:
            return
        floods, lines = detail_hatches(hatches, self.hatch_looks(data, key),
                                       cx, cy, s, min_dot=self._min_dot(),
                                       snap=self._snap_dot)
        picked = self.vp.selection.is_selected
        gold = any(picked(oid) for oid, *_drawn in hatches)
        for color, tris in floods:
            flat = np.zeros((len(tris) * 3, 3), np.float32)
            flat[:, :2] = np.asarray(tris, float).reshape(-1, 2)
            self._fill_triangles(paper_mvp, flat, (
                *(HATCH_INK[:3] if color is None else color), 1.0))
        for color, width, segs in lines:
            flat = np.zeros((len(segs), 2, 3), np.float32)
            flat[:, :, :2] = segs
            self._draw_segs(paper_mvp, flat, (
                *(HATCH_INK[:3] if color is None else color), 1.0),
                sheet_line_width(width, 1.0))
        if gold:
            from ..core.text_object import dotted_frame
            from .viewport import TEXT_FRAME_DOT_GAP_PX, TEXT_FRAME_DOT_PX
            frames = data.get("text_frames") or {}
            for oid, _tris, segs, _dots in hatches:
                if not picked(oid):
                    continue
                if oid in frames:
                    paper = np.asarray(frames[oid]) * s + (cx, cy)
                    segs = dotted_frame(paper, paper * self.px_per_mm,
                                        TEXT_FRAME_DOT_GAP_PX,
                                        TEXT_FRAME_DOT_PX)
                else:
                    segs = np.asarray(segs) * s + (cx, cy)
                if len(segs):
                    flat = np.zeros((len(segs), 2, 3), np.float32)
                    flat[:, :, :2] = segs
                    self._draw_segs(paper_mvp, flat,
                                    (*theme.SELECTION_COLOR, 1.0),
                                    2.0 if oid in frames else 1.6)

    def _min_dot(self) -> float:
        """The smallest dot the screen draws, in paper mm: a pixel and a
        half across its radius, so a dot reads as one at any zoom."""
        return 1.5 / max(self.px_per_mm, 1e-6)

    def _snap_dot(self, x: float, y: float) -> tuple:
        """A dot's centre on the sheet moved to the middle of the device
        pixel it falls in: drawn there, every small dot is the same shape
        rather than whichever the pixel grid cut it into."""
        ratio = self.vp.devicePixelRatioF() or 1.0
        sx, sy = self.paper_to_screen(x, y)
        sx = (math.floor(sx * ratio) + 0.5) / ratio
        sy = (math.floor(sy * ratio) + 0.5) / ratio
        return self.screen_to_paper(sx, sy)

    def _fill_triangles(self, mvp, verts, color):
        vp = self.vp
        GL.glDisable(GL.GL_DEPTH_TEST)
        vp._preview.update(np.ascontiguousarray(verts, np.float32))
        GL.glUseProgram(vp._line_prog)
        GL.glUniformMatrix4fv(
            GL.glGetUniformLocation(vp._line_prog, "uMVP"), 1, GL.GL_TRUE,
            mvp.astype(np.float32))
        GL.glUniform4f(GL.glGetUniformLocation(vp._line_prog, "uColor"),
                       *color)
        GL.glBindVertexArray(vp._preview.vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(verts))
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _region_fills(self, data) -> list:
        """How each of a detail's cut faces is filled, aligned with its
        `cut`: off the object the face was cut from, as the scene says
        now. A face whose object has gone keeps the pattern it was cut
        with and the rest of the defaults."""
        from ..core.layout import SectionFill
        scene = self.vp.scene
        fills = []
        for oid, pattern, _region in data.get("cut_by_obj") or []:
            obj = scene.get(oid) if oid is not None else None
            fills.append(scene.section_fill_of(obj) if obj is not None
                         else SectionFill(pattern or "lines"))
        return fills

    def _pools(self, lay) -> dict:
        """Where each kind of pickable thing lives on a sheet."""
        from ..core.layout import sheet_pools
        return sheet_pools(lay)

    def _prune(self):
        """Forget anything no longer on the sheet — undo and delete both
        take objects out from under a selection — or locked, which cannot
        be picked."""
        lay = self.layout
        if lay is None:
            self.selected = []
            self.corners = []
            return
        pools = self._pools(lay)
        self.selected = [(k, o) for k, o in self.selected
                         if o in pools.get(k, ()) and not o.item_locked]
        # A corner is a grip on a lone detail, so it cannot outlive that.
        lone = (self.selected[0][1]
                if len(self.selected) == 1 and self.selected[0][0] == "detail"
                else None)
        self.corners = [(d, i) for d, i in self.corners if d is lone]

    def _paint_selection(self, painter: QPainter):
        lay = self.layout
        self._prune()
        if lay is None or not self.selected:
            return
        gold = QColor(217, 166, 62)
        painter.setPen(QPen(gold, 2, Qt.PenStyle.DashLine))
        painter.setBrush(QColor(0, 0, 0, 0))
        for kind, obj in self.selected:
            if kind == "object":
                continue           # drawn in gold itself, see `_object_ink`
            if kind == "detail":
                x0, y0 = self.paper_to_screen(obj.x, obj.y)
                x1, y1 = self.paper_to_screen(obj.x + obj.w, obj.y + obj.h)
            else:
                from ..core.layout import annotation_bounds
                bx0, by0, bx1, by1 = annotation_bounds(
                    kind, obj, self.vp.scene)
                # Formatted text already has exact visible glyph bounds, and
                # its semantic snaps use those same corners. Keeping the old
                # one-millimetre selection padding made the two rectangles
                # diverge dramatically when the sheet was zoomed in.
                pad = 0.0 if kind == "note" else 1.0
                x0, y0 = self.paper_to_screen(bx0 - pad, by0 - pad)
                x1, y1 = self.paper_to_screen(bx1 + pad, by1 + pad)
            painter.drawRect(int(min(x0, x1)), int(min(y0, y1)),
                             int(abs(x1 - x0)), int(abs(y0 - y1)))
        # Grips resize, and resizing several rectangles at once from one
        # corner has no meaning, so they only appear on a lone detail.
        if len(self.selected) == 1 and self.selected[0][0] == "detail":
            det = self.selected[0][1]
            picked = {i for d, i in self.corners if d is det}
            painter.setPen(QPen(gold, 1))
            for i, (gx, gy) in enumerate(self._corners(det)):
                sx, sy = self.paper_to_screen(gx, gy)
                # A chosen corner has to read as chosen beside three that are
                # merely available, so it fills dark and grows.
                if i in picked:
                    painter.setBrush(QColor(50, 62, 84))
                    painter.drawRect(int(sx) - 5, int(sy) - 5, 11, 11)
                else:
                    painter.setBrush(gold)
                    painter.drawRect(int(sx) - 4, int(sy) - 4, 8, 8)
            painter.setBrush(QColor(0, 0, 0, 0))

    def _paint_box(self, painter: QPainter):
        """The rubber band: gold for a window that must enclose, slate for a
        crossing that need only touch.

        Model space paints the crossing white, which it can afford against a
        dark viewport. Paper is nearly white, so both inks here are darker
        than the sheet, and a wash inside says which way round it is going.
        """
        if self.box is None:
            return
        x0, y0, x1, y1 = self.box
        crossing = x1 < x0
        colour = QColor(64, 78, 102) if crossing else QColor(176, 132, 40)
        wash = QColor(colour)
        wash.setAlpha(30)
        painter.setPen(QPen(colour, 1, Qt.PenStyle.DashLine))
        painter.setBrush(wash)
        painter.drawRect(int(min(x0, x1)), int(min(y0, y1)),
                         int(abs(x1 - x0)), int(abs(y1 - y0)))
        painter.setBrush(QColor(0, 0, 0, 0))

    # ------------------------------------------------------------ GL helpers

    def _fill_rect(self, mvp, x, y, w, h, color):
        vp = self.vp
        GL.glDisable(GL.GL_DEPTH_TEST)
        verts = np.array([
            [x, y, 0], [x + w, y, 0], [x, y + h, 0],
            [x + w, y, 0], [x + w, y + h, 0], [x, y + h, 0],
        ], np.float32)
        vp._preview.update(verts)
        GL.glUseProgram(vp._line_prog)
        GL.glUniformMatrix4fv(
            GL.glGetUniformLocation(vp._line_prog, "uMVP"), 1, GL.GL_TRUE,
            mvp.astype(np.float32))
        GL.glUniform4f(GL.glGetUniformLocation(vp._line_prog, "uColor"),
                       *color)
        GL.glBindVertexArray(vp._preview.vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _stroke_rect(self, mvp, x, y, w, h, color, dashed=False,
                     width=1.2):
        corners = np.array([[x, y, 0], [x + w, y, 0], [x + w, y + h, 0],
                            [x, y + h, 0]], np.float32)
        segs = []
        for i in range(4):
            a, b = corners[i], corners[(i + 1) % 4]
            if dashed:
                seg = hlr.dash_segments(np.stack([a, b]), dash=3, gap=2)
                if len(seg):
                    segs.append(seg)
            else:
                segs.append(np.stack([a, b])[None, :, :])
        if segs:
            self._draw_segs(mvp, np.concatenate(segs), color, width)

    def _draw_segs(self, mvp, segs, color, width):
        vp = self.vp
        GL.glDisable(GL.GL_DEPTH_TEST)
        pts = segs.reshape(-1, 3).astype(np.float32)
        vp._preview.update(pts)
        vp._set_line_uniforms(mvp.astype(np.float32), color)
        vp._line_width(width)
        GL.glBindVertexArray(vp._preview.vao)
        GL.glDrawArrays(GL.GL_LINES, 0, len(pts))
        GL.glEnable(GL.GL_DEPTH_TEST)

    # ------------------------------------------------------------ interaction

    def wheel(self, steps: float, sx: float, sy: float) -> bool:
        detail = self._entered()
        if detail is not None:
            if not detail.locked:
                detail.scale_denom = max(
                    detail.scale_denom * (0.9 ** steps), 1e-6)
                self.vp.scene.notify("layouts")
            return True
        # zoom the paper around the cursor
        before = self.screen_to_paper(sx, sy)
        self.px_per_mm = float(np.clip(self.px_per_mm * (1.1 ** steps),
                                       0.05, 100))
        after = self.screen_to_paper(sx, sy)
        self.pan += np.array(before) - np.array(after)
        return True

    def drag(self, dx: float, dy: float, orbit: bool) -> bool:
        detail = self._entered()
        if detail is not None:
            if detail.locked:
                return True
            if orbit and detail.perspective:
                detail.azimuth -= dx * 0.008
                detail.elevation = float(np.clip(
                    detail.elevation + dy * 0.008,
                    -math.radians(89.9), math.radians(89.9)))
            else:
                d, right, up = detail_direction(detail)
                mm_per_px = 1.0 / self.px_per_mm
                shift = ((-dx * right + dy * up) * mm_per_px
                         * detail.scale_denom)
                detail.target = [float(c) for c in
                                 (np.asarray(detail.target) + shift)]
            self._hlr_cache.pop(detail.id, None)
            self.vp.scene.notify("layouts")
            return True
        self.pan -= np.array([dx, -dy]) / self.px_per_mm
        return True

    def double_click(self, sx: float, sy: float):
        lay = self.layout
        if lay is None:
            return None
        px, py = self.screen_to_paper(sx, sy)
        from ..core.layout import annotation_at
        hit = annotation_at(lay, px, py, scene=self.vp.scene, locked=False)
        if hit is not None and hit[0] == "note":
            self.selected = [hit]
            self.corners = []
            self.entered_detail = None
            self.vp.layoutSelectionChanged.emit()
            return hit[1]
        detail = lay.detail_at(px, py)
        if detail is not None:
            self._go_into(detail)
        else:
            self._come_out()
        return None

    def _go_into(self, detail):
        """Step inside a detail, letting go of what was picked on the sheet.

        Inside a detail what you pick is the model seen through it. A pick
        left on the sheet went on competing with that one: the click before
        a double-click picks the detail, and so does the `detail` command
        that placed it, so Properties stayed on the detail and Delete took
        the detail away rather than the object picked inside (#93).
        """
        self.entered_detail = detail.id
        self.selected = []
        self.corners = []
        self.vp.layoutSelectionChanged.emit()

    def _come_out(self):
        """Leave the detail you are inside, if you are inside one, and say
        so: what is picked means the sheet again."""
        if self.entered_detail is None:
            return
        self.entered_detail = None
        self.vp.layoutSelectionChanged.emit()

    def step_into_detail(self, sx: float, sy: float):
        """Enter the detail under the cursor, and say which one, or None.

        A command waiting for a point never sees a double-click — the press
        picks a point before the second click arrives — so while one is running
        it is the single click landing on a detail that steps into it. Nothing
        happens for the detail already entered: there the click is a point.
        """
        lay = self.layout
        if lay is None:
            return None
        px, py = self.screen_to_paper(sx, sy)
        detail = lay.detail_at(px, py)
        if detail is None or detail.id == self.entered_detail:
            return None
        self._go_into(detail)
        return detail

    def click_outside_exits(self, sx: float, sy: float) -> bool:
        """Returns True if the click exited an entered detail."""
        detail = self._entered()
        if detail is None:
            return False
        px, py = self.screen_to_paper(sx, sy)
        if not detail.contains(px, py):
            self._come_out()
            return True
        return False

    def _entered(self):
        lay = self.layout
        if lay is None or self.entered_detail is None:
            return None
        for d in lay.details:
            if d.id == self.entered_detail:
                return d
        self.entered_detail = None
        return None

    # ----------------------------------------- annotation & frame editing

    @staticmethod
    def _corners(det):
        from ..core.layout import detail_corners
        return detail_corners(det)

    def _take(self, hit: tuple, add: bool):
        """Make `hit` the selection — or, holding the key, one more of it.

        Pressing on something already picked leaves the rest alone, because
        the press that starts a drag must not first throw the group away.
        """
        if not add:
            if hit not in self.selected:
                self.selected = [hit]
            return
        if hit in self.selected:
            self.selected = [s for s in self.selected if s != hit]
        else:
            self.selected = self.selected + [hit]

    def _take_corner(self, pick: tuple, add: bool):
        """Same hand as `_take`, one level down: a grip of a lone detail."""
        if not add:
            if pick not in self.corners:
                self.corners = [pick]
            return
        if pick in self.corners:
            self.corners = [c for c in self.corners if c != pick]
        else:
            self.corners = self.corners + [pick]

    def press(self, sx: float, sy: float, add: bool = False) -> bool:
        """LMB press while idle: select / start dragging sheet items."""
        lay = self.layout
        if lay is None or self.entered_detail is not None:
            return False
        px, py = self.screen_to_paper(sx, sy)
        tol = max(7.0 / self.px_per_mm, 0.8)
        self._prune()
        if len(self.selected) == 1 and self.selected[0][0] == "detail":
            det = self.selected[0][1]
            for i, (gx, gy) in enumerate(self._corners(det)):
                if abs(px - gx) <= tol and abs(py - gy) <= tol:
                    self._take_corner((det, i), add)
                    if (det, i) not in self.corners:
                        return True
                    self._press_corner = None if add else (det, i)
                    self._drag_checkpoint = "resize detail"
                    self._drag = ("resize", [c for _, c in self.corners],
                                  [("detail", det)])
                    # the grip's own corner, so that wherever it is dropped
                    # is where the corner goes, snap and all
                    self._drag_last = (gx, gy)
                    return True
        self.corners = []           # anything but a grip is a coarser pick
        from ..core.layout import annotation_at, paper_object_at
        # In paint order, topmost first: annotations sit over the geometry, the
        # geometry sits over the detail frames it is drawn across.
        hit = annotation_at(lay, px, py, tol=max(tol, 2.0),
                            scene=self.vp.scene, locked=False)
        if hit is None:
            obj = paper_object_at(lay, px, py, tol=max(tol, 2.0),
                                  locked=False)
            hit = ("object", obj) if obj is not None else None
        if hit is None:
            det = next((d for d in reversed(lay.details)
                        if d.contains(px, py) and not d.item_locked), None)
            hit = ("detail", det) if det is not None else None
        if hit is not None:
            self._take(hit, add)
            if hit in self.selected:
                self._press_hit = None if add else hit
                self._drag_checkpoint = "move sheet item"
                self._drag = ("move", -1, list(self.selected))
                # grabbed by a snap when there is one under the press, so an
                # end taken hold of can be dropped on a corner
                self._drag_last = self._point_at(sx, sy)
            return True
        # Empty paper: sweep a band out of it.
        if not add:
            self.selected = []
        self.box = (sx, sy, sx, sy)
        self._box_add = add
        return True

    def drag_selected(self, sx: float, sy: float) -> bool:
        if self.box is not None:
            self.box = self.box[:2] + (sx, sy)
            return True
        if self._drag is None:
            return False
        mode, corners, picks = self._drag
        self._snaps().leave_out = {obj.id for _kind, obj in picks}
        px, py = self._point_at(sx, sy)
        dx = px - self._drag_last[0]
        dy = py - self._drag_last[1]
        if self._drag_checkpoint is not None:
            self.vp.window_checkpoint(self._drag_checkpoint)
            self._drag_checkpoint = None
        from ..core.layout import move_sheet_item, nudge_detail_corners
        for kind, obj in picks:
            if kind == "detail" and mode != "move":
                nudge_detail_corners(obj, corners, dx, dy)
            else:
                move_sheet_item(kind, obj, dx, dy)
            if kind == "detail":
                self._hlr_cache.pop(obj.id, None)
        self._drag_moved = True
        self._drag_last = (px, py)
        self.vp.scene.notify("layouts")
        return True

    # ------------------------------------------------------------ band pick

    def _box_picks(self) -> list:
        """Everything the band has, in sheet order.

        Left to right is a window and must enclose; right to left is a
        crossing and need only touch. Same hand as model space, so the
        habit carries between the two.
        """
        lay = self.layout
        if lay is None or self.box is None:
            return []
        sx0, sy0, sx1, sy1 = self.box
        crossing = sx1 < sx0
        ax, ay = self.screen_to_paper(sx0, sy0)
        bx, by = self.screen_to_paper(sx1, sy1)
        lo = (min(ax, bx), min(ay, by))
        hi = (max(ax, bx), max(ay, by))
        from ..core.layout import (
            annotation_bounds, paper_object_bounds, paper_object_crosses,
        )
        out = []
        for kind, pool in self._pools(lay).items():
            for obj in pool:
                if obj.item_locked:
                    continue
                if kind == "object" and crossing:
                    # Its ink, not its box: a window band can stay with the box
                    # (enclosing the box is enclosing every point in it), but a
                    # crossing band asks what it actually touches.
                    if paper_object_crosses(obj, *lo, *hi):
                        out.append((kind, obj))
                    continue
                if kind == "detail":
                    b = (obj.x, obj.y, obj.x + obj.w, obj.y + obj.h)
                elif kind == "object":
                    b = paper_object_bounds(obj)
                else:
                    b = annotation_bounds(kind, obj, self.vp.scene)
                if crossing:
                    inside = (b[0] <= hi[0] and b[2] >= lo[0]
                              and b[1] <= hi[1] and b[3] >= lo[1])
                else:
                    inside = (b[0] >= lo[0] and b[2] <= hi[0]
                              and b[1] >= lo[1] and b[3] <= hi[1])
                if inside:
                    out.append((kind, obj))
        return out

    def release_drag(self):
        if self.box is not None:
            sx0, sy0, sx1, sy1 = self.box
            # A press that went nowhere is a click on empty paper, which has
            # already cleared the selection; picking on it would take the
            # whole sheet.
            if abs(sx1 - sx0) > 4 or abs(sy1 - sy0) > 4:
                picks = self._box_picks()
                if self._box_add:
                    self.selected += [p for p in picks
                                      if p not in self.selected]
                else:
                    self.selected = picks
            self.box = None
            self._box_add = False
            return
        if self._drag is None:
            return
        if not self._drag_moved:
            # The press held the whole group together in case it was the
            # start of a drag. It wasn't, so it was a choice: keep the one.
            if self._press_hit is not None:
                self.selected = [self._press_hit]
            if self._press_corner is not None:
                self.corners = [self._press_corner]
        self._drag = None
        self._drag_moved = False
        self._drag_checkpoint = None
        self._press_hit = None
        self._press_corner = None
        self._snaps().leave_out = set()
        self.vp._active_snap = None

    def dragging(self) -> bool:
        """A frame, grip or sheet item is being dragged right now."""
        return self._drag is not None and self._drag_moved

    def _point_at(self, sx: float, sy: float) -> tuple:
        """Where a drag is on the paper: the point a pick there would give,
        snapped as one would be and marked the same way (#129)."""
        x, y, _z = self.vp.world_point_at(sx, sy)
        return float(x), float(y)

    def move_corners(self, dx: float, dy: float) -> int:
        """Shift every picked corner by paper millimetres.

        The same maths the grip drag uses, reached from typed coordinates
        instead of from the mouse. Returns how many corners moved.
        """
        self._prune()
        if not self.corners:
            return 0
        det = self.corners[0][0]
        from ..core.layout import nudge_detail_corners
        nudge_detail_corners(det, [i for _, i in self.corners], dx, dy)
        self._hlr_cache.pop(det.id, None)
        self.vp.scene.notify("layouts")
        return len(self.corners)

    def move_selected(self, dx: float, dy: float) -> int:
        """Shift every picked sheet item by paper millimetres."""
        self._prune()
        from ..core.layout import move_annotation, move_paper_object
        moved = 0
        for kind, obj in self.selected:
            if kind == "detail":
                obj.x += dx
                obj.y += dy
                self._hlr_cache.pop(obj.id, None)
            elif kind == "object":
                move_paper_object(obj, dx, dy)
            else:
                move_annotation(kind, obj, dx, dy)
            moved += 1
        if moved:
            self.vp.scene.notify("layouts")
        return moved

    def copy_selected(self, dx: float, dy: float) -> int:
        """Duplicate every picked sheet item, the copy offset by millimetres.

        It is the copy that moves and the original that is left alone. It
        also leaves the picked items still picked, so a second copy is
        measured from the same place as the first instead of walking away
        from it.
        """
        lay = self.layout
        self._prune()
        if lay is None or not self.selected:
            return 0
        from ..core.layout import (copy_sheet_item, move_annotation,
                                   move_paper_object)
        made = 0
        for kind, obj in list(self.selected):
            dup = copy_sheet_item(lay, kind, obj)
            if dup is None:
                continue
            if kind == "detail":
                dup.x += dx
                dup.y += dy
            elif kind == "object":
                move_paper_object(dup, dx, dy)
            else:
                move_annotation(kind, dup, dx, dy)
            made += 1
        if made:
            self.vp.scene.notify("layouts")
        return made

    def delete_selected(self) -> bool:
        lay = self.layout
        self._prune()
        if lay is None or not self.selected:
            return False
        from ..core.layout import delete_annotation
        self.vp.window_checkpoint("delete sheet items")
        gone = False
        for kind, obj in self.selected:
            if kind == "detail":
                lay.details.remove(obj)
                self._hlr_cache.pop(obj.id, None)
                gone = True
            elif kind == "object":
                lay.objects.remove(obj)
                gone = True
            elif delete_annotation(lay, kind, obj):
                gone = True
        self.selected = []
        if not gone:
            self.vp.window_discard_checkpoint()
            return False
        self.vp.scene.notify("layouts")
        return True


def _reach(shapes, point) -> float:
    """A length that, laid out from `point`, swallows every shape."""
    from ..core import geometry as g
    diag = 0.0
    for s in shapes:
        mn, mx = g.bbox(s)
        diag = max(diag, float(np.linalg.norm(np.subtract(mx, mn))),
                   float(np.linalg.norm(np.subtract(mx, point))),
                   float(np.linalg.norm(np.subtract(mn, point))))
    return diag * 2 + 10


def _half_space(origin, normal, u, v, reach):
    """A solid filling the side of a plane `normal` points into, as far
    as `reach` in every direction: subtract it, and what is on that side
    is gone. `u` and `v` lie in the plane."""
    from ..core import geometry as g
    origin, u, v = (np.asarray(a, float) for a in (origin, u, v))
    corners = [origin + u * su * reach + v * sv * reach
               for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    quad = g.make_polyline([tuple(c) for c in corners], closed=True)
    return g.extrude(g.planar_face(quad), tuple(float(c) for c in normal),
                     reach, cap=False)


# What a clipping plane can cut in a hidden-line detail: what the GPU
# would take away in any other view. A hatch is left whole, since cutting
# it would hand back bare faces that no longer know their pattern.
_CLIPPED_KINDS = ("solid", "surface", "curve", "compound", "point")


def _has_dots(definition) -> bool:
    """Whether a pattern has dots, which the painter fills."""
    return any(0.0 in ln.dashes for ln in getattr(definition, "lines", ()))


def _flat_hatch(obj, target, right, up) -> tuple:
    """(object id, fill triangles, pattern lines, dots) of a hatch object
    in a detail's projector frame, model units: what the sheet draws of
    it, its dots as (centre, radius) to be filled."""
    from ..core.tessellate import tessellate
    from ..core.text_object import TextShape
    hatch = obj.shape
    target = np.asarray(target, float)
    axes = np.stack([np.asarray(right, float), np.asarray(up, float)], 1)
    lettering = isinstance(hatch, TextShape)
    mesh = tessellate(hatch.fill() if lettering else hatch.region)
    tris = np.zeros((0, 3, 2))
    if mesh.has_faces and len(mesh.triangles):
        tris = ((np.asarray(mesh.vertices, float) - target) @ axes)[
            np.asarray(mesh.triangles)]
    if lettering:
        return obj.id, tris, np.zeros((0, 2, 2)), []
    segs = np.asarray(hatch.line_segments(), float).reshape(-1, 2, 3)
    dots = [(tuple(((np.asarray(c, float) - target) @ axes).tolist()), r)
            for c, r in hatch.dots()]
    return obj.id, tris, (segs - target) @ axes, dots


def _flat_background(obj, target, right, up) -> tuple:
    """The patch text with a background sits on, as a hatch entry in a
    detail's projector frame, under the key ("background", object id)."""
    target = np.asarray(target, float)
    axes = np.stack([np.asarray(right, float), np.asarray(up, float)], 1)
    a, b, c, d = (obj.shape.frame_box() - target) @ axes
    return (("background", obj.id), np.array([[a, b, c], [a, c, d]]),
            np.zeros((0, 2, 2)), [])


def _clip_cut(shapes, cuttable, planes, target, right, up, also=()):
    """Cut shapes with the half-spaces live clipping planes take away, the
    way the GPU does in every other view (#94).

    `planes` are section_caps.CapPlane, `cuttable` is aligned with
    `shapes` and says which may be cut (not the planes themselves), and
    `also` holds other cutters, a detail's own section, that a plane's cut
    face is trimmed by but that this does not apply. Returns (cut_shapes,
    regions, owners) as `_section_cut` does: the faces a plane leaves on a
    solid, flattened into the detail's frame, so they hatch as a section's
    do. One seen edge on covers nothing and is left out.
    """
    from ..core import geometry as g
    target = np.asarray(target, float)
    cutters = [_half_space(p.origin, p.normal, p.u, p.v,
                           _reach(shapes, p.origin)) for p in planes]

    def flat(pts):
        return [(float(np.dot(np.subtract(p, target), right)),
                 float(np.dot(np.subtract(p, target), up))) for p in pts]

    def minus(shape, knives):
        for knife in knives:
            shape = g.boolean_difference(shape, knife)
        return shape

    out_shapes, regions, owners = [], [], []
    for i, s in enumerate(shapes):
        kind = g.shape_kind(s) if cuttable[i] else None
        if kind not in _CLIPPED_KINDS:
            out_shapes.append(s)
            continue
        try:
            out_shapes.append(minus(s, cutters))
        except Exception:                                  # noqa: BLE001
            out_shapes.append(s)          # drawn whole rather than not at all
            continue
        if kind != "solid":
            continue                      # no inside, so nothing to hatch
        for k, plane in enumerate(planes):
            try:
                base = minus(s, [c for j, c in enumerate(cutters) if j != k]
                             + list(also))
                faces = g.section_regions(base, tuple(plane.origin),
                                          tuple(plane.normal))
            except Exception:                              # noqa: BLE001
                continue
            for face in faces:
                loops = [poly for poly in map(flat, g.face_loops(face, 96))
                         if len(poly) >= 3]
                if loops and _area(loops[0]) > 1e-9 * _reach([s], target) ** 2:
                    regions.append(loops)
                    owners.append(i)
    return out_shapes, regions, owners


def _area(loop) -> float:
    """The area a closed loop of (x, y) points encloses."""
    pts = np.asarray(loop, float)
    x, y = pts[:, 0], pts[:, 1]
    return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2


def _section_cut(shapes, target, d, right, up, offset):
    """Cut shapes with a half-space in front of the section plane.

    Returns (cut_shapes, regions, owners). A region is one cut face as
    loops in the detail's projector frame (model units), the ring around
    the outside first and whatever is punched out of it after, so a hatch
    can leave a bore alone. `owners` is aligned with `regions` and holds
    the index into `shapes` of the thing each face was cut from, which is
    what says whether a face is concrete or steel: one shape can be cut
    in several places, and most shapes are not cut at all."""
    from ..core import geometry as g

    plane_pt = target + d * float(offset)
    cutter = _half_space(plane_pt, d, right, up, _reach(shapes, plane_pt))

    def flat(pts):
        """Model points onto the plane the detail is drawn on."""
        return [(float(np.dot(np.subtract(p, plane_pt), right)),
                 float(np.dot(np.subtract(p, plane_pt), up)))
                for p in pts]

    out_shapes = []
    regions = []
    owners = []
    for i, s in enumerate(shapes):
        kind = g.shape_kind(s)
        try:
            if kind == "solid":
                out_shapes.append(g.boolean_difference(s, cutter))
            else:
                out_shapes.append(s)
                continue
        except g.GeometryError:
            out_shapes.append(s)
            continue
        # The cut face itself, so hatching has something to fill and knows
        # which rings to leave empty. Same question the `section` command
        # asks, asked in the same place.
        try:
            faces = g.section_regions(s, tuple(plane_pt), tuple(d))
        except g.GeometryError:
            continue
        for face in faces:
            loops = [poly for poly in map(flat, g.face_loops(face, 96))
                     if len(poly) >= 3]
            if loops:
                regions.append(loops)
                owners.append(i)
    return out_shapes, regions, owners
