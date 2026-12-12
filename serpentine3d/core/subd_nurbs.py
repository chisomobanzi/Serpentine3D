"""A Sub-D as NURBS: the bridge from a cage to the B-rep world (ToNURBS).

Catmull-Clark is a uniform bicubic B-spline wherever its cage is a
regular grid of quads, so a patch of the subdivided cage that is one
converts to a B-spline surface with no error at all. Each cage quad is
one region, and each corner of a polygon with other than four sides is
another (the first step of subdivision makes those quads). A region's
surface needs its own grid of points and one ring beyond it:

- inside, the subdivided cage's points, walked quad to quad;
- across an open edge or a crease, the ring reflected through the edge
  (2 * edge - inside), which is exactly what the subdivision rules for
  boundaries and creases amount to;
- at a corner with other than four edges, where no grid exists, the
  ring's corner point is made a parallelogram of its neighbours and then
  moved until the surface passes through that vertex's true limit point.
  That one span is the only place a region is not the Sub-D exactly; it
  shrinks by half with every level the grid is read at, and the error in
  it is about a ten-thousandth of the object at the default level.

The faces are sewn into a shell, and into a solid when the cage closes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .subd import SubDShape

DEFAULT_LEVEL = 3


@dataclass
class Region:
    face: int                   # the cage face it covers
    corner: int                 # which corner of a polygon (0 for a quad)
    spans: int                  # N spans each way
    poles: np.ndarray           # (N + 3, N + 3, 3): the grid and its ring
    vertex_index: np.ndarray    # (N + 1, N + 1): the level's vertex at
                                # each knot, for measuring


def _level_for(shape: SubDShape, level: int | None) -> int:
    level = DEFAULT_LEVEL if level is None else int(level)
    given = shape.topology.given_edge_sharp
    finite = given[np.isfinite(given) & (given > 0)]
    if len(finite):
        # a semi-sharp crease must have run out before the grid is read,
        # or the grid's rules are not yet the plain ones
        level = max(level, int(math.ceil(float(finite.max()))) + 1)
    return max(1, min(level, 6))


def regions(shape: SubDShape, level: int | None = None) -> list[Region]:
    """Every region's grid of B-spline poles, read at `level`."""
    L = _level_for(shape, level)
    lv = shape.topology.level(L)
    R = shape.refined(L).positions
    lim = shape.limit_points(L)
    w = np.outer([1.0, 4.0, 1.0], [1.0, 4.0, 1.0]) / 36
    cage = shape.topology.cage
    twin = lv.twin()
    nxt, prv, fv = lv.next_corner, lv.prev_corner, lv.fv
    sharp = lv.edge_sharp > 0
    rule, _w, corner_w = lv.rules()
    regular_v = ((lv.valence == 4) & (lv.vert_nfaces == 4) & (rule == 0)
                 & (corner_w == 0) & (lv.sharp_info[0] == 0))

    def crossing(c):
        """Whether the half-edge of corner c can be walked across."""
        return twin[c] >= 0 and not sharp[lv.corner_edge[c]]

    def right(c):
        return nxt[twin[nxt[c]]]

    def up(c):
        return twin[nxt[nxt[c]]]

    def down(c):
        return nxt[nxt[twin[c]]]

    def left(c):
        return prv[twin[prv[c]]]

    out = []
    scale = 4 ** (L - 1)
    for F in range(cage.n_faces):
        n = int(cage.sizes[F])
        if n == 4:
            starts = [(0, int(cage.fo[F]) * scale, 2 ** L)]
        else:
            starts = [(k, (int(cage.fo[F]) + k) * scale, 2 ** (L - 1))
                      for k in range(n)]
        for k, q0, N in starts:
            C = np.empty((N, N), np.int64)
            C[0, 0] = 4 * q0
            for i in range(N):
                if i:
                    C[i, 0] = right(C[i - 1, 0])
                for j in range(1, N):
                    C[i, j] = up(C[i, j - 1])
            V = np.empty((N + 1, N + 1), np.int64)
            V[:N, :N] = fv[C]
            V[N, :N] = fv[nxt[C[N - 1, :]]]
            V[:N, N] = fv[prv[C[:, N - 1]]]
            V[N, N] = fv[nxt[nxt[C[N - 1, N - 1]]]]
            P = np.full((N + 3, N + 3, 3), np.nan)
            P[1:N + 2, 1:N + 2] = R[V]
            ghost = {"b": False, "t": False, "l": False, "r": False}
            for i in range(N):
                c = C[i, 0]                       # the bottom row
                if crossing(c):
                    d = down(c)
                    P[i + 1, 0] = R[fv[d]]
                    P[i + 2, 0] = R[fv[nxt[d]]]
                else:
                    ghost["b"] = True
                c = C[i, N - 1]                   # the top row
                e = nxt[nxt[c]]
                if crossing(e):
                    u = twin[e]
                    P[i + 1, N + 2] = R[fv[prv[u]]]
                    P[i + 2, N + 2] = R[fv[nxt[nxt[u]]]]
                else:
                    ghost["t"] = True
            for j in range(N):
                c = C[0, j]                       # the left column
                e = prv[c]
                if crossing(e):
                    lft = left(c)
                    P[0, j + 1] = R[fv[lft]]
                    P[0, j + 2] = R[fv[prv[lft]]]
                else:
                    ghost["l"] = True
                c = C[N - 1, j]                   # the right column
                e = nxt[c]
                if crossing(e):
                    r = right(c)
                    P[N + 2, j + 1] = R[fv[nxt[r]]]
                    P[N + 2, j + 2] = R[fv[nxt[nxt[r]]]]
                else:
                    ghost["r"] = True
            # reflected through an open or creased side
            if ghost["b"]:
                P[1:N + 2, 0] = 2 * P[1:N + 2, 1] - P[1:N + 2, 2]
            if ghost["t"]:
                P[1:N + 2, N + 2] = 2 * P[1:N + 2, N + 1] - P[1:N + 2, N]
            if ghost["l"]:
                P[0, 1:N + 2] = 2 * P[1, 1:N + 2] - P[2, 1:N + 2]
            if ghost["r"]:
                P[N + 2, 1:N + 2] = 2 * P[N + 1, 1:N + 2] - P[N, 1:N + 2]
            # the ring's four corners
            corners = [
                # (pole, its two ring neighbours and the grid corner, the
                #  sides it touches, how to walk to it if regular)
                ((0, 0), (0, 1), (1, 0), (1, 1), "b", "l",
                 lambda: fv[left(down(C[0, 0]))], V[0, 0]),
                ((N + 2, 0), (N + 2, 1), (N + 1, 0), (N + 1, 1), "b", "r",
                 lambda: fv[nxt[right(down(C[N - 1, 0]))]], V[N, 0]),
                ((0, N + 2), (0, N + 1), (1, N + 2), (1, N + 1), "t", "l",
                 lambda: fv[prv[left(up(C[0, N - 1]))]], V[0, N]),
                ((N + 2, N + 2), (N + 2, N + 1), (N + 1, N + 2),
                 (N + 1, N + 1), "t", "r",
                 lambda: fv[nxt[nxt[right(up(C[N - 1, N - 1]))]]],
                 V[N, N]),
            ]
            for (a, b), side_a, side_b, mid, s1, s2, walk, vert in corners:
                if ghost[s1]:
                    # reflect across the open row, along the column
                    da = 1 if b == 0 else -1
                    P[a, b] = 2 * P[a, b + da] - P[a, b + 2 * da]
                elif ghost[s2]:
                    db = 1 if a == 0 else -1
                    P[a, b] = 2 * P[a + db, b] - P[a + 2 * db, b]
                elif regular_v[vert]:
                    P[a, b] = R[walk()]
                else:
                    P[a, b] = P[side_a] + P[side_b] - P[mid]
                    # then moved so the corner lands on the limit point:
                    # it carries 1/36 of the surface's position there
                    sa = 1 if a == 0 else -1
                    sb_ = 1 if b == 0 else -1
                    block = P[np.ix_([a, a + sa, a + 2 * sa],
                                     [b, b + sb_, b + 2 * sb_])]
                    here = np.einsum("ij,ijk->k", w, block)
                    P[a, b] += 36 * (lim[vert] - here)
            out.append(Region(F, k, N, P, V))
    return out


