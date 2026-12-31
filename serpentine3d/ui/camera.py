"""Orbit camera, Z-up (Rhino convention)."""

from __future__ import annotations

import math
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np

from ..utils.math3d import look_at, normalize, ortho, perspective

Z_UP = np.array([0.0, 0.0, 1.0])


def drag_action(projection: str, shift: bool, ctrl: bool = False) -> str:
    """Which navigation a nav-button drag performs: "orbit", "pan" or "zoom".

    A plain drag orbits in perspective and pans in a parallel (orthographic)
    view, so a Top view drags-to-pan like a drawing. Shift pans, wherever
    you are. Ctrl zooms, as in Rhino, where the three chords on the orbit
    button are drag, Shift and Ctrl for orbit, pan and zoom. Ctrl+Shift
    orbits from anywhere, and is the only way to swing an ortho view round:
    Shift alone used to do it, but Shift is held for so much else while you
    draw that Top kept turning into an axonometric view by accident."""
    if ctrl:
        return "orbit" if shift else "zoom"
    if projection == "parallel" or shift:
        return "pan"
    return "orbit"


def drag_pans(projection: str, shift: bool, ctrl: bool = False) -> bool:
    """Whether a nav-button drag pans; see drag_action."""
    return drag_action(projection, shift, ctrl) == "pan"


# Frame guides: the picture's width over its height, by the name it goes by.
FRAME_ASPECTS = {
    "2.39": 2.39, "1.85": 1.85, "16:9": 16 / 9, "4:3": 4 / 3,
    "Off": None,
}

# cinema sensor presets: (width, height) in millimetres
SENSORS = {
    "Super35": (24.89, 18.66),
    "FullFrame": (36.0, 24.0),
    "Alexa LF": (36.70, 25.54),
    "Super16": (12.52, 7.42),
    "65mm": (52.48, 23.01),
    "IMAX": (70.41, 52.63),
}


# (azimuth, elevation) for each view you can ask for by name. Detail views on
# a layout read the same table, so a name means the same angle wherever it is
# used — see commands/drafting.py.
STANDARD_VIEWS = {
    "perspective": (math.radians(-60), math.radians(30)),
    "top": (math.radians(-90), math.radians(89.9)),
    "bottom": (math.radians(-90), math.radians(-89.9)),
    "front": (math.radians(-90), 0.0),
    "back": (math.radians(90), 0.0),
    "right": (0.0, 0.0),
    "left": (math.radians(180), 0.0),
    # Halfway between front and right, tilted by the one angle that
    # foreshortens all three axes equally: atan(1/sqrt(2)), about 35.26
    # degrees. That is what makes it isometric rather than just a corner
    # view — the three edges at the near corner of a cube come out the same
    # length and 120 degrees apart, so you can measure along all of them.
    "isometric": (math.radians(-45), math.atan(1.0 / math.sqrt(2.0))),
}

#: The corners an isometric view can look from, as azimuths; the tilt is
#: the isometric one from every corner. Front right is the one above.
ISO_CORNERS = {
    "front right": math.radians(-45), "front left": math.radians(-135),
    "back left": math.radians(135), "back right": math.radians(45),
}


def iso_corner_named(word: str) -> str | None:
    """The corner a typed word means: "backleft", "back-left", "bl", or
    as much of one as says which. None when it says none, or two."""
    w = "".join(c for c in word.lower() if c.isalpha())
    if not w:
        return None
    squashed = {c.replace(" ", ""): c for c in ISO_CORNERS}
    if w in squashed:
        return squashed[w]
    initials = {"".join(p[0] for p in c.split()): c for c in ISO_CORNERS}
    if w in initials:
        return initials[w]
    hits = [c for s, c in squashed.items() if s.startswith(w)]
    return hits[0] if len(hits) == 1 else None


def projection_for(name: str) -> str:
    """The named axis views are orthographic; only Perspective foreshortens."""
    return "perspective" if name == "perspective" else "parallel"


# How far a swipe has to travel before it counts as one, in pixels. Small
# enough to feel like a flick, big enough that a click with a shaky hand
# does not throw the view somewhere.
SWIPE_MIN_PX = 12.0

# Which named view stands on which axis, as (positive, negative) per column
# of the eye direction. Read off STANDARD_VIEWS: front is azimuth -90, so
# the eye is out at -Y and looking back at the model.
_AXIS_NAMES = (("right", "left"), ("back", "front"), ("top", "bottom"))


