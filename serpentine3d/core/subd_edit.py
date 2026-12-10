"""Editing a Sub-D cage's topology: deleting, extruding, inserting edge
loops, merging, bridging, filling, bevelling and mirroring.

Each edit takes a SubDShape and gives a new one. The cage is small (a
few thousand faces at most), so the edits are written as plain Python
over lists of polygons, through _Cage, which keeps the creases and
corners on the edges and vertices that survive and drops the vertices
nothing uses any more.
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np

from .subd import SubDShape


def _key(a, b):
    return (a, b) if a < b else (b, a)


class _Cage:
    """A cage being edited: points, polygons, creases and corners."""

    def __init__(self, shape: SubDShape):
        self.points = [np.asarray(p, float) for p in shape.vertices]
        self.faces = [list(f) for f in shape.faces()]
        self.creases = dict(shape.creases)
        self.corners = dict(shape.corners)
        self.display = shape.display

    def add_point(self, p) -> int:
        self.points.append(np.asarray(p, float))
        return len(self.points) - 1

    def edge_faces(self) -> dict:
        """{edge key: [(face, position of the edge's first corner)]}."""
        out = defaultdict(list)
        for fi, f in enumerate(self.faces):
            n = len(f)
            for k in range(n):
                out[_key(f[k], f[(k + 1) % n])].append((fi, k))
        return out

    def shape(self) -> SubDShape:
        faces = [f for f in self.faces if len(f) >= 3]
        if not faces:
            raise ValueError("that would leave the Sub-D with no faces")
        used = sorted({v for f in faces for v in f})
        remap = {v: i for i, v in enumerate(used)}
        edges = {_key(remap[a], remap[b])
                 for f in faces for a, b in zip(f, f[1:] + f[:1])}
        creases = {}
        for (a, b), s in self.creases.items():
            if a in remap and b in remap:
                k = _key(remap[a], remap[b])
                if k in edges:
                    creases[k] = s
        corners = {remap[v]: s for v, s in self.corners.items()
                   if v in remap}
        pts = np.asarray([self.points[v] for v in used], float)
        return SubDShape(pts, [[remap[v] for v in f] for f in faces],
                         creases, corners, display=self.display)


def delete_faces(shape: SubDShape, faces) -> SubDShape:
    """The cage without these faces (by cage face index)."""
    gone = {int(f) for f in faces}
    cage = _Cage(shape)
    cage.faces = [f for i, f in enumerate(cage.faces) if i not in gone]
    return cage.shape()


def delete_vertices(shape: SubDShape, vertices) -> SubDShape:
    """The cage without these vertices, or any face that used one."""
    gone = {int(v) for v in vertices}
    return delete_faces(shape, [i for i, f in enumerate(shape.faces())
                                if gone.intersection(f)])


def _newell(points) -> np.ndarray:
    P = np.asarray(points, float)
    n = np.cross(P, np.roll(P, -1, axis=0)).sum(axis=0)
    length = np.linalg.norm(n)
    return n / length if length > 1e-300 else n


# -- extrude ---------------------------------------------------------------

def extrude_faces(shape: SubDShape, faces, offset=None,
                  distance: float | None = None) -> SubDShape:
    """Faces pulled out of the cage with walls round them.

    Neighbouring faces go as one region with one wall round its outline.
    `offset` moves them all by one vector; `distance` along each vertex's
    normal (the mean of the region's faces there). Each face keeps its
    number, so whoever was holding it is holding the moved one; the walls
    come after every face there was.
    """
    region = sorted({int(f) for f in faces if 0 <= int(f) < shape.n_faces})
    if not region:
        return shape
    cage = _Cage(shape)
    inside = set(region)
    normals: dict = defaultdict(lambda: np.zeros(3))
    for f in region:
        n = _newell([cage.points[v] for v in cage.faces[f]])
        for v in cage.faces[f]:
            normals[v] = normals[v] + n
    copy = {}
    for f in region:
        for v in cage.faces[f]:
            if v in copy:
                continue
            if offset is not None:
                d = np.asarray(offset, float)
            else:
                n = normals[v]
                length = np.linalg.norm(n)
                d = (n / length if length > 1e-300 else n) * float(
                    distance or 0.0)
            copy[v] = cage.add_point(cage.points[v] + d)
    walls = []
    for (a, b), users in cage.edge_faces().items():
        mine = [(fi, k) for fi, k in users if fi in inside]
        if len(mine) != 1 or len(users) - len(mine) > 1:
            continue
        fi, k = mine[0]
        f = cage.faces[fi]
        u, w = f[k], f[(k + 1) % len(f)]       # the region walks u -> w
        walls.append([u, w, copy[w], copy[u]])
    for f in region:
        cage.faces[f] = [copy[v] for v in cage.faces[f]]
    cage.faces.extend(walls)
    return cage.shape()


def extrude_edges(shape: SubDShape, edges, offset) -> SubDShape:
    """Open edges grown out into new faces, a strip along each run."""
    cage = _Cage(shape)
    keys = shape.edge_keys()
    by_edge = cage.edge_faces()
    d = np.asarray(offset, float)
    copy = {}
    new = []
    for e in edges:
        a, b = keys[int(e)]
        users = by_edge.get((a, b), [])
        if len(users) != 1:
            continue                  # only an open edge has room to grow
        fi, k = users[0]
        f = cage.faces[fi]
        u, w = f[k], f[(k + 1) % len(f)]
        for v in (u, w):
            if v not in copy:
                copy[v] = cage.add_point(cage.points[v] + d)
        new.append([w, u, copy[u], copy[w]])
    cage.faces.extend(new)
    return cage.shape()


# -- edge loops --------------------------------------------------------------

def _ring(cage: _Cage, start: tuple):
    """The quads an edge ring crosses from edge `start`, as (face, k): the
    ring enters face across its edge k and leaves across k + 2. Walked
    both ways from the start until a polygon that is not a quad, an open
    edge, or the ring closing on itself."""
    by_edge = cage.edge_faces()
    steps = []
    users = by_edge.get(start, [])
    closed = False
    for first in users[:2]:
        seen_here = set()
        fi, k = first
        while True:
            f = cage.faces[fi]
            if len(f) != 4 or fi in seen_here:
                break
            if any(s[0] == fi for s in steps):
                closed = True
                break
            seen_here.add(fi)
            steps.append((fi, k))
            a, b = f[(k + 2) % 4], f[(k + 3) % 4]
            nxt = [u for u in by_edge.get(_key(a, b), []) if u[0] != fi]
            if len(nxt) != 1:
                break
            fi, k = nxt[0]
        if closed:
            break
    return steps


def insert_edge_ring(shape: SubDShape, edge: int, t: float = 0.5) -> SubDShape:
    """An edge loop through the ring of quads across `edge`, cutting each
    edge of the ring a fraction `t` of the way along it (measured the same
    way round the whole ring)."""
    cage = _Cage(shape)
    start = shape.edge_keys()[int(edge)]
    steps = _ring(cage, start)
    if not steps:
        return shape
    cuts: dict = {}               # (from, to) along the ring's sense -> new

    def cut(u, w):
        """The new vertex on edge u -> w, a fraction t from u."""
        if (u, w) in cuts:
            return cuts[(u, w)]
        if (w, u) in cuts:
            return cuts[(w, u)]
        p = cage.points[u] * (1 - t) + cage.points[w] * t
        cuts[(u, w)] = cage.add_point(p)
        return cuts[(u, w)]

    # walk the ring in order so the cuts run the same way round it: in
    # quad v0 v1 v2 v3 entered across v0 v1, the far edge is v2 v3, and v0
    # sits opposite v3 (and v1 opposite v2)
    oriented = {}
    for fi, k in steps:
        f = cage.faces[fi]
        v0, v1, v2, v3 = (f[(k + i) % 4] for i in range(4))
        if _key(v0, v1) in oriented:
            u, w = oriented[_key(v0, v1)]
        else:
            u, w = v0, v1
            oriented[_key(v0, v1)] = (u, w)
        # v0 <-> v3 and v1 <-> v2 sit opposite each other
        far = (v3, v2) if u == v0 else (v2, v3)
        oriented.setdefault(_key(v2, v3), far)
    split_faces = {}
    for fi, k in steps:
        f = cage.faces[fi]
        v0, v1, v2, v3 = (f[(k + i) % 4] for i in range(4))
        a = cut(*oriented[_key(v0, v1)])
        b = cut(*oriented[_key(v2, v3)])
        split_faces[fi] = ([v0, a, b, v3], [a, v1, v2, b])
    # the polygons at the ring's ends, and any other face on a cut edge,
    # take the new vertex into their outline
    for fi, f in enumerate(cage.faces):
        if fi in split_faces:
            continue
        out = []
        n = len(f)
        for i in range(n):
            u, w = f[i], f[(i + 1) % n]
            out.append(u)
            if (u, w) in cuts:
                out.append(cuts[(u, w)])
            elif (w, u) in cuts:
                out.append(cuts[(w, u)])
        cage.faces[fi] = out
    for fi, (one, two) in split_faces.items():
        cage.faces[fi] = one
        cage.faces.append(two)
    for (u, w), m in cuts.items():
        s = cage.creases.get(_key(u, w))
        if s:
            cage.creases[_key(u, m)] = s
            cage.creases[_key(m, w)] = s
    return cage.shape()


# -- merge, dissolve ---------------------------------------------------------

def _loops(half_edges: list[tuple[int, int]]) -> list[list[int]]:
    """Directed edges chained into closed loops of vertices."""
    nxt = defaultdict(list)
    for u, w in half_edges:
        nxt[u].append(w)
    loops = []
    used = set()
    for u, w in half_edges:
        if (u, w) in used:
            continue
        loop = [u]
        used.add((u, w))
        cur = w
        while cur != u:
            loop.append(cur)
            options = [x for x in nxt[cur] if (cur, x) not in used]
            if not options:
                return []
            used.add((cur, options[0]))
            cur = options[0]
        loops.append(loop)
    return loops


def merge_faces(shape: SubDShape, faces) -> SubDShape:
    """Faces that touch, made one polygon: what is left is their outline.
    A group whose outline is more than one loop (a ring of faces round a
    hole) cannot be one polygon and is refused."""
    group = sorted({int(f) for f in faces if 0 <= int(f) < shape.n_faces})
    if len(group) < 2:
        return shape
    cage = _Cage(shape)
    inside = set(group)
    half = []
    for fi in group:
        f = cage.faces[fi]
        for k in range(len(f)):
            u, w = f[k], f[(k + 1) % len(f)]
            if not any(g in inside and g != fi
                       for g, _k in cage.edge_faces()[_key(u, w)]):
                half.append((u, w))
    loops = _loops(half)
    if len(loops) != 1:
        raise ValueError("those faces do not make one polygon: they must "
                         "touch, and not go round a hole")
    keep = group[0]
    cage.faces[keep] = loops[0]
    cage.faces = [f for i, f in enumerate(cage.faces)
                  if i == keep or i not in inside]
    return cage.shape()


def dissolve_edges(shape: SubDShape, edges) -> SubDShape:
    """Edges taken out, each merging the two faces either side of it."""
    keys = [shape.edge_keys()[int(e)] for e in edges]
    out = shape
    for key in keys:
        cage = _Cage(out)
        users = cage.edge_faces().get(key, [])
        if len(users) != 2 or users[0][0] == users[1][0]:
            continue
        (fa, ka), (fb, kb) = users
        out = merge_faces(out, [fa, fb])
    return out


# -- bridge, fill --------------------------------------------------------------

def bridge_faces(shape: SubDShape, f1: int, f2: int, segments: int = 3,
                 bulge: float = 1.0) -> SubDShape:
    """Two faces with the same number of sides taken out and joined by a
    tube, `segments` long, that leaves each face square to it and curves
    between them: a handle from two faces of a body. `bulge` scales how
    far the tube carries on square to each face before it turns."""
    cage = _Cage(shape)
    A = list(cage.faces[int(f1)])
    B = list(cage.faces[int(f2)])
    if len(A) != len(B):
        raise ValueError("bridging needs two faces with the same number of "
                         f"sides ({len(A)} and {len(B)})")
    n = len(A)
    PA = np.asarray([cage.points[v] for v in A])
    PB = np.asarray([cage.points[v] for v in B])
    # facing each other, the second face runs the other way round: A[i]
    # meets B[s - i]; take the turn that keeps the tube least twisted
    best, shift = None, 0
    for s in range(n):
        d = sum(np.sum((PA[i] - PB[(s - i) % n]) ** 2) for i in range(n))
        if best is None or d < best:
            best, shift = d, s
    match = [B[(shift - i) % n] for i in range(n)]
    na, nb = _newell(PA), _newell(PB)
    ca, cb = PA.mean(axis=0), PB.mean(axis=0)
    reach = np.linalg.norm(cb - ca) * bulge
    m0, m1 = na * reach, -nb * reach
    rings = [A]
    segments = max(1, int(segments))
    for j in range(1, segments):
        t = j / segments
        h00 = 2 * t ** 3 - 3 * t ** 2 + 1
        h10 = t ** 3 - 2 * t ** 2 + t
        h01 = -2 * t ** 3 + 3 * t ** 2
        h11 = t ** 3 - t ** 2
        ring = []
        centre = h00 * ca + h10 * m0 + h01 * cb + h11 * m1
        for i in range(n):
            pa = cage.points[A[i]]
            pb = cage.points[match[i]]
            # each corner carried along the centre's path, its offset
            # from the centre blended from one face's to the other's
            off = (1 - t) * (pa - ca) + t * (pb - cb)
            ring.append(cage.add_point(centre + off))
        rings.append(ring)
    rings.append(match)
    for j in range(segments):
        lo, hi = rings[j], rings[j + 1]
        for i in range(n):
            cage.faces.append([lo[i], lo[(i + 1) % n], hi[(i + 1) % n],
                               hi[i]])
    cage.faces = [f for i, f in enumerate(cage.faces)
                  if i not in (int(f1), int(f2))]
    return cage.shape()


def fill_hole(shape: SubDShape, edge: int) -> SubDShape:
    """The hole whose rim open edge `edge` is on, closed with one face."""
    cage = _Cage(shape)
    key = shape.edge_keys()[int(edge)]
    by_edge = cage.edge_faces()
    if len(by_edge.get(key, [])) != 1:
        raise ValueError("that edge is not on the rim of a hole")
    # the rim walked the way its faces walk it, then turned round: the new
    # face goes the other way along every edge
    rim = []
    for (a, b), users in by_edge.items():
        if len(users) == 1:
            fi, k = users[0]
            f = cage.faces[fi]
            rim.append((f[(k + 1) % len(f)], f[k]))
    loops = _loops(rim)
    for loop in loops:
        pairs = {_key(loop[i], loop[(i + 1) % len(loop)])
                 for i in range(len(loop))}
        if key in pairs:
            cage.faces.append(loop)
            return cage.shape()
    raise ValueError("could not follow that hole's rim all the way round")


# -- mirror, subdivide, inset ------------------------------------------------

def reflect(shape: SubDShape, plane_point, plane_normal,
            tol: float | None = None) -> SubDShape:
    """The cage and its mirror image as one, welded along the plane: a
    half modelled open on the plane becomes the whole. Faces lying in the
    plane go, since the halves meet there."""
    o = np.asarray(plane_point, float)
    n = np.asarray(plane_normal, float)
    n = n / np.linalg.norm(n)
    P = shape.vertices
    if tol is None:
        lo, hi = shape.bbox()
        tol = max(float(np.linalg.norm(np.subtract(hi, lo))) * 1e-6, 1e-9)
    dist = (P - o) @ n
    on = np.abs(dist) <= tol
    faces = [list(f) for f in shape.faces()
             if not np.all(on[list(f)])]
    V = len(P)
    mirror = {}
    pts = [p for p in P]
    for v in range(V):
        if on[v]:
            mirror[v] = v
            pts[v] = P[v] - dist[v] * n     # exactly on the plane
        else:
            mirror[v] = len(pts)
            pts.append(P[v] - 2 * dist[v] * n)
    out = faces + [[mirror[v] for v in reversed(f)] for f in faces]
    creases = dict(shape.creases)
    for (a, b), s in shape.creases.items():
        creases[_key(mirror[a], mirror[b])] = s
    corners = dict(shape.corners)
    for v, s in shape.corners.items():
        corners[mirror[v]] = s
    cage = _Cage(shape)
    cage.points = [np.asarray(p, float) for p in pts]
    cage.faces = out
    cage.creases = creases
    cage.corners = corners
    return cage.shape()


def subdivide(shape: SubDShape) -> SubDShape:
    """The cage one step of subdivision finer, with the same surface: the
    finer cage's creases are the steps the old ones had left."""
    lv = shape.refined(1)
    topo = lv.topo
    keys = {}
    for i, (a, b) in enumerate(topo.edges.tolist()):
        # the halves of the old edges carry what sharpness they had left;
        # an open edge's halves are open in the new cage by themselves
        s = topo.edge_sharp[i]
        if s > 0 and topo.edge_nfaces[i] == 2:
            keys[(a, b)] = float(s)
    corners = {int(v): float(topo.vert_sharp[v])
               for v in np.flatnonzero(topo.vert_sharp > 0)
               if not (topo.valence[v] == 2 and topo.vert_nfaces[v] == 1)}
    return SubDShape(lv.positions, lv.faces(), keys, corners,
                     display=shape.display)


def inset_faces(shape: SubDShape, faces, fraction: float = 0.2) -> SubDShape:
    """A smaller copy of each face inside it, `fraction` of the way in to
    its middle, with a ring of quads between: the start of a boss, a hole
    or a button. The inner face keeps the face's number."""
    cage = _Cage(shape)
    t = float(fraction)
    rings = []
    for fi in sorted({int(f) for f in faces if 0 <= int(f) < shape.n_faces}):
        f = cage.faces[fi]
        c = np.mean([cage.points[v] for v in f], axis=0)
        inner = [cage.add_point(c + (1 - t) * (cage.points[v] - c))
                 for v in f]
        n = len(f)
        for i in range(n):
            rings.append([f[i], f[(i + 1) % n], inner[(i + 1) % n],
                          inner[i]])
        cage.faces[fi] = inner
    cage.faces.extend(rings)
    return cage.shape()