def bspline_point(poles: np.ndarray, u: float, v: float) -> np.ndarray:
    """A uniform bicubic B-spline with these poles at (u, v) in [0, 1]^2."""
    N = poles.shape[0] - 3

    def basis(t):
        s = min(int(math.floor(t * N)), N - 1)
        x = t * N - s
        return s, np.array([(1 - x) ** 3, 3 * x ** 3 - 6 * x ** 2 + 4,
                            -3 * x ** 3 + 3 * x ** 2 + 3 * x + 1,
                            x ** 3]) / 6
    su, bu = basis(u)
    sv, bv = basis(v)
    patch = poles[su:su + 4, sv:sv + 4]
    return np.einsum("i,j,ijk->k", bu, bv, patch)


def _basis_rows(N: int, ts) -> np.ndarray:
    """Rows of uniform cubic B-spline weights over N + 3 poles at `ts`."""
    out = np.zeros((len(ts), N + 3))
    for r, t in enumerate(ts):
        s = min(int(math.floor(t * N)), N - 1)
        x = t * N - s
        out[r, s:s + 4] = np.array(
            [(1 - x) ** 3, 3 * x ** 3 - 6 * x ** 2 + 4,
             -3 * x ** 3 + 3 * x ** 2 + 3 * x + 1, x ** 3]) / 6
    return out