def axis_view_after_swipe(azimuth: float, elevation: float,
                          dx_px: float, dy_px: float,
                          threshold: float = SWIPE_MIN_PX) -> str | None:
    """Which axis view a swipe from this pose lands on, or None if too short.

    A quarter turn the way the drag went, then whichever axis is nearest.
    The turn is about the camera's own up and right rather than about world
    Z, so a sideways swipe still goes somewhere from a Top view, where the
    world axis would be the one you are looking straight down.

    The direction follows `orbit`, which the mouse has already taught: drag
    right and the model turns right, so you end up on its left side.
    """
    if max(abs(dx_px), abs(dy_px)) < threshold:
        return None

    ce = math.cos(elevation)
    eye = np.array([ce * math.cos(azimuth), ce * math.sin(azimuth),
                    math.sin(elevation)])
    fwd = -eye
    cross = np.cross(fwd, Z_UP)
    if np.linalg.norm(cross) < 1e-6:
        right = np.array([-math.sin(azimuth), math.cos(azimuth), 0.0])
    else:
        right = normalize(cross)
    up = np.cross(right, fwd)

    if abs(dx_px) >= abs(dy_px):
        axis, angle = up, -math.copysign(math.pi / 2, dx_px)
    else:
        axis, angle = right, -math.copysign(math.pi / 2, dy_px)

    # Rodrigues, for the one rotation in this file that is not a matrix.
    c, s = math.cos(angle), math.sin(angle)
    turned = (eye * c + np.cross(axis, eye) * s
              + axis * float(np.dot(axis, eye)) * (1.0 - c))

    i = int(np.argmax(np.abs(turned)))
    return _AXIS_NAMES[i][0 if turned[i] >= 0 else 1]


def pose_between(start: tuple[float, float], end: tuple[float, float],
                 t: float) -> tuple[float, float]:
    """(azimuth, elevation) a fraction `t` of the way from one to the other.

    The pair, rather than the eye direction, because azimuth is also what a
    Top view is rolled to: coming to Top from Right there is a quarter turn
    of roll to make up, and spreading it over the flight arrives with the
    plan the right way up instead of popping it round at the end.

    Azimuth goes the short way, which is the way you swiped: a swipe turns
    ninety degrees plus at most forty-five of snap, so the long way round is
    never the way you came. Exactly half a turn apart there is no shorter
    way and no gesture to follow, so it picks one and is consistent.
    """
    az0, el0 = start
    az1, el1 = end
    turn = (az1 - az0 + math.pi) % (2.0 * math.pi) - math.pi
    return az0 + turn * t, el0 + (el1 - el0) * t


def eased(t: float) -> float:
    """Away quickly, into the view gently. It is the easing rather than the
    motion that reads as a turn rather than a lurch."""
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def _corners(bounds) -> np.ndarray:
    """The eight corners of a ((x,y,z),(x,y,z)) box, as an (8, 3) array."""
    lo, hi = (np.asarray(c, float) for c in bounds)
    return np.array([(x, y, z) for x in (lo[0], hi[0])
                     for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])


_ZOOM_FACTOR = 0.88
_MIN_DISTANCE = 1e-6


def _zoom_distance(distance, steps):
    # The floor is numerical, not ergonomic: 0.01 stopped a
    # millimetre-scale detail from ever filling the frame (GitHub #5).
    return max(_MIN_DISTANCE, min(distance * math.pow(_ZOOM_FACTOR, steps), 1e9))


@dataclass
class _Dolly:
    """One continuous zoom at a subject or through open space.

    Measure travel from the start, so reversing a run or splitting it into
    smaller wheel events follows the same curve. No world positions are
    replayed: the cursor still steers when backing out.
    """
    start: float             # orbit radius before acquiring the subject
    depth: float | None      # subject's forward depth, None in open space
    floor: float             # orbit radius where walking begins
    steps: float = 0.0

    def continues(self, depth, radius):
        """A subject we are already approaching stays on the orbit plane."""
        if depth is None or self.depth is None:
            return depth is self.depth
        return math.isclose(depth, radius, rel_tol=1e-6)

    def at(self, steps):
        """Orbit radius and forward travel after this many notches."""
        if steps <= 0:
            return self.start, 0.0
        scale = self.depth if self.depth is not None else max(self.start, self.floor)
        if self.floor > 0:
            transition = math.log(self.floor / scale, _ZOOM_FACTOR)
            if steps > transition:
                stride = self.floor * (1 - _ZOOM_FACTOR)
                travel = scale - self.floor + stride * (steps - transition)
                return self.floor, travel
        radius = _zoom_distance(scale, steps)
        return radius, scale - radius

    def advance(self, steps):
        """Return the new radius and signed travel over this part of the run."""
        _, before = self.at(self.steps)
        self.steps += steps
        if self.steps < 1e-10:
            self.steps = 0.0  # accumulated fractional notches
        elif not self.floor and steps > 0:
            # Discard forward input beyond the numerical zoom limit so
            # the first backward notch moves away immediately.
            scale = self.start if self.depth is None else self.depth
            limit = math.log(_MIN_DISTANCE / scale, _ZOOM_FACTOR)
            self.steps = min(self.steps, max(0.0, limit))
        radius, after = self.at(self.steps)
        return radius, after - before


