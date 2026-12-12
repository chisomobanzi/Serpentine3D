"""Smart guides: points you track while picking, and the lines they lend.

Rest on a snap and it becomes a tracked point; a tap of Ctrl tracks
whatever a click would land on. Each tracked point, and the last point
picked, lends lines along the construction plane's axes, and the cursor is
caught by the one it comes near. Where two of them cross is a point of its
own, the corner nothing in the model marks.

Everything is worked out on the construction plane and measured in pixels,
so it behaves the same at any zoom. There is no Qt and no OpenCascade here:
the viewport hands in the camera and the cursor and gets back where the
point goes, what to call it, and what to draw.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .cplane import CPlane

_WORLD = CPlane()

# What resting on a snap can track. Perpendicular, nearest and the apparent
# kinds are worked out from where the cursor is, so the point they name
# moves with it and there is nothing to keep.
TRACKABLE = ("end", "point", "mid", "center", "quad", "int")

CATCH_PX = 7.0       # a guide catches the cursor this close
GRIP_PX = 12.0       # and once caught lets go only past this
CROSS_PX = 15.0      # where two guides cross, within this
CURVE_PX = 12.0      # where a guide meets a curve, within this
POINT_PX = 12.0      # a tracked point is a snap within this, as osnaps are
SOURCE_PX = 10.0     # around the point a guide comes from it means nothing
REST_MS = 450
MAX_POINTS = 5
# A guide this close to the line of sight is seen nearly end-on: a few
# pixels of it cover half the model, so it would catch the cursor anywhere.
END_ON = 0.97

NAMES = {"end": "End", "point": "Point", "mid": "Mid", "center": "Center",
         "quad": "Quad", "int": "Int"}

DEFAULTS = {
    "enabled": True,       # the whole thing
    "rest": True,          # resting on a snap tracks it
    "rest_ms": REST_MS,
    "from_last": True,     # X and Y from the last point picked
    "extensions": True,    # a tracked end carries on past itself
    "parallels": True,     # directions borrowed from edges
    "angle_step": 0,       # degrees between angle guides; 0 is none
    "max_points": MAX_POINTS,
}

# which guide goes first when two are as close: the ones from the last point
# are the ones you are most likely drawing against
_ORDER = {("last", "x"): 0, ("last", "y"): 0, ("tracked", "x"): 1,
          ("tracked", "y"): 1, ("tracked", "ext"): 2, ("last", "par"): 3,
          ("last", "perp"): 3, ("last", "angle"): 4}


@dataclass(frozen=True)
class Tracked:
    """A point you rested on or tapped Ctrl over, and what it was."""
    point: tuple
    kind: str = "point"
    exts: tuple = ()     # the ways on out of an end, one per edge ending there


@dataclass(frozen=True, eq=False)
class Guide:
    """A line on the construction plane, in its own coordinates.

    `w` is the height it runs at. The last point's guides keep that point's
    height, as ortho does; a tracked point's run at the height the pick
    would land at, so a line-up changes only the coordinate it shares.
    """
    key: str
    u: float
    v: float
    du: float
    dv: float
    w: float | None
    kind: str          # x, y, ext, par, perp, angle
    source: str        # last, tracked
    name: str          # what lends it, for the label
    anchor: tuple      # the world point it comes from
    ray: bool = False  # an extension runs one way, past the end


@dataclass
class Hit:
    """Where a guide puts the pick, and everything said about it."""
    point: tuple
    kind: str              # tracked, guide, cross, curve, stop
    label: str
    draw: tuple = ()       # (from, to, kind, source) dashed lines to draw
    plumbs: tuple = ()     # (point, foot): where a guide comes down from
    along: tuple | None = None   # (origin, direction) a typed length runs
    measure: str = ""      # what a typed length is measured from, if not
                           # the last point


def label(g: Guide) -> str:
    if g.kind in ("x", "y"):
        axis = g.kind.upper()
        return f"Along {axis}" if g.source == "last" else f"{axis} from {g.name}"
    return {"ext": "Extension", "par": "Parallel",
            "perp": "Perpendicular"}.get(g.kind, g.name)


def _plan(cplane, direction):
    """A world direction as a unit (du, dv) on the plane, or None if it
    stands up out of it."""
    d = np.asarray(direction, float)
    du, dv = float(d @ cplane.xdir), float(d @ cplane.ydir)
    n = math.hypot(du, dv)
    if n < 0.2:
        return None
    return du / n, dv / n


class SmartGuides:
    """The tracked points and the settings, shared by every pane.

    A point tracked in Top is wanted in Front, so this lives with the snap
    index, which every pane already shares.
    """

    def __init__(self, config=None):
        values = dict(DEFAULTS)
        if config is not None:
            stored = config.get("smart_guides", default={}) or {}
            for key, default in DEFAULTS.items():
                if key in stored:
                    try:
                        values[key] = type(default)(stored[key])
                    except (TypeError, ValueError):
                        pass
        self.enabled = values["enabled"]
        self.rest = values["rest"]
        self.rest_ms = values["rest_ms"]
        self.from_last = values["from_last"]
        self.extensions = values["extensions"]
        self.parallels = values["parallels"]
        self.angle_step = values["angle_step"]
        self.max_points = max(1, values["max_points"])
        self.tracked: list[Tracked] = []
        self.borrowed: tuple | None = None   # a direction you rested on
        self.borrowed_edge: tuple | None = None   # the edge it came from
        self.live: Hit | None = None         # what the cursor is on now
        # where the points were tracked: the model, a sheet's paper, or the
        # model through one detail. Their coordinates mean nothing elsewhere.
        self.space = "model"
        self._grip: frozenset = frozenset()

    def settings(self) -> dict:
        return {key: getattr(self, key) for key in DEFAULTS}

    # -- what is tracked ---------------------------------------------------

    def track(self, point, kind: str = "point", ext=None) -> bool:
        """Track a point, or let it go if it is tracked already.

        Returns whether it is tracked now. Past the limit the oldest goes,
        so a long drawing session never fills the view with crosses.
        """
        point = tuple(float(c) for c in point)
        for i, t in enumerate(self.tracked):
            if np.allclose(t.point, point, atol=1e-9):
                del self.tracked[i]
                return False
        # one direction, or one for each edge ending at the point
        ways = np.asarray(ext if ext is not None else (), float).reshape(-1, 3)
        exts = tuple(tuple(float(c) for c in d) for d in ways)
        self.tracked.append(Tracked(point, kind, exts))
        del self.tracked[:-self.max_points]
        return True

    def forget(self, point):
        """Stop tracking a point that has become the last one picked: it
        lends its guides as that now, at its own height."""
        self.tracked = [t for t in self.tracked
                        if not np.allclose(t.point, point, atol=1e-9)]

    def tracked_near(self, camera, width, height, px, py,
                     radius_px: float = POINT_PX):
        """Index of the tracked point under the pixel, or None."""
        if not self.tracked:
            return None
        scr = camera.project(np.array([t.point for t in self.tracked], float),
                             width, height)
        d2 = (scr[:, 0] - px) ** 2 + (scr[:, 1] - py) ** 2
        d2[scr[:, 2] <= 0] = np.inf
        i = int(np.argmin(d2))
        return i if d2[i] <= radius_px ** 2 else None

    def borrow(self, direction, edge=None):
        """Offer an edge's direction from the last point, for the rest of
        the command or until another edge is rested on. `edge` is the
        (start, end) it came from, to show which."""
        self.borrowed = tuple(float(c) for c in direction)
        self.borrowed_edge = (None if edge is None else
                              tuple(tuple(float(c) for c in p) for p in edge))

    def enter(self, space: str):
        """Picking moves to another space; points tracked in the last one go,
        since paper millimetres and model units can't be lined up."""
        if space != self.space:
            self.clear()
            self.space = space

    def clear(self):
        self.tracked = []
        self.borrowed = None
        self.borrowed_edge = None
        self.live = None
        self._grip = frozenset()

    # -- the lines ---------------------------------------------------------

    def guides(self, cplane, base, meeting=()) -> list[Guide]:
        """Every line on offer: the last point's, then the tracked ones'."""
        out: list[Guide] = []
        if base is not None:
            bu, bv, bw = cplane.from_world(base)
            anchor = tuple(float(c) for c in base)
            if self.from_last:
                out.append(Guide("last:x", bu, bv, 1.0, 0.0, bw, "x", "last",
                                 "last point", anchor))
                out.append(Guide("last:y", bu, bv, 0.0, 1.0, bw, "y", "last",
                                 "last point", anchor))
            if self.parallels:
                seen = []
                for i, d in enumerate((self.borrowed, *meeting)):
                    flat = _plan(cplane, d) if d is not None else None
                    if flat is None:
                        continue
                    if any(abs(flat[0] * s[1] - flat[1] * s[0]) < 1e-6
                           for s in seen):
                        continue
                    seen.append(flat)
                    du, dv = flat
                    if self.from_last and (abs(du) > 0.9999
                                           or abs(dv) > 0.9999):
                        continue        # the axes already say this
                    out.append(Guide(f"par:{i}", bu, bv, du, dv, bw, "par",
                                     "last", "Parallel", anchor))
                    out.append(Guide(f"perp:{i}", bu, bv, -dv, du, bw, "perp",
                                     "last", "Perpendicular", anchor))
            step = int(self.angle_step or 0)
            if step > 0:
                for deg in range(step, 180, step):
                    if deg % 90 == 0 and self.from_last:
                        continue
                    a = math.radians(deg)
                    out.append(Guide(f"angle:{deg}", bu, bv, math.cos(a),
                                     math.sin(a), bw, "angle", "last",
                                     f"{deg}°", anchor))
        for t in self.tracked:
            tu, tv, _tw = cplane.from_world(t.point)
            name = NAMES.get(t.kind, "Point")
            out.append(Guide(f"t:{t.point}:x", tu, tv, 1.0, 0.0, None, "x",
                             "tracked", name, t.point))
            out.append(Guide(f"t:{t.point}:y", tu, tv, 0.0, 1.0, None, "y",
                             "tracked", name, t.point))
            for k, way in enumerate(t.exts if self.extensions else ()):
                flat = _plan(cplane, way)
                # an end carrying on along an axis is half of a line the
                # axis guide already draws
                if flat is None or abs(flat[0]) > 0.9999 \
                        or abs(flat[1]) > 0.9999:
                    continue
                out.append(Guide(f"t:{t.point}:ext{k}", tu, tv, *flat, None,
                                 "ext", "tracked", name, t.point, ray=True))
        return out

    # -- the pick ----------------------------------------------------------

    def resolve(self, camera, width, height, px, py, cplane, base,
                meeting=(), edges_near=None, grid_step: float = 0.0,
                plane_w: float = 0.0) -> Hit | None:
        """Where the guides put the pixel, or None to leave it alone.

        `edges_near(radius)` gives the edges near the cursor on screen as
        (start, end) pixel pairs, for a guide meeting a curve. `plane_w` is
        the height the pick lands at when nothing holds it elsewhere.
        """
        if not self.enabled:
            self._grip = frozenset()
            return None
        near = self.tracked_near(camera, width, height, px, py)
        if near is not None:
            t = self.tracked[near]
            self._grip = frozenset()
            return Hit(t.point, "tracked", "Tracked",
                       along=None)
        guides = self.guides(cplane, base, meeting)
        if not guides:
            self._grip = frozenset()
            return None
        origin, direction = camera.ray_through(px, py, width, height)
        origin = np.asarray(origin, float)
        direction = np.asarray(direction, float)
        sight = direction / max(float(np.linalg.norm(direction)), 1e-12)
        on_plane: dict = {}

        def cursor_at(w):
            """The cursor on the plane at height w, in plane coordinates."""
            if w not in on_plane:
                den = float(sight @ cplane.normal)
                if abs(den) < 1e-9:
                    on_plane[w] = None
                else:
                    p0 = cplane.origin + w * cplane.normal
                    s = float((p0 - origin) @ cplane.normal) / den
                    hit = origin + s * sight
                    on_plane[w] = (cplane.from_world(hit)
                                   if s > 0 or camera.projection == "parallel"
                                   else None)
            return on_plane[w]

        rows = []
        pts = []
        for g in guides:
            w = plane_w if g.w is None else g.w
            at = cursor_at(w)
            if at is None:
                continue
            world_dir = g.du * cplane.xdir + g.dv * cplane.ydir
            if abs(float(world_dir @ sight)) > END_ON:
                continue
            t = (at[0] - g.u) * g.du + (at[1] - g.v) * g.dv
            if g.ray and t < 0:
                continue
            rows.append((g, t, w, world_dir))
            pts.append(cplane.to_world(g.u + t * g.du, g.v + t * g.dv, w))
            pts.append(cplane.to_world(g.u, g.v, w))
        if not rows:
            self._grip = frozenset()
            return None
        scr = camera.project(np.array(pts, float), width, height)
        live = []
        for i, (g, t, w, world_dir) in enumerate(rows):
            foot, src = scr[2 * i], scr[2 * i + 1]
            if foot[2] <= 0:
                continue
            gap = math.hypot(foot[0] - px, foot[1] - py)
            if math.hypot(src[0] - px, src[1] - py) < SOURCE_PX:
                continue
            reach = GRIP_PX if g.key in self._grip else CATCH_PX
            if gap <= reach:
                live.append((gap, _ORDER.get((g.source, g.kind), 5), g, t, w,
                             world_dir, foot))
        self._grip = frozenset(row[2].key for row in live)
        if not live:
            return None
        live.sort(key=lambda row: (row[0], row[1]))

        crossing = self._crossing(live, camera, width, height, px, py,
                                  cplane, plane_w, base)
        if crossing is not None:
            return crossing
        gap, _o, g, t, w, world_dir, foot = live[0]
        if edges_near is not None:
            met = self._meets_curve(g, t, w, world_dir, foot, camera, width,
                                    height, px, py, cplane, edges_near,
                                    origin, sight, base)
            if met is not None:
                return met
        if grid_step and grid_step > 0:
            t = self._stepped(g, t, grid_step)
        point = cplane.to_world(g.u + t * g.du, g.v + t * g.dv, w)
        return self._hit(g, point, "guide", label(g), cplane, w, base)

    def _hit(self, g, point, kind, text, cplane, w, base, others=()):
        """The Hit for a pick on guide g (and any others crossing it)."""
        draw, plumbs = [], []
        for each in (g, *others):
            ew = w if each.w is None else each.w
            start = cplane.to_world(each.u, each.v, ew)
            draw.append((start, point, each.kind, each.source))
            if not np.allclose(start, each.anchor, atol=1e-9):
                plumbs.append((each.anchor, start))
        along, measure = None, ""
        if not others:
            p = np.asarray(point, float)
            if g.source == "tracked" and kind == "guide":
                start = np.asarray(cplane.to_world(g.u, g.v, w), float)
                d = p - start
                if np.linalg.norm(d) > 1e-9:
                    along = (tuple(start), tuple(d / np.linalg.norm(d)))
                    measure = f"from {g.name}"
            elif base is not None:
                d = p - np.asarray(base, float)
                if np.linalg.norm(d) > 1e-9:
                    along = (tuple(float(c) for c in base),
                             tuple(d / np.linalg.norm(d)))
        return Hit(tuple(float(c) for c in point), kind, text, tuple(draw),
                   tuple(plumbs), along, measure)

    def _crossing(self, live, camera, width, height, px, py, cplane,
                  plane_w, base):
        best = None
        for i in range(len(live)):
            for j in range(i + 1, len(live)):
                a, b = live[i][2], live[j][2]
                if np.allclose(a.anchor, b.anchor, atol=1e-9):
                    continue        # a point's own guides cross at the point
                den = a.du * b.dv - a.dv * b.du
                if abs(den) < 1e-9:
                    continue
                wu, wv = b.u - a.u, b.v - a.v
                s = (wu * b.dv - wv * b.du) / den
                r = (wu * a.dv - wv * a.du) / den
                if (a.ray and s < 0) or (b.ray and r < 0):
                    continue
                w = a.w if a.w is not None else (b.w if b.w is not None
                                                 else plane_w)
                point = cplane.to_world(a.u + s * a.du, a.v + s * a.dv, w)
                scr = camera.project(np.array([point], float), width,
                                     height)[0]
                if scr[2] <= 0:
                    continue
                gap = math.hypot(scr[0] - px, scr[1] - py)
                if gap <= CROSS_PX and (best is None or gap < best[0]):
                    best = (gap, a, b, point, w)
        if best is None:
            return None
        _gap, a, b, point, w = best
        # named in the order the guides rank: the last point's first
        if _ORDER.get((b.source, b.kind), 5) < _ORDER.get((a.source, a.kind), 5):
            a, b = b, a
        return self._hit(a, point, "cross", f"{label(a)} · {label(b)}",
                         cplane, w, base, others=(b,))

    def _meets_curve(self, g, t, w, world_dir, foot, camera, width, height,
                     px, py, cplane, edges_near, origin, sight, base):
        """Where guide g crosses an edge on screen near the cursor."""
        segs = edges_near(CURVE_PX)
        if not segs:
            return None
        here = np.asarray(cplane.to_world(g.u + t * g.du, g.v + t * g.dv, w))
        ahead = here + world_dir
        line = camera.project(np.array([here, ahead], float), width, height)
        p, u = line[0, :2], line[1, :2] - line[0, :2]
        if float(u @ u) < 1e-12:
            return None
        best = None
        for sa, sb in segs:
            q = np.asarray(sa, float)[:2]
            v = np.asarray(sb, float)[:2] - q
            den = u[0] * v[1] - u[1] * v[0]
            if abs(den) < 1e-9 * (math.hypot(*u) * math.hypot(*v) + 1.0):
                continue
            wq = q - p
            r = (wq[0] * u[1] - wq[1] * u[0]) / den
            if r < -1e-9 or r > 1 + 1e-9:
                continue
            at = q + r * v
            gap = math.hypot(at[0] - px, at[1] - py)
            if gap <= CURVE_PX and (best is None or gap < best[0]):
                best = (gap, at)
        if best is None:
            return None
        ro, rd = camera.ray_through(float(best[1][0]), float(best[1][1]),
                                    width, height)
        s = _closest(np.asarray(ro, float), np.asarray(rd, float), here,
                     world_dir)
        if s is None:
            return None
        point = here + s * world_dir
        if g.ray and float((point - np.asarray(g.anchor)) @ world_dir) < 0:
            return None
        return self._hit(g, tuple(point), "curve", f"{label(g)} · on curve",
                         cplane, w, base)

    @staticmethod
    def _stepped(g, t, step):
        """t moved to the grid: the free coordinate of an axis guide lands
        on a grid line, and any other guide steps out from its own point."""
        if g.kind == "x":
            return round((g.u + t) / step) * step - g.u
        if g.kind == "y":
            return round((g.v + t) / step) * step - g.v
        return round(t / step) * step

    # -- a held direction ----------------------------------------------------

    def stop_on(self, camera, width, height, px, py, base, unit, at,
                cplane=None):
        """Where a held line draws level with a tracked point.

        A pick held to one line (Tab, ortho, the Ctrl+click elevator, a
        command's own guide) can't go to a tracked point, so what it is
        offered are the spots on its line level with one: where the line
        reaches the point's height (the elevator at a corner's height), and
        where it crosses the point's X or Y guide. `at` is where the cursor
        has got to along the line.
        """
        if not self.enabled or not self.tracked:
            return None
        cplane = cplane or _WORLD
        base = np.asarray(base, float)
        unit = np.asarray(unit, float)
        unit = unit / max(float(np.linalg.norm(unit)), 1e-12)
        here = camera.project(np.asarray(at, float)[None], width, height)[0]
        if here[2] <= 0:
            return None
        du, dv, dw = (float(unit @ cplane.xdir), float(unit @ cplane.ydir),
                      float(unit @ cplane.normal))
        bu, bv, bw = cplane.from_world(base)
        best = None
        for t in self.tracked:
            tu, tv, tw = cplane.from_world(t.point)
            ways = []
            if abs(dw) > 1e-6:
                ways.append(((tw - bw) / dw, "stop"))   # the point's height
            if abs(du) > 1e-6:
                ways.append(((tu - bu) / du, "y"))      # across its Y guide
            if abs(dv) > 1e-6:
                ways.append(((tv - bv) / dv, "x"))      # across its X guide
            for s, kind in ways:
                if abs(s) < 1e-9:
                    continue
                stop = base + s * unit
                scr = camera.project(stop[None], width, height)[0]
                if scr[2] <= 0:
                    continue
                gap = math.hypot(scr[0] - here[0], scr[1] - here[1])
                if gap <= CATCH_PX and (best is None or gap < best[0]):
                    best = (gap, t, stop, kind)
        if best is None:
            return None
        _gap, t, stop, kind = best
        point = tuple(float(c) for c in stop)
        start, plumbs = t.point, ()
        if kind != "stop":
            # the guide runs on the plane at the line's height there
            _su, _sv, sw = cplane.from_world(stop)
            tu, tv, _tw = cplane.from_world(t.point)
            start = cplane.to_world(tu, tv, sw)
            if not np.allclose(start, t.point, atol=1e-9):
                plumbs = ((t.point, start),)
        return Hit(point, "stop", f"Level with {NAMES.get(t.kind, 'Point')}",
                   draw=((start, point, kind, "tracked"),), plumbs=plumbs)


def _closest(o, d, p, u):
    """Parameter along the line p + s*u nearest the ray o + t*d."""
    w0 = o - p
    a, b, c = float(d @ d), float(d @ u), float(u @ u)
    dd, e = float(d @ w0), float(u @ w0)
    den = a * c - b * b
    if abs(den) < 1e-12:
        return None
    return (a * e - b * dd) / den