def _deviation(shape: SubDShape, regs: list[Region], level: int) -> float:
    """The most any region strays from the limit surface, at its knots and
    half way between them: the next level's vertices sit at both, and
    their limit points are the Sub-D's own."""
    finer = regions(shape, level + 1) if level < 6 else regs
    lim = shape.limit_points(level + 1 if level < 6 else level)
    worst = 0.0
    for r, f in zip(regs, finer):
        if np.isnan(r.poles).any():
            return math.inf
        N = r.spans
        M = f.spans
        B = _basis_rows(N, np.arange(M + 1) / M)
        at = np.einsum("ia,jb,abk->ijk", B, B, r.poles)
        worst = max(worst, float(np.abs(at - lim[f.vertex_index]).max()))
    return worst


def _surface(poles: np.ndarray):
    from OCP.Geom import Geom_BSplineSurface
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
    from OCP.gp import gp_Pnt
    n = poles.shape[0]
    N = n - 3
    arr = TColgp_Array2OfPnt(1, n, 1, n)
    for i in range(n):
        for j in range(n):
            x, y, z = poles[i, j]
            arr.SetValue(i + 1, j + 1, gp_Pnt(float(x), float(y), float(z)))
    knots = TColStd_Array1OfReal(1, n + 4)
    mults = TColStd_Array1OfInteger(1, n + 4)
    for k in range(n + 4):
        knots.SetValue(k + 1, (k - 3) / N)
        mults.SetValue(k + 1, 1)
    surf = Geom_BSplineSurface(arr, knots, knots, mults, mults, 3, 3,
                               False, False)
    # clamped to [0, 1]: the same surface, with ends other tools expect
    surf.Segment(0.0, 1.0, 0.0, 1.0)
    return surf


def to_brep(shape: SubDShape, level: int | None = None):
    """(B-rep, deviation): the Sub-D as sewn B-spline faces (a solid if
    its cage is closed), and the most its faces stray from the Sub-D's
    own surface at their knots."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakeSolid,
                                    BRepBuilderAPI_Sewing)
    from OCP.ShapeFix import ShapeFix_Solid
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from . import geometry as g
    if shape.IsNull():
        raise g.GeometryError("This Sub-D has no faces")
    L = _level_for(shape, level)
    regs = regions(shape, L)
    deviation = _deviation(shape, regs, L)
    lo, hi = shape.bbox()
    size = float(np.linalg.norm(np.subtract(hi, lo))) or 1.0
    faces = [BRepBuilderAPI_MakeFace(_surface(r.poles), 1e-9).Face()
             for r in regs]
    sew = BRepBuilderAPI_Sewing(max(size * 1e-4, deviation * 4, 1e-7))
    for f in faces:
        sew.Add(f)
    sew.Perform()
    sewn = sew.SewedShape()
    if shape.is_closed:
        exp = TopExp_Explorer(sewn, TopAbs_SHELL)
        shells = []
        while exp.More():
            shells.append(TopoDS.Shell_s(exp.Current()))
            exp.Next()
        if len(shells) == 1:
            solid = BRepBuilderAPI_MakeSolid(shells[0]).Solid()
            fix = ShapeFix_Solid(solid)
            fix.Perform()
            return g.unwrap_compound(fix.Solid()), deviation
    return g.unwrap_compound(sewn), deviation