class Camera:
    def __init__(self):
        self.target = np.zeros(3)
        self.distance = 60.0
        self.azimuth = math.radians(-60.0)     # around +Z from +X
        self.elevation = math.radians(30.0)    # from XY plane
        self.fov = 45.0
        self.sensor_name = "Super35"
        self.projection = "perspective"        # or "parallel" (orthographic)
        self.scene_bounds = None               # ((x,y,z),(x,y,z)); clip_planes
        self.drawing_bounds = None             # the same, without the grid
        self._boxes = None                     # centres and half sizes
        self._dollies = deque(maxlen=64)       # one entry per change of subject
        self._dolly_pose = None
        self._vp_cache = None                  # see _view_proj
        self._eye = None                       # (side, ratio); see as_eye

    @property
    def sensor(self) -> tuple[float, float]:
        return SENSORS.get(self.sensor_name, SENSORS["Super35"])

    @property
    def focal_length(self) -> float:
        """Lens focal length (mm) equivalent to the current vertical fov."""
        h = self.sensor[1]
        return h / (2.0 * math.tan(math.radians(self.fov) / 2))

    def set_focal_length(self, mm: float):
        h = self.sensor[1]
        self.fov = math.degrees(2.0 * math.atan(h / (2.0 * float(mm))))

    # -- pose ---------------------------------------------------------------

    @property
    def position(self) -> np.ndarray:
        ce = math.cos(self.elevation)
        direction = np.array([
            ce * math.cos(self.azimuth),
            ce * math.sin(self.azimuth),
            math.sin(self.elevation),
        ])
        return self.target + direction * self.distance

    def view_matrix(self) -> np.ndarray:
        # near the poles the Z up vector degenerates; lean on azimuth
        if abs(math.cos(self.elevation)) < 1e-3:
            sign = 1.0 if math.sin(self.elevation) > 0 else -1.0
            up = np.array([-math.cos(self.azimuth) * sign,
                           -math.sin(self.azimuth) * sign, 0.0])
        else:
            up = Z_UP
        view = look_at(self.position, self.target, up)
        if self._eye is None:
            return view
        side, ratio = self._eye
        half = 0.5 * ratio * self.distance
        if self.projection == "parallel":
            # No perspective to shift, so the eye turns about the target
            # (which sits at -distance on the view's Z) instead.
            angle = -side * math.atan2(half, self.distance)
            c, s = math.cos(angle), math.sin(angle)
            turn = np.eye(4)
            turn[0, 0], turn[0, 2], turn[2, 0], turn[2, 2] = c, s, -s, c
            to, back = np.eye(4), np.eye(4)
            to[2, 3], back[2, 3] = self.distance, -self.distance
            return back @ turn @ to @ view
        step = np.eye(4)
        step[0, 3] = -side * half
        return step @ view

    def set_drawing_boxes(self, boxes):
        """Keep the gaps between objects as well as the drawing's extent."""
        self._vp_cache = None  # a gap can change without moving the outer box
        if not len(boxes):
            self._boxes = self.drawing_bounds = None
            return
        lo, hi = np.asarray(boxes, float).transpose(1, 0, 2)
        self._boxes = (np.asfortranarray((lo + hi) / 2),
                       np.asfortranarray((hi - lo) / 2))
        self.drawing_bounds = tuple(lo.min(axis=0)), tuple(hi.max(axis=0))

    def clearance(self, eye) -> float:
        """Conservative distance to geometry. Inside any box we know nothing."""
        if self._boxes is None:
            return 0.0
        centres, half = self._boxes
        gaps = np.maximum(np.abs(centres - eye) - half, 0)
        return math.sqrt(float(np.einsum("ij,ij->i", gaps, gaps).min()))

    def boxes_at(self, px, py, width, height, radius):
        """Indices of drawing boxes that can touch a square about a pixel.

        Test the four sides of the narrow frustum directly. Projecting all
        eight corners of every box on every notch stalls large drawings.
        """
        if self._boxes is None:
            return ()
        centres, half = self._boxes
        mvp, _, _ = self._view_proj(width, height)
        keep = np.ones(len(centres), bool)
        for row, pixel, span in ((0, px, max(width, 1)),
                                 (1, height - py, max(height, 1))):
            offset = mvp[row] - (2 * pixel / span - 1) * mvp[3]
            pad = 2 * radius / span * mvp[3]
            for plane in (pad + offset, pad - offset):
                # The furthest corner along this plane's inward normal.
                n = plane[:3]
                reach = (np.einsum("ij,j->i", centres, n)
                         + np.einsum("ij,j->i", half, np.abs(n)))
                keep &= reach + plane[3] >= 0
        return np.flatnonzero(keep)

    def clip_planes(self) -> tuple[float, float]:
        """Near and far planes wrapped around the scene, not the zoom.

        They were derived from `distance` alone — near floored at an absolute
        0.01 and far at `distance * 100 + 1000` — which reads as sensible
        until someone zooms in on a small detail of a big model: `distance`
        shrinks, the far plane collapses to a bubble around the detail, and
        the rest of the model vanishes (GitHub #5, "exclusion" through the
        translator). The viewport keeps `scene_bounds` current; with it the
        far plane reaches the farthest corner wherever the camera stands,
        and the near plane scales with the zoom instead of stopping at a
        floor a millimetre-scale detail can never fit inside. The old
        arithmetic stays as the fallback for a camera no one told about a
        scene.
        """
        d = self.distance
        if self.scene_bounds is None:
            if self.projection == "parallel":
                depth = d * 100.0 + 1000.0
                return d - depth, d + depth
            return max(d * 0.001, 0.01), d * 100.0 + 1000.0

        corners = _corners(self.scene_bounds)
        eye = self.position

        if self.projection == "parallel":
            # Depth along the view direction; negative is fine in ortho, a
            # corner behind the eye plane still projects. Around the drawing
            # alone: a slab spreads its 24 bits of depth evenly, and one
            # stretched back to a grid at the world's origin from a model
            # 6,200 km out sorted faces in steps of 0.4 units. What falls
            # outside it, the grid and some overlays, the viewport keeps by
            # clamping depth instead (Viewport._paint_frame).
            if self.drawing_bounds is not None:
                corners = _corners(self.drawing_bounds)
            fwd = normalize(self.target - eye)
            depths = (corners - eye) @ fwd
            span = float(depths.max() - depths.min())
            pad = max(span * 0.05, d * 0.05, 1.0)
            return float(depths.min()) - pad, float(depths.max()) + pad

        # Euclidean distance bounds depth along any forward, so the plane
        # holds however the camera turns about its target.
        farthest = float(np.linalg.norm(corners - eye, axis=1).max())
        far = max(farthest * 1.05, d * 1.05, 1e-3)
        # Proportional to the zoom, but never so deep a ratio that the
        # depth buffer runs out of teeth across the drawing. The drawing's
        # reach, not the grid's: the grid writes no depth, and one left at
        # the world's origin while the model sits 6,200 km out held the
        # near plane 6.5 m from the eye, past anything zoomed in on.
        reach = far
        if self.drawing_bounds is not None:
            drawn = _corners(self.drawing_bounds)
            reach = max(float(np.linalg.norm(drawn - eye, axis=1).max())
                        * 1.05, d * 1.05, 1e-3)
        # Even a saved view can have its pivot almost at the eye in an
        # empty street (#277). Use a small fraction of *known empty* space
        # for depth precision, falling back to the old budget up close.
        near = max(d * 0.001, reach * 1e-6, self.clearance(eye) * 0.05)
        return near, far

    def proj_matrix(self, width: int, height: int) -> np.ndarray:
        aspect = width / max(height, 1)
        near, far = self.clip_planes()
        if self.projection == "parallel":
            # match the perspective scale at the target plane, so switching
            # projection and zooming (distance) stay visually consistent
            half_h = self.distance * math.tan(math.radians(self.fov) / 2)
            half_w = half_h * aspect
            return ortho(-half_w, half_w, -half_h, half_h, near, far)
        proj = perspective(self.fov, aspect, near, far)
        if self._eye is not None:
            # Off-axis: shift the eye's frustum back over the target, so
            # what sits there lands where the centre camera puts it.
            side, ratio = self._eye
            proj[0] += proj[0, 0] * side * 0.5 * ratio * proj[3]
        return proj

    @contextmanager
    def as_eye(self, side: int, ratio: float):
        """Be one eye of a stereo pair for the matrices asked for inside.

        `side` is -1 for the left eye and 1 for the right; the eyes stand
        `ratio` of the viewing distance apart, so the depth holds as the
        camera zooms. Both look the way the camera does, their frustums
        shifted so the target stays where it was: it lands on the screen
        plane, nearer things come out of it and farther ones sink in.
        Turning the eyes in towards the target would tilt their pictures
        apart and give off-centre points a vertical offset as well, which
        is what makes toe-in stereo tiring. Only the matrices change; the
        camera's `position`, which picking and sorting use, stays put.
        """
        self._eye = (side, float(ratio))
        try:
            yield self
        finally:
            self._eye = None

    def right_up(self) -> tuple[np.ndarray, np.ndarray]:
        fwd = normalize(self.target - self.position)
        cross = np.cross(fwd, Z_UP)
        if np.linalg.norm(cross) < 1e-6:
            # looking along Z: limit of cross(fwd, Z) as elevation -> pole
            right = np.array([-math.sin(self.azimuth),
                              math.cos(self.azimuth), 0.0])
        else:
            right = normalize(cross)
        up = np.cross(right, fwd)
        return right, up

    # -- interaction ----------------------------------------------------------

    def orbit(self, dx_px: float, dy_px: float):
        self.azimuth -= dx_px * 0.008
        self.elevation += dy_px * 0.008
        limit = math.radians(89.9)
        self.elevation = max(-limit, min(limit, self.elevation))

    def pan(self, dx_px: float, dy_px: float, viewport_h: int):
        right, up = self.right_up()
        scale = 2.0 * self.distance * math.tan(math.radians(self.fov) / 2)
        per_px = scale / max(viewport_h, 1)
        self.target += (-dx_px * right + dy_px * up) * per_px

    def zoom_drag(self, dy_px: float):
        """Zoom by a vertical drag. Push the mouse away (up the screen, so a
        negative dy) and the camera comes closer, as in Rhino. Forty pixels
        is one wheel notch, so a drag across the window is a decent spin of
        the wheel and a nudge is a nudge."""
        self.zoom(-dy_px / 40.0)

    def zoom(self, steps: float):
        self.distance = _zoom_distance(self.distance, steps)

    def _walking_radius(self, eye):
        """Limit the stride to the smaller of scene scale and local space."""
        if self.drawing_bounds is None:
            return 0.0
        lo, hi = self.drawing_bounds
        scale = 0.01 * float(np.linalg.norm(np.subtract(hi, lo)))
        # Inside a box (e.g. a whole building stored as one mesh) a distant
        # outlier mustn't launch us away from a tiny detail.
        return max(_MIN_DISTANCE, min(scale, self.clearance(eye) or self.distance))

    def dolly(self, steps, direction, depth):
        """Move along a perspective ray, keeping its pixel fixed (#277).

        A hit sets the orbit plane at the subject. In a gap the eye eases
        in, then carries the pivot along at a steady pace. Back out over
        those same scales before resuming ordinary exponential zoom.
        """
        eye = self.position
        forward = normalize(self.target - eye)
        runs = self._dollies
        if self._dolly_pose != (tuple(self.target), self.distance):
            runs.clear()  # a pan, fit or other move started a new view

        if steps > 0 and (not runs or not runs[-1].continues(depth, self.distance)):
            floor = self._walking_radius(eye) if depth is None else 0.0
            runs.append(_Dolly(self.distance, depth, floor))

        # One trackpad event can back out across several changes of subject.
        travel = 0.0
        while steps and runs:
            run = runs[-1]
            change = max(steps, -run.steps)
            self.distance, moved = run.advance(change)
            travel += moved
            steps -= change
            if not run.steps:
                runs.pop()
        if steps < 0:
            before = self.distance
            self.zoom(steps)
            travel += before - self.distance
        eye = eye + direction * (travel / np.dot(direction, forward))
        self.target = eye + self.distance * forward
        self._dolly_pose = tuple(self.target), self.distance

    def zoom_extents(self, bbox: tuple | None, aspect: float = 1.0):
        """Pull back until the box just fills the frame.

        It used to frame the sphere around the box in the vertical field of
        view, then back off another 15%. All three parts of that gave away
        room: the sphere around a box is half its diagonal where the box on
        screen is only about half its height, the window is wider than it is
        tall so the sides went unused, and the 15% came on top of both. A
        wide flat model — a set, a floor plan, most of what anyone zooms to —
        came back filling under half the frame in each direction, so a
        quarter of the picture.

        So measure the box instead of a sphere around it: put the eight
        corners on the camera's own axes and take the distance at which the
        outermost one lands on the edge, sideways and up-down separately.
        `aspect` is the window's width over its height; the default of 1
        assumes a square window, which only ever leaves room spare.
        """
        if bbox is None:
            # As much as a new camera shows from 60 away, at any lens.
            self.target = np.zeros(3)
            self.distance = (60.0 * math.tan(math.radians(45.0) / 2)
                             / math.tan(math.radians(self.fov) / 2))
            return
        mn, mx = np.asarray(bbox[0], float), np.asarray(bbox[1], float)
        self.target = (mn + mx) / 2
        half = (mx - mn) / 2

        # A hair inside the edge, so the outermost face is not sitting on the
        # boundary pixel and clipped by rounding.
        t = math.tan(math.radians(self.fov) / 2) / 1.03
        t_side = t * max(float(aspect), 1e-3)

        # A point, or something else with no size: nothing to fill the frame
        # with, so stand off as if it were a unit sphere. Measured against
        # where it is rather than against zero — a single vertex comes back
        # as a box a ten-millionth wide, and out at survey coordinates the
        # slack in a bounding box is bigger still.
        if not np.any(half > 1e-6 * max(1.0, float(np.abs(self.target).max()))):
            self.distance = 1.0 / math.sin(math.radians(self.fov) / 2)
            return

        signs = np.array([(x, y, z) for x in (-1, 1)
                          for y in (-1, 1) for z in (-1, 1)], float)
        pts = signs * half
        right, up = self.right_up()
        fwd = normalize(self.target - self.position)   # away from the eye
        across, high, deep = pts @ right, pts @ up, pts @ fwd

        if self.projection == "parallel":
            # No foreshortening, so depth does not enter it — the frame is
            # distance x tan(fov/2) either side, by proj_matrix.
            dist = max(np.abs(high).max() / t, np.abs(across).max() / t_side)
        else:
            # A corner sits on the edge when its offset equals its depth
            # times the tangent; a near corner therefore needs more room
            # than a far one, hence subtracting its depth.
            dist = max((np.abs(high) / t - deep).max(),
                       (np.abs(across) / t_side - deep).max())
        self.distance = max(float(dist), 1e-3)

    def set_standard_view(self, name: str):
        if name not in STANDARD_VIEWS:
            raise ValueError(f"Unknown view '{name}'")
        self.azimuth, self.elevation = STANDARD_VIEWS[name]
        self.projection = projection_for(name)

    # -- where the view is, as something you can keep -------------------------

    def state(self) -> dict:
        """Everything about where this camera is looking from, copied out.

        Plain numbers, so it survives being written to a file as a named
        view and being held in a pane's view history at the same time. The
        target is copied rather than referred to: it is a numpy array that
        the next pan writes straight through, and a view you cannot go back
        to is not worth keeping.
        """
        return {
            "target": [float(c) for c in self.target],
            "distance": float(self.distance),
            "azimuth": float(self.azimuth),
            "elevation": float(self.elevation),
            "fov": float(self.fov),
            "sensor": self.sensor_name,
            "projection": self.projection,
        }

    def restore(self, state: dict):
        """Look from where `state` was looking from."""
        self.target = np.asarray(state["target"], float)
        self.distance = state["distance"]
        self.azimuth = state["azimuth"]
        self.elevation = state["elevation"]
        self.fov = state.get("fov", self.fov)
        self.sensor_name = state.get("sensor", self.sensor_name)
        self.projection = state.get("projection", "perspective")

    # -- picking ----------------------------------------------------------------

    def ray_through(self, px: float, py: float, width: int,
                    height: int) -> tuple[np.ndarray, np.ndarray]:
        """World-space ray (origin, direction) through a pixel."""
        x_ndc = (2.0 * px / max(width, 1)) - 1.0
        y_ndc = 1.0 - (2.0 * py / max(height, 1))
        aspect = width / max(height, 1)
        fwd = normalize(self.target - self.position)
        right, up = self.right_up()
        if self.projection == "parallel":
            # parallel rays: shared direction, origin spread over the view plane
            half_h = self.distance * math.tan(math.radians(self.fov) / 2)
            origin = (self.position + right * (x_ndc * half_h * aspect)
                      + up * (y_ndc * half_h))
            return origin, fwd
        tan_f = math.tan(math.radians(self.fov) / 2)
        direction = normalize(
            fwd + right * (x_ndc * tan_f * aspect) + up * (y_ndc * tan_f))
        return self.position.copy(), direction

    def _view_proj(self, width: int, height: int) -> tuple:
        """Cached (view-projection, position, forward) for the current pose.

        Picking projects every object's bounds to the screen to decide what
        the ray need not be tested against, so this is asked for once per
        object — thousands of times between two camera moves, for the same
        answer. Rebuilding it each time meant two `np.cross` calls per
        object inside `look_at`, which is where the click time went.

        The key is read straight off the pose rather than bumped by a
        setter, so it cannot outlive a move it did not hear about: every
        field here is public and callers do assign to them directly.
        """
        bounds, drawn = self.scene_bounds, self.drawing_bounds
        key = (width, height, self.projection, self.fov, self.distance,
               self.azimuth, self.elevation, tuple(self.target), self._eye,
               None if bounds is None else (tuple(bounds[0]),
                                            tuple(bounds[1])),
               None if drawn is None else (tuple(drawn[0]),
                                           tuple(drawn[1])))
        cached = self._vp_cache
        if cached is None or cached[0] != key:
            pos = self.position
            cached = (key,
                      self.proj_matrix(width, height) @ self.view_matrix(),
                      pos, normalize(self.target - pos))
            self._vp_cache = cached
        return cached[1], cached[2], cached[3]

    def project(self, points: np.ndarray, width: int,
                height: int, clipped: bool = True) -> np.ndarray:
        """World points (N,3) -> pixel coords + depth (N,3): x_px, y_px, w.

        `clipped` is nothing to a camera, which shows the whole window; it is
        here because a detail is asked the same question and does have an edge
        to fall off, and both have to answer the same call.
        """
        n = len(points)
        hom = np.hstack([points, np.ones((n, 1))])
        mvp, pos, fwd = self._view_proj(width, height)
        clip = hom @ mvp.T
        w = clip[:, 3:4]
        w_safe = np.where(np.abs(w) < 1e-9, 1e-9, w)
        ndc = clip[:, :3] / w_safe
        out = np.empty((n, 3))
        out[:, 0] = (ndc[:, 0] + 1) * 0.5 * width
        out[:, 1] = (1 - ndc[:, 1]) * 0.5 * height
        if self.projection == "parallel":
            # w is a constant 1 in parallel projection, so the "in front of
            # camera" sign must come from the forward distance instead
            out[:, 2] = (np.asarray(points, float) - pos) @ fwd
        else:
            out[:, 2] = w[:, 0]
        return out


class ViewHistory:
    """Where a pane's view has been, so you can go back to it.

    Rhino's UndoView and RedoView. It is separate from the drawing's undo
    because nothing about the drawing changed: an orbit that went too far
    leaves the model exactly as it was, and taking back the last edit is no
    help at all when what you want is the camera you had a second ago.

    One entry per gesture, not per frame. A drag that turns the model right
    round is one thing you did, so it is one step back, and the pane decides
    where a gesture ends before it records anything here.
    """

    def __init__(self, limit: int = 64):
        self._back: list[dict] = []
        self._fwd: list[dict] = []
        self._limit = limit

    def record(self, state: dict):
        """Remember somewhere the view has been."""
        if self._back and self._back[-1] == state:
            return
        self._back.append(state)
        del self._back[:-self._limit]
        self._fwd.clear()

    def undo(self, now: dict) -> dict | None:
        """Where to go back to from `now`, or None if there is nowhere."""
        if not self._back:
            return None
        self._fwd.append(now)
        return self._back.pop()

    def redo(self, now: dict) -> dict | None:
        """Where to go forward to from `now`, or None if there is nowhere."""
        if not self._fwd:
            return None
        self._back.append(now)
        return self._fwd.pop()
