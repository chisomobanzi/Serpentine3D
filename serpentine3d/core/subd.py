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
from dataclasses import dataclass

import numpy as np

INF = math.inf

# Display: subdivide until the cage has made about this many quads, at
# least two steps and at most four. Four steps make 256 quads of each
# cage quad, which is smoother than a screen shows; past the budget a
# big cage is drawn a step coarser rather than slowly.
_DISPLAY_QUADS = 200_000
_MIN_LEVEL, _MAX_LEVEL = 2, 4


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
        child_s = np.where(np.isfinite(s), np.maximum(s - 1.0, 0.0), INF)
        sharp_all = np.concatenate([np.repeat(child_s, 2),
                                    np.zeros(len(spoke_key))])
        origin_all = np.concatenate([np.repeat(self.edge_origin, 2),
                                     np.full(len(spoke_key), -1, np.int64)])

        vs = np.zeros(n_child)
        own = self.vert_sharp
        vs[:V] = np.where(np.isfinite(own), np.maximum(own - 1.0, 0.0), INF)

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

    def refine_points(self, P: np.ndarray) -> np.ndarray:
        """Where this level's vertices `P` go one step down."""
        V, E, F = self.n_verts, self.n_edges, self.n_faces
        sizes = self.sizes
        FP = _scatter(self.face_of_corner, P[self.fv], F) / sizes[:, None]

        e0, e1 = self.edges[:, 0], self.edges[:, 1]
        mid = (P[e0] + P[e1]) * 0.5
        f0 = np.maximum(self.edge_face0, 0)
        f1 = np.maximum(self.edge_face1, 0)
        smooth_e = (P[e0] + P[e1] + FP[f0] + FP[f1]) * 0.25
        w = np.clip(np.nan_to_num(self.edge_sharp, posinf=1.0), 0.0, 1.0)
        w = np.where(self.edge_nfaces == 2, w, 1.0)[:, None]
        EP = smooth_e * (1 - w) + mid * w

        n = np.maximum(self.valence, 1).astype(np.float64)
        nf = np.maximum(self.vert_nfaces, 1).astype(np.float64)
        Q = _scatter(self.fv, FP[self.face_of_corner], V) / nf[:, None]
        R = _scatter(np.concatenate([e0, e1]),
                     np.concatenate([mid, mid]), V) / n[:, None]
        smooth_v = (Q + 2 * R + (n - 3)[:, None] * P) / n[:, None]

        count, ends, others, _ = self.sharp_info
        osum = _scatter(ends, P[others], V)
        crease_v = (osum + 6 * P) / 8

        rule, weight, corner_w = self.rules()
        wv = weight[:, None]
        VP = np.where((rule == 1)[:, None],
                      crease_v * wv + smooth_v * (1 - wv),
                      np.where((rule == 2)[:, None],
                               P * wv + smooth_v * (1 - wv),
                               smooth_v))
        cw = corner_w[:, None]
        VP = VP * (1 - cw) + P * cw
        # a vertex on no face at all has nothing to move toward
        lonely = self.vert_nfaces == 0
        if lonely.any():
            VP[lonely] = P[lonely]
        return np.concatenate([VP, EP, FP])

    # -- the limit ---------------------------------------------------------

    def limit_points(self, P: np.ndarray) -> np.ndarray:
        """Where on the limit surface each of this level's vertices lands.

        Exact for smooth vertices of an all-quad level, and for creases and
        corners; a vertex mid-way through a semi-sharp crease's last steps
        is blended between the two, as its next step would be.
        """
        V = self.n_verts
        e0, e1 = self.edges[:, 0], self.edges[:, 1]
        n = np.maximum(self.valence, 1).astype(np.float64)
        esum = _scatter(np.concatenate([e0, e1]),
                        np.concatenate([P[e1], P[e0]]), V)
        # the vertex across each quad from each corner
        diag = self.fv[self.next_corner[self.next_corner]]
        fsum = _scatter(self.fv, P[diag], V)
        smooth = ((n * n)[:, None] * P + 4 * esum + fsum) \
            / (n * (n + 5))[:, None]

        count, ends, others, _ = self.sharp_info
        osum = _scatter(ends, P[others], V)
        crease = (osum + 4 * P) / 6

        rule, weight, corner_w = self.rules()
        wv = weight[:, None]
        L = np.where((rule == 1)[:, None], crease * wv + smooth * (1 - wv),
                     np.where((rule == 2)[:, None],
                              P * wv + smooth * (1 - wv), smooth))
        cw = corner_w[:, None]
        L = L * (1 - cw) + P * cw
        lonely = self.vert_nfaces == 0
        if lonely.any():
            L[lonely] = P[lonely]
        return L


