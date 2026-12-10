"""Sub-D objects: smooth surfaces made by subdividing a polygon cage.

A SubDShape is a cage of polygons (any number of sides) plus the edges
and vertices someone has creased. Its surface is the limit of
Catmull-Clark subdivision, with the semi-sharp creases of DeRose, Kass
and Truong (1998): an edge of sharpness s is treated as a hard crease
for the first s steps and as smooth after them, so it rounds more
tightly the sharper it is. The edges of an open cage are hard creases
that end in corners, which is what Rhino and OpenSubdiv do as well: the
boundary of an open sheet is the cubic B-spline of its boundary
vertices, and a corner of the sheet is where its cage corner is.

Like MeshShape it stands in for a TopoDS_Shape in the scene and is never
changed in place: moving, creasing or rebuilding one gives a new shape.
Everything worked out from the faces and creases (the edges, and each
step of subdivision) lives on a SubDTopology that shapes differing only
in where their vertices are share, so dragging a vertex or moving the
whole object refines nothing again but the points.
"""

from __future__ import annotations

import math
import struct
import threading
from dataclasses import dataclass

import numpy as np

INF = math.inf

# Display: subdivide until the cage has made about this many quads, at
# least two steps and at most four. Four steps make 256 quads of each
# cage quad, which is smoother than a screen shows; past the budget a
# big cage is drawn a step coarser rather than slowly.
_DISPLAY_QUADS = 200_000
_MIN_LEVEL, _MAX_LEVEL = 2, 4

DISPLAY_MODES = ("smooth", "box")

# what a Sub-D's bytes begin with, wherever they are kept (core/geometry)
SUBD_TAG = b"SSBD\x01"


def _scatter(index, values, n):
    """Sum of `values` rows grouped by `index` into `n` rows."""
    values = np.asarray(values, np.float64)
    if values.ndim == 1:
        return np.bincount(index, weights=values, minlength=n)
    out = np.empty((n, values.shape[1]))
    for d in range(values.shape[1]):
        out[:, d] = np.bincount(index, weights=values[:, d], minlength=n)
    return out


