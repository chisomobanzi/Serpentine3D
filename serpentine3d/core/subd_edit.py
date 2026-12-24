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
    na, nb = _newell(PA), _newell(PB)
    ca, cb = PA.mean(axis=0), PB.mean(axis=0)
    # Leaving each face square to it, a Hermite curve between the two
    # middles. Square-on tangents of twice the gap make two faces looking
    # the same way loop out about half the gap: a handle's shape.
    reach = 2.0 * np.linalg.norm(cb - ca) * bulge
    m0, m1 = na * reach, -nb * reach
    offA = PA - ca
    # Facing each other, the second face runs the other way round: A[i]
    # meets B[s - i]. Of the n ways round, the one that does not twist is
    # the one whose two end sections, each carried half way along the
    # curve, line up corner for corner. Pairing corners by how near they
    # are instead chose a half twist between faces of different sizes,
    # which pinched the tube to a blade in the middle.
    # the curve's direction half way: its Hermite derivative at t = 1/2
    half = 1.5 * (cb - ca) - 0.25 * m0 - 0.25 * m1
    from_a = offA @ _turning(na, half).T
    turn_b = _turning(-nb, half)

    def agreement(s):
        fb = (PB[[(s - i) % n for i in range(n)]] - cb) @ turn_b.T
        cos = np.einsum("ij,ij->i", from_a, fb) / np.maximum(
            np.linalg.norm(from_a, axis=1) * np.linalg.norm(fb, axis=1),
            1e-300)
        return float(cos.sum())
    shift = max(range(n), key=agreement)
    match = [B[(shift - i) % n] for i in range(n)]
    offB = np.asarray([cage.points[v] for v in match]) - cb
    rings = [A]
    segments = max(1, int(segments))
    for j in range(1, segments):
        t = j / segments
        h00 = 2 * t ** 3 - 3 * t ** 2 + 1
        h10 = t ** 3 - 2 * t ** 2 + t
        h01 = -2 * t ** 3 + 3 * t ** 2
        h11 = t ** 3 - t ** 2
        centre = h00 * ca + h10 * m0 + h01 * cb + h11 * m1
        tangent = ((6 * t ** 2 - 6 * t) * ca + (3 * t ** 2 - 4 * t + 1) * m0
                   + (-6 * t ** 2 + 6 * t) * cb + (3 * t ** 2 - 2 * t) * m1)
        # Each end's cross-section carried along, turned as the curve
        # turns, and the two blended: blending them as they lie would
        # flatten the tube wherever the ends face different ways.
        from_a = offA @ _turning(na, tangent).T
        from_b = offB @ _turning(-nb, tangent).T
        off = (1 - t) * from_a + t * from_b
        rings.append([cage.add_point(centre + o) for o in off])
    rings.append(match)
    for j in range(segments):
        lo, hi = rings[j], rings[j + 1]
        for i in range(n):
            cage.faces.append([lo[i], lo[(i + 1) % n], hi[(i + 1) % n],
                               hi[i]])
    cage.faces = [f for i, f in enumerate(cage.faces)
                  if i not in (int(f1), int(f2))]
    return cage.shape()


def _turning(a, b) -> np.ndarray:
    """The rotation taking direction `a` to direction `b` the short way."""
    a = np.asarray(a, float) / max(np.linalg.norm(a), 1e-300)
    b = np.asarray(b, float) / max(np.linalg.norm(b), 1e-300)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if c < -1 + 1e-12:
        # straight back: half a turn about anything square to a
        axis = np.cross(a, (1.0, 0.0, 0.0))
        if np.linalg.norm(axis) < 1e-6:
            axis = np.cross(a, (0.0, 1.0, 0.0))
        axis /= np.linalg.norm(axis)
        return 2 * np.outer(axis, axis) - np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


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


def vertex_normals(shape: SubDShape) -> np.ndarray:
    """Each cage vertex's normal: its faces' normals, weighted by their
    size, averaged."""
    P = shape.vertices
    n = np.zeros_like(P)
    for f in shape.faces():
        pts = P[list(f)]
        fn = np.cross(pts, np.roll(pts, -1, axis=0)).sum(axis=0)
        n[list(f)] += fn
    length = np.linalg.norm(n, axis=1)
    length[length < 1e-300] = 1.0
    return n / length[:, None]