class SubDTopology:
    """A cage's faces and creases, and the steps of subdivision they make.

    Built once per change of faces or creases and shared by every shape
    that differs from it only in vertex positions."""

    def __init__(self, n_verts: int, fv, fo, edge_sharp=None,
                 vert_sharp=None):
        self.levels = [_Level(n_verts, fv, fo, edge_sharp, vert_sharp)]

    @property
    def cage(self) -> _Level:
        return self.levels[0]

    def level(self, k: int) -> _Level:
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

    __slots__ = ("vertices", "topology", "_cache", "__weakref__")

    def __init__(self, vertices, faces=None, creases=None, corners=None, *,
                 topology: SubDTopology | None = None):
        verts = np.ascontiguousarray(np.asarray(vertices, np.float64)
                                     .reshape(-1, 3))
        self.vertices = verts
        if topology is None:
            fv, fo = _pack_faces(faces, len(verts))
            topology = _build_topology(len(verts), fv, fo, creases, corners)
        elif len(verts) != topology.cage.n_verts:
            raise ValueError("vertex count does not match the topology")
        self.topology = topology
        self._cache = {}

    # -- the cage ----------------------------------------------------------

    @property
    def n_faces(self) -> int:
        return self.topology.cage.n_faces

    @property
    def n_edges(self) -> int:
        return self.topology.cage.n_edges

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
        return SubDShape(self.vertices, self.faces(), merged, self.corners)

    def with_corners(self, corners: dict) -> "SubDShape":
        merged = self.corners
        for v, s in corners.items():
            if s and s > 0:
                merged[int(v)] = float(s)
            else:
                merged.pop(int(v), None)
        return SubDShape(self.vertices, self.faces(), self.creases, merged)

    def with_vertices(self, vertices) -> "SubDShape":
        """The same cage with its vertices somewhere else."""
        return SubDShape(vertices, topology=self.topology)

    # -- subdivision -------------------------------------------------------

    def refined(self, level: int) -> SubDLevel:
        """The cage subdivided `level` times."""
        key = ("refined", level)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        if level == 0:
            P = self.vertices
        else:
            P = self.refined(level - 1).positions
            P = self.topology.level(level - 1).refine_points(P)
        out = SubDLevel(self.topology.level(level), P, level,
                        len(self.vertices))
        V0 = len(self.vertices)
        cage = self.topology.cage

        def edge_midpoint_index(edge, _V0=V0):
            return _V0 + self.edge_index(edge)
        out.edge_midpoint_index = edge_midpoint_index
        del cage
        self._cache[key] = out
        return out

    def limit_points(self, level: int) -> np.ndarray:
        """Each vertex of the `level`-times subdivided cage, pushed onto the
        limit surface. Level 0 is refined once first: the limit rules want
        quads."""
        level = max(int(level), 1)
        key = ("limit", level)
        hit = self._cache.get(key)
        if hit is None:
            lv = self.refined(level)
            hit = lv.topo.limit_points(lv.positions)
            self._cache[key] = hit
        return hit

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
        """The limit surface's box: the cage's would be too big, and every
        smooth surface sits inside its cage."""
        if not len(self.vertices):
            return ((0, 0, 0), (0, 0, 0))
        pts = self.limit_points(self.display_level())
        return (tuple(pts.min(axis=0)), tuple(pts.max(axis=0)))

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
            return SubDShape(verts, faces, self.creases, self.corners)
        return SubDShape(verts, topology=self.topology)

    def translated(self, offset) -> "SubDShape":
        return SubDShape(self.vertices + np.asarray(offset, float),
                         topology=self.topology)

    def copy(self) -> "SubDShape":
        return SubDShape(self.vertices.copy(), topology=self.topology)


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


def _build_topology(n_verts, fv, fo, creases, corners) -> SubDTopology:
    probe = _Level(n_verts, fv, fo)
    given_e = np.zeros(probe.n_edges)
    if creases:
        for k, s in creases.items():
            a, b = _edge_key(int(k[0]), int(k[1]))
            key = a * n_verts + b
            i = int(np.searchsorted(probe.edge_key, key))
            if i < probe.n_edges and probe.edge_key[i] == key:
                given_e[i] = float(s)
    given_v = np.zeros(n_verts)
    if corners:
        for v, s in corners.items():
            if 0 <= int(v) < n_verts:
                given_v[int(v)] = float(s)
    topo = SubDTopology(n_verts, fv, fo, given_e, given_v)
    topo.given_edge_sharp = given_e
    topo.given_vert_sharp = given_v
    return topo