def _edge_key(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


class _Level:
    """One step of subdivision's topology: polygons, edges, sharpness.

    Level 0 is the cage itself. Every later level is all quads, and keeps
    the vertex numbering of the one before it: a level's first vertices
    are its parent's vertices moved, then one per parent edge, then one
    per parent face. Its first edges are the halves of its parent's edges,
    two each and in order, so an edge's ancestry is index arithmetic.
    """

    def __init__(self, n_verts, fv, fo, edge_sharp=None, vert_sharp=None,
                 edge_origin=None, face_origin=None, keys=None):
        self.n_verts = int(n_verts)
        self.fv = np.ascontiguousarray(fv, np.int64)
        self.fo = np.ascontiguousarray(fo, np.int64)
        self.n_faces = len(self.fo) - 1
        sizes = np.diff(self.fo)
        self.sizes = sizes
        corners = len(self.fv)
        self.face_of_corner = np.repeat(np.arange(self.n_faces), sizes)
        start = self.fo[self.face_of_corner]
        pos = np.arange(corners) - start
        size = sizes[self.face_of_corner]
        self.next_corner = start + (pos + 1) % size
        self.prev_corner = start + (pos - 1) % size

        a = self.fv
        b = self.fv[self.next_corner]
        lo = np.minimum(a, b)
        hi = np.maximum(a, b)
        key = lo * self.n_verts + hi
        if keys is None:
            uniq, inv = np.unique(key, return_inverse=True)
        else:
            # the caller knows the order the edges are wanted in
            uniq = keys
            inv = np.searchsorted(keys, key)
            order = np.argsort(keys)
            if not np.all(order == np.arange(len(keys))):
                raise AssertionError("edge keys must be sorted")
        self.edge_key = uniq
        self.edges = np.stack([uniq // self.n_verts, uniq % self.n_verts],
                              axis=1)
        self.n_edges = len(uniq)
        self.corner_edge = inv.astype(np.int64)

        nf = np.bincount(self.corner_edge, minlength=self.n_edges)
        self.edge_nfaces = nf
        # the first and second face on each edge, -1 where there is none
        order = np.argsort(self.corner_edge, kind="stable")
        first = np.full(self.n_edges, -1, np.int64)
        second = np.full(self.n_edges, -1, np.int64)
        starts = np.concatenate([[0], np.cumsum(nf)[:-1]])
        has1 = nf >= 1
        first[has1] = self.face_of_corner[order[starts[has1]]]
        has2 = nf >= 2
        second[has2] = self.face_of_corner[order[starts[has2] + 1]]
        self.edge_face0, self.edge_face1 = first, second

        sharp = np.zeros(self.n_edges) if edge_sharp is None \
            else np.asarray(edge_sharp, np.float64).copy()
        # an open edge, or one with three faces on it, is a hard crease
        sharp[nf != 2] = INF
        self.edge_sharp = sharp
        vs = np.zeros(self.n_verts) if vert_sharp is None \
            else np.asarray(vert_sharp, np.float64).copy()
        e0, e1 = self.edges[:, 0], self.edges[:, 1]
        self.valence = np.bincount(np.concatenate([e0, e1]),
                                   minlength=self.n_verts)
        self.vert_nfaces = np.bincount(self.fv, minlength=self.n_verts)
        # a vertex where an open cage turns a corner with nothing else
        # on it (two edges, one face) is pinned where it is
        vs[(self.valence == 2) & (self.vert_nfaces == 1)] = INF
        self.vert_sharp = vs
        self.edge_origin = (np.arange(self.n_edges) if edge_origin is None
                            else np.asarray(edge_origin, np.int64))
        self.face_origin = (np.arange(self.n_faces) if face_origin is None
                            else np.asarray(face_origin, np.int64))
        self._child = None
        self._twin = None

    # -- what the vertex rules need, worked out once a level --------------

    @property
    def sharp_info(self):
        """Per vertex: sharp edge count, sum of the other ends of its sharp
        edges, and the mean sharpness of those edges."""
        cached = getattr(self, "_sharp_info", None)
        if cached is not None:
            return cached
        s = self.edge_sharp
        sharp = np.flatnonzero(s > 0)
        e0, e1 = self.edges[sharp, 0], self.edges[sharp, 1]
        ends = np.concatenate([e0, e1])
        others = np.concatenate([e1, e0])
        ss = np.concatenate([s[sharp], s[sharp]])
        count = np.bincount(ends, minlength=self.n_verts)
        finite = np.isfinite(ss)
        ssum = np.bincount(ends[finite], weights=ss[finite],
                           minlength=self.n_verts)
        nonfinite = np.bincount(ends[~finite], minlength=self.n_verts)
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = np.where(nonfinite > 0, INF,
                            ssum / np.maximum(count, 1))
        self._sharp_info = (count, ends, others, mean)
        return self._sharp_info

    def rules(self):
        """Per vertex: 0 smooth (or dart), 1 crease, 2 corner; and how far
        to blend each toward its sharp rule (1 = wholly sharp)."""
        count, _, _, mean = self.sharp_info
        rule = np.where(count < 2, 0, np.where(count == 2, 1, 2))
        weight = np.clip(np.nan_to_num(mean, posinf=1.0), 0.0, 1.0)
        weight = np.where(count >= 2, weight, 0.0)
        corner_w = np.clip(np.nan_to_num(self.vert_sharp, posinf=1.0),
                           0.0, 1.0)
        return rule, weight, corner_w

    def twin(self):
        """For each corner (the half-edge leaving its vertex), the corner
        of the face on the other side whose half-edge comes back; -1 for
        an open edge, or two faces that disagree which way round they go.
        """
        if self._twin is not None:
            return self._twin
        a = self.fv
        b = self.fv[self.next_corner]
        n = self.n_verts
        key = a * n + b
        order = np.argsort(key)
        sk = key[order]
        want = b * n + a
        at = np.searchsorted(sk, want)
        at = np.minimum(at, len(sk) - 1)
        hit = sk[at] == want
        tw = np.where(hit, order[at], -1)
        # a pair only counts once it is a pair: a third face on the edge
        # makes every lookup on it a guess
        tw[self.edge_nfaces[self.corner_edge] != 2] = -1
        self._twin = tw
        return tw

    # -- the next step -----------------------------------------------------

    def child(self) -> "_Level":
        if self._child is not None:
            return self._child
        V, E, F = self.n_verts, self.n_edges, self.n_faces
        c = np.arange(len(self.fv))
        vpt = self.fv
        ept = V + self.corner_edge
        fpt = V + E + self.face_of_corner
        eprev = V + self.corner_edge[self.prev_corner]
        quads = np.stack([vpt, ept, fpt, eprev], axis=1).ravel()
        n_child = V + E + F
        fo = np.arange(0, 4 * len(c) + 1, 4)

        # Child edges, ordered: the two halves of every parent edge first
        # (the half at its lower vertex, then the other), then the spokes
        # from edge points into face points, in corner order.
        lo, hi = self.edges[:, 0], self.edges[:, 1]
        mid = V + np.arange(E)
        half_a = np.stack([lo, mid], axis=1)      # lo < mid always
        half_b = np.stack([hi, mid], axis=1)
        halves = np.empty((2 * E, 2), np.int64)
        halves[0::2] = half_a
        halves[1::2] = half_b
        spokes = np.stack([ept, fpt], axis=1)
        # each spoke is reached from two corners (one each side of its
        # edge within the face); keep one per (edge point, face point)
        spoke_key = spokes[:, 0] * n_child + spokes[:, 1]
        spoke_key = np.unique(spoke_key)
        half_key = halves[:, 0] * n_child + halves[:, 1]
        keys = np.concatenate([half_key, spoke_key])
        order = np.argsort(keys, kind="stable")
        sorted_keys = keys[order]

        s = self.edge_sharp
        child_s = np.where(np.isfinite(s), sanitize_sharpness(s - 1.0), INF)
        sharp_all = np.concatenate([np.repeat(child_s, 2),
                                    np.zeros(len(spoke_key))])
        origin_all = np.concatenate([np.repeat(self.edge_origin, 2),
                                     np.full(len(spoke_key), -1, np.int64)])

        vs = np.zeros(n_child)
        own = self.vert_sharp
        vs[:V] = np.where(np.isfinite(own), sanitize_sharpness(own - 1.0),
                          INF)

        lvl = _Level(n_child, quads, fo,
                     edge_sharp=sharp_all[order],
                     vert_sharp=vs,
                     edge_origin=origin_all[order],
                     face_origin=self.face_origin[self.face_of_corner],
                     keys=sorted_keys)
        # the edge numbering is the sorted one; remember where each half
        # and spoke went, so ancestry survives the sort
        lvl.sorted_from = order
        self._child = lvl
        return lvl

    # -- Rhino's tags ------------------------------------------------------

    @property
    def tags(self):
        """openNURBS's vertex tags, from the hard creases (open edges among
        them) and corners: per vertex 0 smooth, 1 dart (one hard crease),
        2 crease (two), 3 corner (three or more, or a corner asked for or
        an open cage's own); and the hard creases' ends and far ends."""
        cached = getattr(self, "_tags", None)
        if cached is not None:
            return cached
        hard = np.flatnonzero(np.isinf(self.edge_sharp))
        e0, e1 = self.edges[hard, 0], self.edges[hard, 1]
        ends = np.concatenate([e0, e1])
        others = np.concatenate([e1, e0])
        n_hard = np.bincount(ends, minlength=self.n_verts)
        tag = np.minimum(n_hard, 3)
        tag[np.isinf(self.vert_sharp)] = 3
        self._tags = (tag, n_hard, ends, others)
        return self._tags

    @property
    def semi_sharp(self):
        """Per vertex, its semi-sharp edges (sharp, but not hard): how
        many, the sharpest, and their ends and far ends."""
        cached = getattr(self, "_semi", None)
        if cached is not None:
            return cached
        s = self.edge_sharp
        semi = np.flatnonzero((s > 0) & np.isfinite(s))
        e0, e1 = self.edges[semi, 0], self.edges[semi, 1]
        ends = np.concatenate([e0, e1])
        others = np.concatenate([e1, e0])
        k = np.bincount(ends, minlength=self.n_verts)
        top = np.zeros(self.n_verts)
        np.maximum.at(top, ends, np.concatenate([s[semi], s[semi]]))
        self._semi = (k, top, ends, others)
        return self._semi

    def refine_points(self, P: np.ndarray, weights=None) -> np.ndarray:
        """Where this level's vertices `P` go one step down, by openNURBS's
        rules: Catmull-Clark, except that a smooth edge ending at a crease,
        a dart or a corner weights that end by its sector (`weights`,
        (edge, tagged end, other end, w) arrays; see SubDShape), and a
        vertex among semi-sharp edges leans toward its sharp rule by the
        sharpest of them."""
        V, E, F = self.n_verts, self.n_edges, self.n_faces
        sizes = self.sizes
        FP = _scatter(self.face_of_corner, P[self.fv], F) / sizes[:, None]

        e0, e1 = self.edges[:, 0], self.edges[:, 1]
        mid = (P[e0] + P[e1]) * 0.5
        f0 = np.maximum(self.edge_face0, 0)
        f1 = np.maximum(self.edge_face1, 0)
        smooth_e = (P[e0] + P[e1] + FP[f0] + FP[f1]) * 0.25
        if weights is not None and len(weights[0]):
            ei, t, o, w = weights
            # 0.75 (w P_t + (1 - w) P_o) in place of 0.375 (P_t + P_o)
            smooth_e[ei] += (0.75 * (w - 0.5))[:, None] * (P[t] - P[o])
        sharp = np.clip(np.nan_to_num(self.edge_sharp, posinf=1.0), 0.0, 1.0)
        sharp = np.where(self.edge_nfaces == 2, sharp, 1.0)[:, None]
        EP = smooth_e * (1 - sharp) + mid * sharp

        n = np.maximum(self.valence, 1).astype(np.float64)
        nf = np.maximum(self.vert_nfaces, 1).astype(np.float64)
        Q = _scatter(self.fv, FP[self.face_of_corner], V) / nf[:, None]
        R = _scatter(np.concatenate([e0, e1]),
                     np.concatenate([mid, mid]), V) / n[:, None]
        smooth_v = (Q + 2 * R + (n - 3)[:, None] * P) / n[:, None]

        tag, n_hard, hends, hothers = self.tags
        crease_v = (_scatter(hends, P[hothers], V) + 6 * P) / 8
        VP = np.where((tag == 2)[:, None], crease_v,
                      np.where((tag == 3)[:, None], P, smooth_v))

        # semi-sharp edges: the vertex leans toward its sharp point by the
        # sharpest of them, once it and they make two sharp ways out
        k, top, sends, sothers = self.semi_sharp
        if len(sends):
            c = np.where(tag == 1, 1, np.where(tag == 2, 2, 0))
            lean = np.where((tag != 3) & (k > 0) & (k + c >= 2), top, 0.0)
            pair = (k > 0) & (n_hard + k == 2)
            ends_sum = (_scatter(hends, P[hothers], V)
                        + _scatter(sends, P[sothers], V))
            sharp_p = np.where(pair[:, None], 0.75 * P + 0.125 * ends_sum, P)
            lw = np.clip(lean, 0.0, 1.0)[:, None]
            VP = VP * (1 - lw) + sharp_p * lw

        # a corner sharp for a few steps only, which Rhino has no word for:
        # leaned toward staying put by that much
        own = np.where(np.isfinite(self.vert_sharp), self.vert_sharp, 0.0)
        if np.any(own > 0):
            cw = np.clip(own, 0.0, 1.0)[:, None]
            VP = VP * (1 - cw) + P * cw
        lonely = self.vert_nfaces == 0
        if lonely.any():
            VP[lonely] = P[lonely]
        return np.concatenate([VP, EP, FP])

    # -- the limit ---------------------------------------------------------

    def limit_points(self, P: np.ndarray) -> np.ndarray:
        """Where on the limit surface each of this level's vertices lands,
        by openNURBS's masks: Catmull-Clark's at a smooth vertex, the
        crease's B-spline at a crease, a corner where it is, and at a dart
        the mask its own rules leave (see _dart_mask). Exact on an all-quad
        level where no semi-sharp edge has steps left (SubDShape takes it
        that far)."""
        V = self.n_verts
        e0, e1 = self.edges[:, 0], self.edges[:, 1]
        n = np.maximum(self.valence, 1).astype(np.float64)
        esum = _scatter(np.concatenate([e0, e1]),
                        np.concatenate([P[e1], P[e0]]), V)
        # the vertex across each quad from each corner
        diag = self.fv[self.next_corner[self.next_corner]]
        fsum = _scatter(self.fv, P[diag], V)
        L = ((n * n)[:, None] * P + 4 * esum + fsum) / (n * (n + 5))[:, None]

        tag, n_hard, hends, hothers = self.tags
        crease = (_scatter(hends, P[hothers], V) + 4 * P) / 6
        L = np.where((tag == 2)[:, None], crease,
                     np.where((tag == 3)[:, None], P, L))
        for v, ring in self._dart_rings():
            mask = _dart_mask(len(ring) // 2)
            L[v] = mask[0] * P[v] + mask[1:] @ P[ring]
        own = np.where(np.isfinite(self.vert_sharp), self.vert_sharp, 0.0)
        if np.any(own > 0):
            cw = np.clip(own, 0.0, 1.0)[:, None]
            L = L * (1 - cw) + P * cw
        lonely = self.vert_nfaces == 0
        if lonely.any():
            L[lonely] = P[lonely]
        return L

    def _dart_rings(self):
        """(vertex, [E0, Q0, E1, Q1, ...]) round each dart of an all-quad
        level, starting at its crease: the order its limit mask reads."""
        cached = getattr(self, "_darts", None)
        if cached is not None:
            return cached
        tag = self.tags[0]
        darts = np.flatnonzero((tag == 1) & (self.vert_nfaces >= 2))
        out = []
        if len(darts):
            twin = self.twin()
            hard = np.isinf(self.edge_sharp)
            for v in darts.tolist():
                cs = np.flatnonzero(self.fv == v)
                start = next((c for c in cs.tolist()
                              if hard[self.corner_edge[c]]), None)
                if start is None:
                    continue
                ring, c = [], start
                for _ in range(len(cs)):
                    ring += [self.fv[self.next_corner[c]],
                             self.fv[self.next_corner[self.next_corner[c]]]]
                    c = twin[self.prev_corner[c]]
                    if c < 0:
                        break
                if c == start and len(ring) == 2 * len(cs):
                    out.append((v, np.asarray(ring, np.int64)))
        self._darts = out
        return out


def sanitize_sharpness(s):
    """ON_SubDEdgeSharpness::Sanitize: a sharpness outside [0, 4] is none,
    and one within a hundredth of a whole number is that number."""
    s = np.asarray(s, np.float64)
    out = np.where((s < 0) | (s > 4), 0.0, s)
    near = np.round(out)
    return np.where(np.abs(out - near) <= 0.01, near, out)


_DART_MASKS: dict = {}


def _dart_mask(F: int) -> np.ndarray:
    """The limit mask of a dart with F faces round it, over [C, E0, Q0,
    E1, Q1, ...] with E0 at the crease: the left eigenvector for
    eigenvalue 1 of one step of its rules, which is how openNURBS's own
    masks come about. The crease's spoke is a midpoint; the others weight
    the dart by its sector, theta = 2 pi / F."""
    hit = _DART_MASKS.get(F)
    if hit is not None:
        return hit
    from .subd_sector import UNSET, coefficient_from_theta
    w = coefficient_from_theta(2 * math.pi / F)
    w = 0.5 if w == UNSET else w
    R = 1 + 2 * F
    E = [1 + 2 * i for i in range(F)]
    Qi = [2 + 2 * i for i in range(F)]
    S = np.zeros((R, R))
    S[0, 0] += 1 - 2 / F
    for i in range(F):
        S[0, E[i]] += 1 / F ** 2
        for j in (0, E[i], Qi[i], E[(i + 1) % F]):
            S[0, j] += 1 / (4 * F ** 2)
        S[Qi[i], [0, E[i], Qi[i], E[(i + 1) % F]]] = 0.25
    S[E[0], [0, E[0]]] = 0.5
    for i in range(1, F):
        S[E[i], 0] += 0.75 * w
        S[E[i], E[i]] += 0.75 * (1 - w)
        for j in (E[i - 1], Qi[i - 1], Qi[i], E[(i + 1) % F]):
            S[E[i], j] += 1 / 16
    vals, vecs = np.linalg.eig(S.T)
    k = int(np.argmin(np.abs(vals - 1.0)))
    mask = np.real(vecs[:, k])
    mask = mask / mask.sum()
    _DART_MASKS[F] = mask
    return mask


class SubDTopology:
    """A cage's faces and creases, and the steps of subdivision they make.

    Built once per change of faces or creases and shared by every shape
    that differs from it only in vertex positions."""

    def __init__(self, n_verts: int, fv, fo, edge_sharp=None,
                 vert_sharp=None):
        self.levels = [_Level(n_verts, fv, fo, edge_sharp, vert_sharp)]
        # shapes sharing this may be meshed on two threads at once, and a
        # level appended twice would put the wrong one at an index
        self._lock = threading.Lock()

    @property
    def cage(self) -> _Level:
        return self.levels[0]

    def steps_left(self) -> int:
        """How many steps until no semi-sharp edge or corner is left."""
        given = np.concatenate([self.given_edge_sharp, self.given_vert_sharp])
        finite = given[np.isfinite(given) & (given > 0)]
        return int(math.ceil(float(finite.max()) - 1e-9)) if len(finite) \
            else 0

    def tagged_edges(self, k: int):
        """Level `k`'s smooth edges with one end at a vertex the cage tags
        a crease, dart or corner (a corner of two creases or more): the
        edge, that end, the other end, and which cage edge and which of
        its ends the weight comes from. At the cage, an edge tagged at
        both ends is Rhino's SmoothX, plain; below it, every edge at such
        a vertex is a half of one of its edges, and keeps its weight."""
        cache = self.__dict__.setdefault("_tagged", {})
        if k in cache:
            return cache[k]
        cage = self.cage
        V0 = cage.n_verts
        tag, n_hard = cage.tags[0], cage.tags[1]
        weighted = np.zeros(V0, bool)
        weighted[(tag == 1) | (tag == 2) | ((tag == 3) & (n_hard >= 2))] = True
        lv = self.level(k)
        a, b = lv.edges[:, 0], lv.edges[:, 1]
        smooth = ~np.isinf(lv.edge_sharp) & (lv.edge_nfaces == 2)
        at_a = (a < V0) & weighted[np.minimum(a, V0 - 1)]
        at_b = (b < V0) & weighted[np.minimum(b, V0 - 1)]
        one = smooth & (at_a ^ at_b)
        e = np.flatnonzero(one)
        t = np.where(at_a[e], a[e], b[e])
        o = np.where(at_a[e], b[e], a[e])
        origin = lv.edge_origin[e] if k else e
        end = np.where(cage.edges[origin, 0] == t, 0, 1)
        cache[k] = (e, t, o, origin, end)
        return cache[k]

    def level(self, k: int) -> _Level:
        if k < len(self.levels):
            return self.levels[k]
        with self._lock:
            while len(self.levels) <= k:
                self.levels.append(self.levels[-1].child())
            return self.levels[k]


@dataclass
class SubDLevel:
    """A subdivided cage: one level's topology and its vertex positions."""
    topo: _Level
    positions: np.ndarray
    level: int
    n_cage_verts: int

    @property
    def n_verts(self) -> int:
        return self.topo.n_verts

    @property
    def n_faces(self) -> int:
        return self.topo.n_faces

    @property
    def n_edges(self) -> int:
        return self.topo.n_edges

    def faces(self) -> list[tuple]:
        fv, fo = self.topo.fv, self.topo.fo
        return [tuple(fv[fo[i]:fo[i + 1]].tolist())
                for i in range(self.topo.n_faces)]

    def edge_midpoint_index(self, cage_edge) -> int:
        """The vertex that the first step put at a cage edge's middle; it
        keeps its number all the way down."""
        raise NotImplementedError     # set by SubDShape.refined


class SubDShape:
    """An immutable Catmull-Clark cage. Transforms return new instances."""

    __slots__ = ("vertices", "topology", "display", "_cache", "__weakref__")

    def __init__(self, vertices, faces=None, creases=None, corners=None, *,
                 topology: SubDTopology | None = None,
                 display: str = "smooth"):
        verts = np.ascontiguousarray(np.asarray(vertices, np.float64)
                                     .reshape(-1, 3))
        self.vertices = verts
        if topology is None:
            fv, fo = _pack_faces(faces, len(verts))
            topology = _build_topology(len(verts), fv, fo, creases, corners)
        elif len(verts) != topology.cage.n_verts:
            raise ValueError("vertex count does not match the topology")
        self.topology = topology
        if display not in DISPLAY_MODES:
            raise ValueError(f"display is one of {DISPLAY_MODES}")
        # "smooth" draws the limit surface, "box" the cage's own polygons
        self.display = display
        self._cache = {}

    # -- the cage ----------------------------------------------------------

    @property
    def n_faces(self) -> int:
        return self.topology.cage.n_faces

    @property
    def n_edges(self) -> int:
        return self.topology.cage.n_edges

    @property
    def is_closed(self) -> bool:
        """Whether every cage edge has a face either side."""
        return bool(np.all(self.topology.cage.edge_nfaces == 2))

    @property
    def n_corners(self) -> int:
        """Face-vertex uses: what one step of subdivision makes quads of."""
        return len(self.topology.cage.fv)

    def faces(self) -> list[tuple]:
        c = self.topology.cage
        return [tuple(c.fv[c.fo[i]:c.fo[i + 1]].tolist())
                for i in range(c.n_faces)]

    def face(self, i: int) -> tuple:
        c = self.topology.cage
        return tuple(c.fv[c.fo[i]:c.fo[i + 1]].tolist())

    def edge_keys(self) -> list[tuple[int, int]]:
        return [tuple(e) for e in self.topology.cage.edges.tolist()]

    def edge_index(self, key) -> int:
        a, b = _edge_key(int(key[0]), int(key[1]))
        c = self.topology.cage
        k = a * c.n_verts + b
        i = int(np.searchsorted(c.edge_key, k))
        if i >= c.n_edges or c.edge_key[i] != k:
            raise KeyError(key)
        return i

    @property
    def creases(self) -> dict:
        """{(a, b): sharpness} for every edge the user creased; open edges,
        which are creases by nature, are not listed."""
        c = self.topology.cage
        out = {}
        given = self.topology.given_edge_sharp
        for i in np.flatnonzero(given > 0):
            out[tuple(c.edges[i].tolist())] = float(given[i])
        return out

    @property
    def corners(self) -> dict:
        given = self.topology.given_vert_sharp
        return {int(i): float(given[i]) for i in np.flatnonzero(given > 0)}

    def with_creases(self, creases: dict) -> "SubDShape":
        """A copy with these edges' sharpness set (0 removes a crease)."""
        merged = self.creases
        for k, s in creases.items():
            key = _edge_key(int(k[0]), int(k[1]))
            self.edge_index(key)          # raises for an edge not here
            if s and s > 0:
                merged[key] = float(s)
            else:
                merged.pop(key, None)
        return SubDShape(self.vertices, self.faces(), merged, self.corners,
                         display=self.display)

    def with_corners(self, corners: dict) -> "SubDShape":
        merged = self.corners
        for v, s in corners.items():
            if s and s > 0:
                merged[int(v)] = float(s)
            else:
                merged.pop(int(v), None)
        return SubDShape(self.vertices, self.faces(), self.creases, merged,
                         display=self.display)

    def with_vertices(self, vertices) -> "SubDShape":
        """The same cage with its vertices somewhere else."""
        return SubDShape(vertices, topology=self.topology,
                         display=self.display)

    def with_display(self, display: str) -> "SubDShape":
        """The same object drawn smooth, or as its cage (\"box\")."""
        return SubDShape(self.vertices, topology=self.topology,
                         display=display)

    # -- parts: what Ctrl+Shift holds ----------------------------------------

    def part_vertices(self, faces=(), edges=(), vertices=()) -> np.ndarray:
        """The cage vertices that held faces, edges (by cage edge index)
        and vertices move: each once, in order."""
        c = self.topology.cage
        out = [int(v) for v in vertices if 0 <= int(v) < len(self.vertices)]
        for e in edges:
            if 0 <= int(e) < c.n_edges:
                out.extend(c.edges[int(e)].tolist())
        for f in faces:
            if 0 <= int(f) < c.n_faces:
                out.extend(c.fv[c.fo[int(f)]:c.fo[int(f) + 1]].tolist())
        return np.unique(np.asarray(out, np.int64))

    def part_points(self, faces=(), edges=(), vertices=()) -> np.ndarray:
        """Where each held part is on what is drawn: a face at its middle,
        an edge at its middle, a vertex where it lands. On the smooth
        surface, or on the cage in box mode."""
        V, E = len(self.vertices), self.n_edges
        if self.display == "box":
            c = self.topology.cage
            P = self.vertices
            mids = (P[c.edges[:, 0]] + P[c.edges[:, 1]]) / 2
            cents = _scatter(c.face_of_corner, P[c.fv], c.n_faces) \
                / c.sizes[:, None]
            at = np.concatenate([P, mids, cents])
        else:
            at = self.limit_points(1)
        pick = [int(v) for v in vertices if 0 <= int(v) < V]
        pick += [V + int(e) for e in edges if 0 <= int(e) < E]
        pick += [V + E + int(f) for f in faces if 0 <= int(f) < self.n_faces]
        return at[pick]

    def outline_edges(self, faces) -> list[int]:
        """The cage edges round a group of faces: those with one of the
        group on one side and not on the other."""
        c = self.topology.cage
        group = np.zeros(c.n_faces, bool)
        group[[int(f) for f in faces if 0 <= int(f) < c.n_faces]] = True
        inside = np.bincount(c.corner_edge, weights=group[c.face_of_corner],
                             minlength=c.n_edges)
        return np.flatnonzero(inside == 1).tolist()

    def face_axes(self, f: int):
        """A frame on cage face `f`: x toward its first edge's middle, z out
        of it (Newell's normal of the polygon, which a face that is not
        quite flat still answers)."""
        c = self.topology.cage
        idx = c.fv[c.fo[f]:c.fo[f + 1]]
        P = self.vertices[idx]
        z = np.cross(P, np.roll(P, -1, axis=0)).sum(axis=0)
        n = np.linalg.norm(z)
        if n < 1e-300:
            return None
        z = z / n
        x = (P[0] + P[1]) / 2 - P.mean(axis=0)
        x = x - np.dot(x, z) * z
        if np.linalg.norm(x) < 1e-300:
            x = np.cross(z, (1.0, 0.0, 0.0) if abs(z[0]) < 0.9
                         else (0.0, 1.0, 0.0))
        x = x / np.linalg.norm(x)
        return x, np.cross(z, x), z

    # -- subdivision -------------------------------------------------------

    def refined(self, level: int) -> SubDLevel:
        """The cage subdivided `level` times. Only the last level asked for
        is kept: a shape is held by every undo step that saw it, and the
        levels on the way down are four times smaller each, so nothing is
        saved by keeping them."""
        key = ("refined", level)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        P = self.vertices
        for k in range(level):
            P = self.topology.level(k).refine_points(P, self.weights(k))
        out = SubDLevel(self.topology.level(level), P, level,
                        len(self.vertices))
        V0 = len(self.vertices)

        def edge_midpoint_index(edge, _V0=V0):
            return _V0 + self.edge_index(edge)
        out.edge_midpoint_index = edge_midpoint_index
        for k in [k for k in self._cache if k[0] == "refined"]:
            del self._cache[k]
        self._cache[key] = out
        return out

    def limit_points(self, level: int) -> np.ndarray:
        """Each vertex of the `level`-times subdivided cage, pushed onto the
        limit surface. Level 0 is refined once first: the limit rules want
        quads. A semi-sharp crease is subdivided until it has no steps
        left, as Rhino does, and the vertices of `level` read off there:
        a vertex keeps its number all the way down."""
        level = max(int(level), 1)
        key = ("limit", level)
        hit = self._cache.get(key)
        if hit is None:
            deep = max(level, self.topology.steps_left())
            lv = self.refined(deep)
            P = lv.positions
            hit = lv.topo.limit_points(P)
            near = self.weights(deep)
            if near is not None:
                # A smooth vertex beside a weighted edge feels the weight in
                # its next step, which Catmull-Clark's mask knows nothing
                # of; one step further down it does not. Taking that step
                # by hand comes to the mask plus 3 (w - 1/2) (P_t - P_v) /
                # (n (n + 5)) for each such edge: Rhino's limit exactly.
                _e, t, o, w = near
                n = lv.topo.valence[o].astype(np.float64)
                np.add.at(hit, o, (3 * (w - 0.5) / (n * (n + 5)))[:, None]
                          * (P[t] - P[o]))
            hit = hit[: self.topology.level(level).n_verts]
            self._cache[key] = hit
        return hit

    # -- Rhino's sector weights --------------------------------------------

    def sector_weights(self) -> np.ndarray:
        """(cage edges, 2): the weight each smooth edge gives its end at a
        crease, dart or corner, as openNURBS works it out (core/subd_sector),
        NaN where the end is plain Catmull-Clark's. A corner's depends on
        the angle between its creases, so on where the cage is."""
        hit = self._cache.get("sectors")
        if hit is None:
            hit = _sector_weights(self.topology, self.vertices)
            self._cache["sectors"] = hit
        return hit

    def weights(self, k: int):
        """The sector-weighted edges of level `k` as refine_points takes
        them: (edge, tagged end, other end, w). The weights belong to the
        cage's own tagged vertices and stay with them all the way down."""
        e, t, o, origin, end = self.topology.tagged_edges(k)
        if not len(e):
            return None
        w = self.sector_weights()[origin, end]
        keep = np.isfinite(w) & (w != 0.5)
        if not keep.any():
            return None
        return e[keep], t[keep], o[keep], w[keep]

    def display_level(self) -> int:
        quads = int(self.topology.cage.sizes.sum())
        level = 1
        while level < _MAX_LEVEL and quads * 4 <= _DISPLAY_QUADS:
            quads *= 4
            level += 1
        return max(level, _MIN_LEVEL)

    # -- TopoDS-like protocol (see core/mesh.py) ---------------------------

    def IsNull(self) -> bool:
        return self.topology.cage.n_faces == 0

    def bbox(self):
        """The cage's box. Every point of the smooth surface lies inside its
        cage, so this holds it, and it costs no subdivision: a file of a few
        hundred Sub-Ds would otherwise subdivide each of them on opening
        just to be framed."""
        if not len(self.vertices):
            return ((0, 0, 0), (0, 0, 0))
        mn = self.vertices.min(axis=0)
        mx = self.vertices.max(axis=0)
        return (tuple(mn.tolist()), tuple(mx.tolist()))

    def _limit_quads(self):
        L = self.display_level()
        P = self.limit_points(L)
        return P[self.topology.level(L).fv.reshape(-1, 4)]

    def area(self) -> float:
        """The smooth surface's area, measured on the drawing's quads."""
        if self.IsNull():
            return 0.0
        q = self._limit_quads()
        a = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
        b = np.cross(q[:, 2] - q[:, 0], q[:, 3] - q[:, 0])
        return float((np.linalg.norm(a, axis=1)
                      + np.linalg.norm(b, axis=1)).sum() / 2)

    def volume(self) -> float:
        """What the smooth surface encloses (meaningful when it is closed)."""
        if self.IsNull():
            return 0.0
        q = self._limit_quads()
        v = (np.einsum("ij,ij->i", q[:, 0], np.cross(q[:, 1], q[:, 2]))
             + np.einsum("ij,ij->i", q[:, 0], np.cross(q[:, 2], q[:, 3])))
        return float(abs(v.sum()) / 6)

    def extent_along(self, direction) -> tuple[float, float]:
        """Where the smooth surface begins and ends along `direction`."""
        if self.IsNull():
            return 0.0, 0.0
        d = np.asarray(direction, np.float64)
        along = self.limit_points(self.display_level()) @ d
        return float(along.min()), float(along.max())

    def as_brep(self):
        """This Sub-D as NURBS (see core/subd_nurbs), worked out once: what
        a hidden-line drawing or a STEP file is given in its place."""
        hit = self._cache.get("brep")
        if hit is None:
            from .subd_nurbs import to_brep
            hit = to_brep(self)
            self._cache["brep"] = hit
        return hit[0]

    def snap_points(self) -> list[tuple[tuple, str]]:
        """End at each cage vertex, mid at each cage edge's middle and
        center at each face's, where the surface puts them; on the cage
        itself when that is what is drawn."""
        V, E = len(self.vertices), self.n_edges
        if self.display == "box":
            c = self.topology.cage
            P = self.vertices
            P = np.concatenate([
                P, (P[c.edges[:, 0]] + P[c.edges[:, 1]]) / 2,
                _scatter(c.face_of_corner, P[c.fv], c.n_faces)
                / c.sizes[:, None]])
        else:
            P = self.limit_points(1)
        out = [(tuple(p), "end") for p in P[:V].tolist()]
        out += [(tuple(p), "mid") for p in P[V:V + E].tolist()]
        out += [(tuple(p), "center") for p in P[V + E:].tolist()]
        return out

    def centroid(self):
        return tuple(self.vertices.mean(axis=0)) if len(self.vertices) \
            else (0.0, 0.0, 0.0)

    def transformed(self, matrix) -> "SubDShape":
        m = np.asarray(matrix, float)
        if m.shape == (3, 3):
            verts = self.vertices @ m.T
            lin = m
        else:
            verts = self.vertices @ m[:3, :3].T + m[:3, 3]
            lin = m[:3, :3]
        if np.linalg.det(lin) < 0:
            # a mirror image turns the faces inside out unless they are
            # walked the other way round
            faces = [tuple(reversed(f)) for f in self.faces()]
            return SubDShape(verts, faces, self.creases, self.corners,
                             display=self.display)
        return SubDShape(verts, topology=self.topology, display=self.display)

    def translated(self, offset) -> "SubDShape":
        return SubDShape(self.vertices + np.asarray(offset, float),
                         topology=self.topology, display=self.display)

    # -- bytes -------------------------------------------------------------

    def to_bytes(self) -> bytes:
        """The cage exactly, in doubles: a cage is small, and every number
        in it is a control point someone placed."""
        c = self.topology.cage
        creases = self.creases
        corners = self.corners
        head = struct.pack("<IIIIIB", len(self.vertices), c.n_faces,
                           len(c.fv), len(creases), len(corners),
                           DISPLAY_MODES.index(self.display))
        ce = np.asarray(list(creases), np.uint32).reshape(-1, 2)
        cs = np.asarray(list(creases.values()), "<f8")
        vi = np.asarray(list(corners), np.uint32)
        vs = np.asarray(list(corners.values()), "<f8")
        return b"".join([
            SUBD_TAG, head,
            np.ascontiguousarray(self.vertices, "<f8").tobytes(),
            np.ascontiguousarray(c.sizes, "<u4").tobytes(),
            np.ascontiguousarray(c.fv, "<u4").tobytes(),
            np.ascontiguousarray(ce, "<u4").tobytes(), cs.tobytes(),
            np.ascontiguousarray(vi, "<u4").tobytes(), vs.tobytes()])

    @classmethod
    def from_bytes(cls, data: bytes) -> "SubDShape":
        at = len(SUBD_TAG)
        nv, nf, nc, ncr, nco, disp = struct.unpack_from("<IIIIIB", data, at)
        at += struct.calcsize("<IIIIIB")

        def take(dtype, count):
            nonlocal at
            out = np.frombuffer(data, dtype, count=count, offset=at)
            at += out.nbytes
            return out
        verts = take("<f8", nv * 3).reshape(-1, 3)
        sizes = take("<u4", nf).astype(np.int64)
        fv = take("<u4", nc).astype(np.int64)
        ce = take("<u4", ncr * 2).reshape(-1, 2)
        cs = take("<f8", ncr)
        vi = take("<u4", nco)
        vs = take("<f8", nco)
        bounds = np.concatenate([[0], np.cumsum(sizes)])
        faces = [fv[bounds[i]:bounds[i + 1]] for i in range(nf)]
        creases = {(int(a), int(b)): float(x) for (a, b), x in zip(ce, cs)}
        corners = {int(v): float(x) for v, x in zip(vi, vs)}
        return cls(verts.copy(), faces, creases, corners,
                   display=DISPLAY_MODES[disp])

    def copy(self) -> "SubDShape":
        return SubDShape(self.vertices.copy(), topology=self.topology,
                         display=self.display)


def _pack_faces(faces, n_verts):
    if faces is None:
        faces = []
    sizes = []
    flat = []
    for f in faces:
        f = [int(i) for i in f]
        if len(f) < 3:
            raise ValueError("a Sub-D face needs at least three corners")
        if len(set(f)) != len(f):
            raise ValueError("a Sub-D face visits a vertex twice")
        if min(f) < 0 or max(f) >= n_verts:
            raise ValueError("a Sub-D face names a vertex that is not there")
        sizes.append(len(f))
        flat.extend(f)
    fo = np.concatenate([[0], np.cumsum(sizes)]).astype(np.int64)
    return np.asarray(flat, np.int64), fo


def _sector_weights(topo: SubDTopology, P: np.ndarray) -> np.ndarray:
    """The cage's sector weights (see SubDShape.sector_weights): for each
    smooth edge's end at a crease, dart or corner, the faces round that
    vertex on its side of the hard creases are walked, and theta is
    pi / F at a crease, 2 pi / F at a dart, and at a corner the angle
    between the two creases bounding them, over F."""
    from .subd_sector import (MAX_CORNER, UNSET, coefficient_from_theta,
                              corner_angle, corner_coefficient)
    c = topo.cage
    W = np.full((c.n_edges, 2), np.nan)
    e_all, t_all, _o, _origin, end_all = topo.tagged_edges(0)
    # SmoothX edges (both ends tagged) are plain at the cage but their
    # halves are not, so their ends are weighed too
    tag, n_hard = c.tags[0], c.tags[1]
    weighted = (tag == 1) | (tag == 2) | ((tag == 3) & (n_hard >= 2))
    a, b = c.edges[:, 0], c.edges[:, 1]
    smooth = ~np.isinf(c.edge_sharp) & (c.edge_nfaces == 2)
    both = np.flatnonzero(smooth & weighted[a] & weighted[b])
    pairs = list(zip(e_all.tolist(), t_all.tolist(), end_all.tolist()))
    pairs += [(e, int(a[e]), 0) for e in both.tolist()]
    pairs += [(e, int(b[e]), 1) for e in both.tolist()]
    if not pairs:
        return W
    twin = c.twin()
    hard = np.isinf(c.edge_sharp)
    nxt, prv, fv = c.next_corner, c.prev_corner, c.fv
    for e, v, end in pairs:
        f0 = c.edge_face0[e]
        start = next(k for k in range(c.fo[f0], c.fo[f0 + 1]) if fv[k] == v)
        faces, bounds = {f0}, []
        for forward in (True, False):
            k = start
            for _ in range(c.n_faces + 1):
                cross = c.corner_edge[prv[k]] if forward else c.corner_edge[k]
                if hard[cross]:
                    bounds.append(int(cross))
                    break
                k2 = twin[prv[k]] if forward else (
                    nxt[twin[k]] if twin[k] >= 0 else -1)
                if k2 < 0 or c.face_of_corner[k2] in faces:
                    break
                faces.add(int(c.face_of_corner[k2]))
                k = k2
        F = len(faces)
        if tag[v] == 2:
            w = coefficient_from_theta(math.pi / F)
        elif tag[v] == 1:
            w = coefficient_from_theta(2 * math.pi / F) if F >= 2 else UNSET
        else:
            if len(bounds) < 2 or bounds[0] == bounds[1]:
                angle = MAX_CORNER
            else:
                ends = [P[int(c.edges[x, 1] if c.edges[x, 0] == v
                              else c.edges[x, 0])] for x in bounds[:2]]
                angle = corner_angle(P[v], ends[0], ends[1])
            w = corner_coefficient(F, angle)
        if w != UNSET:
            W[e, end] = w
    return W


def _build_topology(n_verts, fv, fo, creases, corners) -> SubDTopology:
    probe = _Level(n_verts, fv, fo)
    given_e = np.zeros(probe.n_edges)
    if creases:
        for k, s in creases.items():
            a, b = _edge_key(int(k[0]), int(k[1]))
            key = a * n_verts + b
            i = int(np.searchsorted(probe.edge_key, key))
            if i < probe.n_edges and probe.edge_key[i] == key:
                # Rhino's sharpest semi-sharp edge is four steps
                given_e[i] = float(s) if not math.isfinite(s) \
                    else min(float(s), 4.0)
    given_v = np.zeros(n_verts)
    if corners:
        for v, s in corners.items():
            if 0 <= int(v) < n_verts:
                given_v[int(v)] = float(s)
    topo = SubDTopology(n_verts, fv, fo, given_e, given_v)
    topo.given_edge_sharp = given_e
    topo.given_vert_sharp = given_v
    return topo


# -- drawing ---------------------------------------------------------------

def _normal_rings(lv: _Level):
    """For the smooth vertices of an all-quad level, grouped by valence k:
    the vertices, and the k edge neighbours and k diagonals round each in
    order. Topology only, so worked out once a level."""
    cached = getattr(lv, "_rings", None)
    if cached is not None:
        return cached
    V = lv.n_verts
    rule, _, corner_w = lv.rules()
    twin = lv.twin()
    rot = twin[lv.prev_corner]
    C = len(lv.fv)
    first = np.full(V, -1, np.int64)
    first[lv.fv[::-1]] = np.arange(C)[::-1]
    n = lv.valence
    cand = ((rule == 0) & (corner_w == 0) & (lv.vert_nfaces == n)
            & (n >= 3) & (first >= 0))
    nxt = lv.next_corner
    groups = []
    for k in np.unique(n[cand]).tolist():
        verts = np.flatnonzero(cand & (n == k))
        c = first[verts]
        good = np.ones(len(verts), bool)
        es = np.empty((len(verts), k), np.int64)
        fs = np.empty((len(verts), k), np.int64)
        for i in range(k):
            cs = np.maximum(c, 0)
            es[:, i] = lv.fv[nxt[cs]]
            fs[:, i] = lv.fv[nxt[nxt[cs]]]
            good &= c >= 0
            c = np.where(c >= 0, rot[cs], -1)
        # walked all the way round and back to where it started
        good &= c == first[verts]
        a = 2 * math.pi / k
        A = 1 + math.cos(a) + math.cos(math.pi / k) * math.sqrt(
            2 * (9 + math.cos(a)))
        i = np.arange(k)
        ce = np.stack([A * np.cos(a * i), A * np.sin(a * i)])
        cf = np.stack([np.cos(a * i) + np.cos(a * (i + 1)),
                       np.sin(a * i) + np.sin(a * (i + 1))])
        groups.append((verts[good], es[good], fs[good], ce, cf))
    lv._rings = groups
    return groups


def _limit_normals(lv: _Level, R: np.ndarray):
    """The limit surface's normal at each smooth vertex of an all-quad
    level whose control points are `R`, from the limit tangent masks of
    Halstead, Kass and DeRose (1993); and which vertices that answers.

    Creases, corners and open edges are left to the caller: the surface
    has a normal per side there, not one."""
    V = lv.n_verts
    out = np.zeros((V, 3))
    ok = np.zeros(V, bool)
    for verts, es, fs, ce, cf in _normal_rings(lv):
        Re, Rf = R[es], R[fs]
        t1 = np.einsum("mkd,k->md", Re, ce[0]) + \
            np.einsum("mkd,k->md", Rf, cf[0])
        t2 = np.einsum("mkd,k->md", Re, ce[1]) + \
            np.einsum("mkd,k->md", Rf, cf[1])
        nrm = np.cross(t1, t2)
        length = np.linalg.norm(nrm, axis=1)
        good = length > 1e-300
        out[verts[good]] = nrm[good] / length[good, None]
        ok[verts[good]] = True
    return out, ok


def _render_topology(lv: _Level):
    """How an all-quad level is drawn, which its topology alone decides:
    corners round one vertex share a drawn vertex (and its normal) unless a
    sharp edge parts them. Each corner is joined to the next one round its
    vertex across the edge they share, and those left joined are one."""
    cached = getattr(lv, "_render", None)
    if cached is not None:
        return cached
    C = len(lv.fv)
    twin = lv.twin()
    rot = twin[lv.prev_corner]
    between = lv.corner_edge[lv.prev_corner]
    link = (rot >= 0) & ~(lv.edge_sharp[between] > 0)
    src = np.flatnonzero(link)
    dst = rot[src]
    label = np.arange(C)
    while len(src):
        new = label.copy()
        np.minimum.at(new, src, label[dst])
        np.minimum.at(new, dst, label[src])
        new = new[new]
        if np.array_equal(new, label):
            break
        label = new
    uniq, rv = np.unique(label, return_inverse=True)
    tris = np.stack([rv[0::4], rv[1::4], rv[2::4],
                     rv[0::4], rv[2::4], rv[3::4]], axis=1).reshape(-1, 3)
    drawn = np.flatnonzero(lv.edge_origin >= 0)
    lv._render = (lv.fv[uniq], rv, tris.astype(np.uint32),
                  np.repeat(lv.face_origin, 2).astype(np.int32),
                  lv.edges[drawn], lv.edge_origin[drawn].astype(np.int32))
    return lv._render


def subd_to_display(shape: SubDShape, level: int | None = None):
    """The DisplayMesh the viewport draws: the limit surface, or in box
    mode the cage. Its triangles carry their cage face in
    face_of_triangle and its lines their cage edge in edge_of_segment."""
    from .tessellate import DisplayMesh
    dm = DisplayMesh()
    if shape.IsNull():
        return dm
    if shape.display == "box":
        return _cage_display(shape, dm)
    L = shape.display_level() if level is None else max(1, int(level))
    lv = shape.topology.level(L)
    R = shape.refined(L).positions
    P = shape.limit_points(L)
    vert_of, rv, tris, face_of_tri, edges, edge_ids = _render_topology(lv)
    q = lv.fv.reshape(-1, 4)
    # twice each quad's area, along its normal
    fn = np.cross(P[q[:, 2]] - P[q[:, 0]], P[q[:, 3]] - P[q[:, 1]])
    sector = _scatter(rv, fn[lv.face_of_corner], len(vert_of))
    length = np.linalg.norm(sector, axis=1)
    length[length < 1e-300] = 1.0
    normals = sector / length[:, None]

    exact, ok = _limit_normals(lv, R)
    use = ok[vert_of]
    ex = exact[vert_of[use]]
    # the masks know the surface, not which side is out: the faces do
    flip = np.einsum("ij,ij->i", ex, normals[use]) < 0
    ex[flip] *= -1
    normals[use] = ex

    dm.vertices = P[vert_of]
    dm.normals = normals.astype(np.float32)
    dm.triangles = tris
    dm.face_of_triangle = face_of_tri
    dm.curvature = np.zeros(len(vert_of), np.float32)
    dm.edge_segments = P[edges]
    dm.edge_of_segment = edge_ids
    return dm


def _face_normals(P, c: _Level) -> np.ndarray:
    """Each cage polygon's normal by Newell's method, which a polygon that
    is not quite flat still answers sensibly."""
    cr = np.cross(P[c.fv], P[c.fv[c.next_corner]])
    n = _scatter(c.face_of_corner, cr, c.n_faces)
    length = np.linalg.norm(n, axis=1)
    length[length < 1e-300] = 1.0
    return n / length[:, None]


def _fan(c: _Level):
    """Corner triangles fanning out from each polygon's first corner, and
    the polygon each belongs to."""
    ntri = c.sizes - 2
    face = np.repeat(np.arange(c.n_faces), ntri)
    first = c.fo[face]
    start = np.concatenate([[0], np.cumsum(ntri)[:-1]])
    i = np.arange(len(face)) - start[face] + 1
    return np.stack([first, first + i, first + i + 1], axis=1), face


def _cage_display(shape: SubDShape, dm):
    c = shape.topology.cage
    P = shape.vertices
    tris, face = _fan(c)
    dm.vertices = P[c.fv]
    dm.normals = _face_normals(P, c)[c.face_of_corner].astype(np.float32)
    dm.triangles = tris.astype(np.uint32)
    dm.face_of_triangle = face.astype(np.int32)
    dm.curvature = np.zeros(len(c.fv), np.float32)
    dm.edge_segments = P[c.edges]
    dm.edge_of_segment = np.arange(c.n_edges, dtype=np.int32)
    return dm
