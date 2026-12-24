"""The weights openNURBS gives a Sub-D's smooth edges where they end at a
crease, a dart or a corner (ON_SubDSectorType), shared by the engine
(core/subd.py), which subdivides by them as Rhino does, and the .3dm
writer (fileio/rhino_subd_archive.py), which writes them for Rhino.

A smooth edge's subdivision point weights its tagged end by w instead of
Catmull-Clark's one half: w = 1/2 + cos(theta)/3, clamped to [1/6, 5/6],
where theta is the angle a sector of the vertex's faces spans, shared
out between its F faces: pi / F at a crease, 2 pi / F at a dart, and at
a corner the angle between the two creases that bound the sector,
rounded to five degree steps, over F.
"""

from __future__ import annotations

import math

# ON_SubDSectorType
IGNORED = 0.0
UNSET = -8883.0
_CORNER_STEPS = 72                                   # MaximumCornerAngleIndex
_MIN_CORNER = (2.0 * math.pi) / float(_CORNER_STEPS)
_MAX_CORNER = 2.0 * math.pi - _MIN_CORNER
MAX_CORNER = _MAX_CORNER
_DBL_MIN = 2.22507385850720200e-308
_EPSILON = 2.2204460492503131e-16



def coefficient_from_theta(theta: float) -> float:
    """ON_SubDSectorType::SectorCoefficientFromTheta: the weight a
    smooth edge's subdivision point gives its tagged end, from the
    sector's angle. A crease vertex with two faces either side gives
    one half, which is plain Catmull-Clark."""
    if not (0.0 < theta <= math.pi):
        return UNSET
    c = math.cos(theta)
    tol = 1e-6
    a = abs(c)
    if a <= tol:
        c = 0.0
    elif abs(a - 0.5) <= tol:
        c = -0.5 if c < 0.0 else 0.5
    elif a + tol >= 1.0:
        c = -1.0 if c < 0.0 else 1.0
    w = 0.5 + c / 3.0
    return min(max(w, 1.0 / 6.0), 5.0 / 6.0)


def _length(x: float, y: float, z: float) -> float:
    """ON_Length3d, which scales by the largest coordinate first."""
    x, y, z = abs(x), abs(y), abs(z)
    if y >= x and y >= z:
        x, y = y, x
    elif z >= x and z >= y:
        x, z = z, x
    if x > _DBL_MIN:
        y /= x
        z /= x
        return x * math.sqrt(1.0 + y * y + z * z)
    return x if 0.0 < x < math.inf else 0.0


def _unitized(v):
    d = _length(*v)
    if d > _DBL_MIN and d < math.inf:
        return (v[0] / d, v[1] / d, v[2] / d)
    if 0.0 < d < math.inf:
        big = [c * 8.9884656743115795386465259539451e+307 for c in v]
        d = _length(*big)
        if d > _DBL_MIN and d < math.inf:
            return (big[0] / d, big[1] / d, big[2] / d)
    return (0.0, 0.0, 0.0)


def corner_angle(corner, p, q) -> float | None:
    """ON_SubDSectorType::CornerSectorAngleRadiansFromEdges: the angle at
    a corner between the two creases that bound a sector of it."""
    A = _unitized([p[i] - corner[i] for i in range(3)])
    B = _unitized([q[i] - corner[i] for i in range(3)])
    cos_a = A[0] * B[0] + A[1] * B[1] + A[2] * B[2]
    sin_a = _length(A[1] * B[2] - B[1] * A[2],
                    A[2] * B[0] - B[2] * A[0],
                    A[0] * B[1] - B[0] * A[1])
    if abs(cos_a) <= 0.002:
        cos_a = 0.0
    if abs(sin_a) <= 0.002:
        sin_a = 0.0
    if abs(cos_a * cos_a + sin_a * sin_a - 1.0) > 0.125:
        return None
    if cos_a == 0.0 or abs(sin_a) >= 0.999:
        alpha = 0.5 * math.pi
    elif sin_a == 0.0 or abs(cos_a) >= 0.999:
        alpha = math.pi if cos_a < 0.0 else 0.0
    else:
        alpha = math.atan2(sin_a, cos_a)
    if not (0.0 <= alpha <= (1.0 + _EPSILON) * math.pi):
        return None
    if alpha <= _MIN_CORNER:
        return _MIN_CORNER
    if alpha >= _MAX_CORNER:
        return _MAX_CORNER
    if abs(alpha - math.pi) <= 0.002:
        return math.pi
    return alpha


# AngleRadiansFromCornerAngleIndex names these steps exactly; the rest
# are whole steps of five degrees
_NAMED_STEPS = {
    0: 0.0, 6: math.pi / 6.0, 9: 0.25 * math.pi, 12: math.pi / 3.0,
    18: 0.5 * math.pi, 24: (2.0 * math.pi) / 3.0,
    30: (5.0 * math.pi) / 6.0, 36: math.pi, 45: 1.25 * math.pi,
    63: 1.75 * math.pi, 72: 2.0 * math.pi,
}


def _step_angle(i: int) -> float:
    return _NAMED_STEPS.get(i, float(i) * _MIN_CORNER)


def _clamp_corner(a: float) -> float:
    a = abs(a)
    if a > math.pi:
        a = 2.0 * math.pi - a
    tol = 0.25 * (math.pi / 180.0)
    if a <= tol:
        return 0.0
    if a >= math.pi - tol:
        return math.pi
    return a


def _corner_step(a: float) -> int:
    """CornerAngleIndexFromCornerAngleRadians: Rhino rounds a corner's
    angle to a whole number of five degree steps."""
    if a <= _MIN_CORNER:
        return 1
    if a >= _MAX_CORNER:
        return _CORNER_STEPS - 1
    i = math.floor(float(_CORNER_STEPS) * (a / (2.0 * math.pi)))
    if i >= _CORNER_STEPS - 1:
        return _CORNER_STEPS - 1
    if i < 1:
        return 1
    if abs(_step_angle(i + 1) - a) < abs(_step_angle(i) - a):
        i += 1
    return i


def corner_coefficient(n_faces: int, angle: float | None) -> float:
    if angle is None:
        return UNSET
    a = _clamp_corner(angle)
    if not (0.0 < a <= math.pi):
        return UNSET
    return coefficient_from_theta(_step_angle(_corner_step(a)) / n_faces)