def offset(shape: SubDShape, distance: float, solid: bool = True,
           ) -> SubDShape:
    """The cage moved `distance` in along its normals (out if negative).
    Solid, the original and the moved copy are both kept, the copy turned
    inside out, and every open edge joined to its copy by a rim: an open
    cup's cage becomes a cup with a wall."""
    cage = _Cage(shape)
    n = vertex_normals(shape)
    V = len(cage.points)
    inner = [cage.add_point(cage.points[v] - n[v] * float(distance))
             for v in range(V)]
    if not solid:
        cage.points = cage.points[V:]
        return cage.shape()
    outer_faces = [list(f) for f in cage.faces]
    rims = []
    for (a, b), users in cage.edge_faces().items():
        if len(users) != 1:
            continue
        fi, k = users[0]
        f = outer_faces[fi]
        u, w = f[k], f[(k + 1) % len(f)]
        rims.append([w, u, inner[u], inner[w]])
    cage.faces = (outer_faces
                  + [[inner[v] for v in reversed(f)] for f in outer_faces]
                  + rims)
    for (a, b), s in list(cage.creases.items()):
        cage.creases[_key(inner[a], inner[b])] = s
    return cage.shape()


def join(shapes, tol: float | None = None) -> SubDShape:
    """Sub-Ds as one cage, their vertices welded where they meet and their
    faces turned to agree: two halves become one, open edges stitched."""
    from .subd_build import _orient
    pts, faces, creases, corners = [], [], {}, {}
    for s in shapes:
        base = len(pts)
        pts.extend(np.asarray(s.vertices, float))
        faces.extend([[base + v for v in f] for f in s.faces()])
        for (a, b), x in s.creases.items():
            creases[(base + a, base + b)] = x
        for v, x in s.corners.items():
            corners[base + v] = x
    P = np.asarray(pts, float)
    if tol is None:
        span = float(np.linalg.norm(P.max(axis=0) - P.min(axis=0)))
        tol = max(span * 1e-7, 1e-9)
    keys = {}
    canon = []
    for p in P:
        k = tuple(np.round(p / tol).astype(np.int64))
        canon.append(keys.setdefault(k, len(keys)))
    faces = [[canon[v] for v in f] for f in faces]
    faces = [f for f in faces if len(set(f)) == len(f)]
    first = {}
    for i, c in enumerate(canon):
        first.setdefault(c, i)
    welded = np.asarray([P[first[c]] for c in range(len(keys))])
    cage = _Cage(shapes[0])
    cage.points = list(welded)
    cage.faces = _orient(faces)
    cage.creases = {_key(canon[a], canon[b]): x
                    for (a, b), x in creases.items()}
    cage.corners = {canon[v]: x for v, x in corners.items()}
    return cage.shape()


# -- bevel -------------------------------------------------------------------

def bevel_edges(shape: SubDShape, edges, width: float) -> SubDShape:
    """Cage edges bevelled: each becomes a strip `width` in from it on
    both faces, the way a chamfer cuts a box's edge, so the smooth surface
    turns that corner more tightly. Worked face corner by face corner, so
    any number of bevelled edges may meet at a vertex:

    - a corner on one bevelled edge slides along its other edge;
    - a corner between two bevelled edges is inset into its face;
    - a corner beside a slid edge on both sides gives up its vertex to the
      two slid points, and on one side takes the slid point in beside it.

    What is left open round a vertex (where a bevel ends among four or
    more edges, or where three bevelled edges meet) gets a face of its
    own. `width` is held under half of every edge it slides along."""
    keys = shape.edge_keys()
    chosen = {keys[int(e)] for e in edges if 0 <= int(e) < len(keys)}
    if not chosen:
        return shape
    cage = _Cage(shape)
    P = [np.asarray(p, float) for p in cage.points]
    by_edge = cage.edge_faces()
    for k in chosen:
        if len(by_edge.get(k, [])) != 2:
            raise ValueError("only edges with a face on both sides can be "
                             "bevelled")
    old_open = {k for k, users in by_edge.items() if len(users) == 1}

    # which unselected edges a bevel slides along, and how far it can go
    slid = set()
    reach = []
    for f in cage.faces:
        n = len(f)
        for i, v in enumerate(f):
            u, x = f[i - 1], f[(i + 1) % n]
            before, after = _key(u, v) in chosen, _key(v, x) in chosen
            if before and not after:
                slid.add((v, x))
            if after and not before:
                slid.add((v, u))
            if before or after:
                reach += [np.linalg.norm(P[u] - P[v]),
                          np.linalg.norm(P[x] - P[v])]
    w = min(float(width), 0.45 * min(reach)) if reach else float(width)

    slide = {}
    on_edge = {}                      # slide vertex -> the edge it is on

    def slid_point(v, other):
        if (v, other) not in slide:
            d = P[other] - P[v]
            slide[(v, other)] = cage.add_point(P[v] + d / np.linalg.norm(d)
                                               * w)
            on_edge[slide[(v, other)]] = _key(v, other)
        return slide[(v, other)]

    replaced = {}                     # (face, vertex) -> what took its place
    out = []
    for fi, f in enumerate(cage.faces):
        n = len(f)
        new = []
        for i, v in enumerate(f):
            u, x = f[i - 1], f[(i + 1) % n]
            before, after = _key(u, v) in chosen, _key(v, x) in chosen
            if before and after:
                du = (P[u] - P[v]) / np.linalg.norm(P[u] - P[v])
                dx = (P[x] - P[v]) / np.linalg.norm(P[x] - P[v])
                q = cage.add_point(P[v] + (du + dx) * w)
                new.append(q)
                replaced[(fi, v)] = q
            elif before:
                q = slid_point(v, x)
                new.append(q)
                replaced[(fi, v)] = q
            elif after:
                q = slid_point(v, u)
                new.append(q)
                replaced[(fi, v)] = q
            else:
                back, ahead = (v, u) in slid, (v, x) in slid
                if back:
                    new.append(slid_point(v, u))
                if not (back and ahead):
                    new.append(v)
                if ahead:
                    new.append(slid_point(v, x))
        out.append(new)
    # a strip for each bevelled edge, between the corners that replaced its
    # ends on the face either side
    for (a, b) in chosen:
        (f1, k1), (f2, k2) = by_edge[(a, b)]
        if cage.faces[f1][k1] != a:
            (f1, k1), (f2, k2) = (f2, k2), (f1, k1)
        # f1 walks a -> b, f2 walks b -> a
        out.append([replaced[(f1, b)], replaced[(f1, a)],
                    replaced[(f2, a)], replaced[(f2, b)]])
        s = cage.creases.pop((a, b), None)
        if s:
            cage.creases[_key(replaced[(f1, a)], replaced[(f1, b)])] = s
            cage.creases[_key(replaced[(f2, a)], replaced[(f2, b)])] = s
    for (v, other), q in slide.items():
        s = cage.creases.get(_key(v, other))
        if s:
            cage.creases[_key(v, q)] = s
            cage.creases[_key(q, other)] = s
    cage.faces = out

    # what the bevel left open round a vertex gets a face; a hole the cage
    # had already (its open edges, now perhaps cut by slid points) stays
    def was_open(p, q):
        if _key(p, q) in old_open:
            return True
        for one, two in ((p, q), (q, p)):
            if one in on_edge:
                e = on_edge[one]
                if e in old_open and (two in e or on_edge.get(two) == e):
                    return True
        return False
    rim = []
    for (p, q), users in cage.edge_faces().items():
        if len(users) == 1:
            fi, k = users[0]
            f = cage.faces[fi]
            rim.append((f[(k + 1) % len(f)], f[k]))
    for loop in _loops(rim):
        pairs = list(zip(loop, loop[1:] + loop[:1]))
        if not any(was_open(p, q) for p, q in pairs):
            cage.faces.append(loop)
    return cage.shape()
