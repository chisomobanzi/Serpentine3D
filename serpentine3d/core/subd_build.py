"""Making Sub-D cages: primitives, and conversions from meshes and B-reps.

Every builder returns a SubDShape whose faces go round anticlockwise seen
from outside, which is what its shading and its volume take for granted.
Primitives whose size is a radius (sphere, torus, a cylinder's barrel)
have their cage fitted so the smooth surface, not the cage, is that size;
a box's cage is the box picked, and its surface rounds off inside it, as
Rhino's does.
"""

from __future__ import annotations

import math

import numpy as np

from .subd import INF, SubDShape, _scatter


def _unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-300 else v


def _frame(xdir, normal):
    z = _unit(normal)
    x = np.asarray(xdir, float)
    x = _unit(x - np.dot(x, z) * z)
    return x, np.cross(z, x), z


def _outward(verts, faces, outward_of):
    """`faces` each turned to go round anticlockwise about the direction
    `outward_of(centre of face)` gives."""
    out = []
    P = np.asarray(verts, float)
    for f in faces:
        pts = P[list(f)]
        n = np.cross(pts, np.roll(pts, -1, axis=0)).sum(axis=0)
        c = pts.mean(axis=0)
        out.append(tuple(f) if np.dot(n, outward_of(c)) >= 0
                   else tuple(reversed(f)))
    return out


def limit_matrix(shape: SubDShape) -> np.ndarray:
    """The matrix taking cage vertices to where their limits land. The
    rules are linear in the points, so running them on the identity
    writes the matrix out a column per cage vertex."""
    topo = shape.topology
    eye = np.eye(len(shape.vertices))
    return topo.level(1).limit_points(
        topo.level(0).refine_points(eye))[: len(eye)]


def _fit(shape: SubDShape, target, rounds: int = 3) -> SubDShape:
    """Move the cage so each cage vertex's limit lands where `target` (a
    function of the limit points, returning where they should be) says:
    the limits are put on the target, and the cage that has exactly those
    limits solved for. A target that is a projection onto a surface is
    met in one round; the rest mop up what a projection's choice of point
    moved."""
    A = limit_matrix(shape)
    V = shape.vertices
    for _ in range(rounds):
        want = target(A @ V)
        try:
            V = np.linalg.solve(A, want)
        except np.linalg.LinAlgError:
            V = np.linalg.lstsq(A, want, rcond=None)[0]
    return shape.with_vertices(V)


# -- primitives -------------------------------------------------------------

def box(origin, size, counts=(2, 2, 2), xdir=(1, 0, 0),
        normal=(0, 0, 1)) -> SubDShape:
    """A box's cage: `size` (dx, dy, dz) from the corner `origin` along
    the frame (xdir, normal x xdir, normal), each side cut `counts`
    times."""
    nx, ny, nz = (max(1, int(c)) for c in counts)
    dx, dy, dz = (float(s) for s in size)
    x, y, z = _frame(xdir, normal)
    o = np.asarray(origin, float)
    index = {}
    verts = []

    def vid(i, j, k):
        key = (i, j, k)
        if key not in index:
            index[key] = len(verts)
            verts.append(o + x * dx * i / nx + y * dy * j / ny
                         + z * dz * k / nz)
        return index[key]

    faces = []
    for i in (0, nx):
        for j in range(ny):
            for k in range(nz):
                faces.append((vid(i, j, k), vid(i, j + 1, k),
                              vid(i, j + 1, k + 1), vid(i, j, k + 1)))
    for j in (0, ny):
        for i in range(nx):
            for k in range(nz):
                faces.append((vid(i, j, k), vid(i + 1, j, k),
                              vid(i + 1, j, k + 1), vid(i, j, k + 1)))
    for k in (0, nz):
        for i in range(nx):
            for j in range(ny):
                faces.append((vid(i, j, k), vid(i + 1, j, k),
                              vid(i + 1, j + 1, k), vid(i, j + 1, k)))
    centre = o + (x * dx + y * dy + z * dz) / 2
    faces = _outward(verts, faces, lambda c: c - centre)
    # a box drawn downward still faces out
    return SubDShape(np.asarray(verts), faces)


def sphere(center, radius: float, divisions: int = 2,
           xdir=(1, 0, 0), normal=(0, 0, 1)) -> SubDShape:
    """A quad sphere: a cube's cage blown out until the smooth surface is
    the sphere, to well under a thousandth of its radius."""
    r = float(radius)
    c = np.asarray(center, float)
    n = max(1, int(divisions))
    cube = box((-1, -1, -1), (2, 2, 2), (n, n, n))
    x, y, z = _frame(xdir, normal)
    rot = np.stack([x, y, z], axis=1)
    pts = cube.vertices / np.linalg.norm(cube.vertices, axis=1)[:, None]
    shape = cube.with_vertices(c + (pts * r) @ rot.T)

    def onto(lim):
        d = lim - c
        return c + d * (r / np.linalg.norm(d, axis=1))[:, None]
    return _fit(shape, onto)


def cylinder(base, radius: float, height: float, around: int = 8,
             vertical: int = 1, caps: bool = True, creased_rims=False,
             xdir=(1, 0, 0), normal=(0, 0, 1)) -> SubDShape:
    """A barrel `around` faces round and `vertical` high, its smooth side
    at `radius`; closed with one polygon at each end unless `caps` is
    False, and with those rims creased if asked."""
    n = max(3, int(around))
    m = max(1, int(vertical))
    x, y, z = _frame(xdir, normal)
    b = np.asarray(base, float)
    h = float(height)
    verts = []
    for k in range(m + 1):
        for i in range(n):
            a = 2 * math.pi * i / n
            verts.append(b + z * h * k / m
                         + radius * (math.cos(a) * x + math.sin(a) * y))
    faces = []
    for k in range(m):
        for i in range(n):
            j = (i + 1) % n
            faces.append((k * n + i, k * n + j, (k + 1) * n + j,
                          (k + 1) * n + i))
    axis_mid = b + z * h / 2

    def outward(cen):
        d = cen - axis_mid
        along = np.dot(d, z)
        radial = d - along * z
        if np.linalg.norm(radial) < 1e-9 * max(abs(h), 1):
            return z * along
        return radial
    if caps:
        faces.append(tuple(range(n)))
        faces.append(tuple(range(m * n, (m + 1) * n)))
    faces = _outward(verts, faces, outward)
    creases = {}
    if creased_rims:
        for k in (0, m):
            for i in range(n):
                creases[(k * n + i, k * n + (i + 1) % n)] = INF
    shape = SubDShape(np.asarray(verts), faces, creases)
    # The barrel is fitted by one scale of its radius, taken where it is
    # straightest, half way up: scaling the rings about the axis scales
    # every limit point's distance from it, so one ratio is exact.
    lim = shape.limit_points(1)[: len(verts)]
    d = lim - b
    radial = d - np.outer(d @ z, z)
    mid = np.argsort(np.abs(d @ z - h / 2))[:n]
    got = float(np.linalg.norm(radial[mid], axis=1).mean())
    if got < 1e-300:
        return shape
    V = np.asarray(verts)
    dv = V - b
    along = np.outer(dv @ z, z)
    return shape.with_vertices(b + along + (dv - along) * (radius / got))


def torus(center, major: float, minor: float, around: int = 8,
          tube: int = 6, xdir=(1, 0, 0), normal=(0, 0, 1)) -> SubDShape:
    """A ring `around` faces round and `tube` faces round its tube, its
    smooth surface fitted to the two radii."""
    n, m = max(3, int(around)), max(3, int(tube))
    x, y, z = _frame(xdir, normal)
    c = np.asarray(center, float)
    R, r = float(major), float(minor)
    verts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        d = math.cos(t) * x + math.sin(t) * y
        for j in range(m):
            p = 2 * math.pi * j / m
            verts.append(c + d * (R + r * math.cos(p)) + z * r * math.sin(p))
    faces = []
    for i in range(n):
        for j in range(m):
            a, b2 = i * m + j, ((i + 1) % n) * m + j
            faces.append((a, b2, ((i + 1) % n) * m + (j + 1) % m,
                          i * m + (j + 1) % m))

    def ring_centre(pt):
        d = pt - c
        d = d - np.dot(d, z) * z
        return c + _unit(d) * R
    faces = _outward(verts, faces, lambda q: q - ring_centre(q))
    shape = SubDShape(np.asarray(verts), faces)

    def onto(lim):
        d = lim - c
        h = d @ z
        flat = d - h[:, None] * z
        fl = np.linalg.norm(flat, axis=1)
        fl[fl < 1e-300] = 1
        rc = c + flat * (R / fl)[:, None]
        off = lim - rc
        on = np.linalg.norm(off, axis=1)
        on[on < 1e-300] = 1
        return rc + off * (r / on)[:, None]
    return _fit(shape, onto)


def plane(origin, size, counts=(2, 2), xdir=(1, 0, 0),
          normal=(0, 0, 1)) -> SubDShape:
    """An open sheet: its corners stay where they are put, its edges are
    the cubic B-splines of the cage's."""
    nx, ny = (max(1, int(k)) for k in counts)
    dx, dy = (float(s) for s in size)
    x, y, z = _frame(xdir, normal)
    o = np.asarray(origin, float)
    verts = [o + x * dx * i / nx + y * dy * j / ny
             for j in range(ny + 1) for i in range(nx + 1)]
    faces = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            faces.append((a, a + 1, a + nx + 2, a + nx + 1))
    sign = 1 if dx * dy >= 0 else -1
    faces = _outward(verts, faces, lambda q: z * sign)
    return SubDShape(np.asarray(verts), faces)


def cone(base, radius: float, height: float, around: int = 8,
         vertical: int = 2, caps: bool = True, xdir=(1, 0, 0),
         normal=(0, 0, 1)) -> SubDShape:
    """Rings narrowing to an apex, which a fan of triangles closes."""
    n = max(3, int(around))
    m = max(1, int(vertical))
    x, y, z = _frame(xdir, normal)
    b = np.asarray(base, float)
    verts = []
    for k in range(m):
        rk = radius * (1 - k / m)
        for i in range(n):
            a = 2 * math.pi * i / n
            verts.append(b + z * height * k / m
                         + rk * (math.cos(a) * x + math.sin(a) * y))
    apex = len(verts)
    verts.append(b + z * height)
    faces = []
    for k in range(m - 1):
        for i in range(n):
            j = (i + 1) % n
            faces.append((k * n + i, k * n + j, (k + 1) * n + j,
                          (k + 1) * n + i))
    top = (m - 1) * n
    for i in range(n):
        faces.append((top + i, top + (i + 1) % n, apex))
    if caps:
        faces.append(tuple(range(n)))
    mid = b + z * height / 3
    faces = _outward(verts, faces, lambda q: q - mid)
    return SubDShape(np.asarray(verts), faces)


# -- conversions ------------------------------------------------------------

def _orient(faces: list[list[int]]) -> list[list[int]]:
    """Faces turned so neighbours agree which way round they go: each face
    is reached across an edge and turned to match the face it came from."""
    from collections import defaultdict, deque
    by_edge = defaultdict(list)
    for fi, f in enumerate(faces):
        for a, b in zip(f, f[1:] + f[:1]):
            by_edge[(min(a, b), max(a, b))].append(fi)
    faces = [list(f) for f in faces]
    done = [False] * len(faces)
    for seed in range(len(faces)):
        if done[seed]:
            continue
        done[seed] = True
        todo = deque([seed])
        while todo:
            fi = todo.popleft()
            f = faces[fi]
            for a, b in zip(f, f[1:] + f[:1]):
                for gi in by_edge[(min(a, b), max(a, b))]:
                    if gi == fi or done[gi]:
                        continue
                    g = faces[gi]
                    # a neighbour that agrees walks this edge b -> a
                    agrees = any(p == b and q == a
                                 for p, q in zip(g, g[1:] + g[:1]))
                    if not agrees:
                        faces[gi] = g[::-1]
                    done[gi] = True
                    todo.append(gi)
    return faces


def _quads_from_triangles(P, tris, max_bend_deg=20.0):
    """Pairs of triangles that make a good convex quad, merged: the
    flattest pairs first. What is left over stays a triangle."""
    from collections import defaultdict
    n_t = len(tris)
    normals = []
    for t in tris:
        a, b, c = P[t[0]], P[t[1]], P[t[2]]
        normals.append(_unit(np.cross(b - a, c - a)))
    by_edge = defaultdict(list)
    for ti, t in enumerate(tris):
        for k in range(3):
            a, b = t[k], t[(k + 1) % 3]
            by_edge[(min(a, b), max(a, b))].append((ti, k))
    cos_lim = math.cos(math.radians(max_bend_deg))
    pairs = []
    for (a, b), users in by_edge.items():
        if len(users) != 2:
            continue
        (t1, k1), (t2, k2) = users
        if np.dot(normals[t1], normals[t2]) < cos_lim:
            continue
        T1, T2 = tris[t1], tris[t2]
        # the quad goes round T1 from the far side of the shared edge
        apex1 = T1[(k1 + 2) % 3]
        apex2 = T2[(k2 + 2) % 3]
        quad = [T1[(k1 + 1) % 3], apex1, T1[k1], apex2]
        # T1 walks a -> b at k1; the quad is then b, apex1, a, apex2 in
        # T1's sense: check it is convex and not folded
        pts = P[quad]
        nrm = normals[t1] + normals[t2]
        ok = True
        for i in range(4):
            e1 = pts[(i + 1) % 4] - pts[i]
            e2 = pts[(i + 2) % 4] - pts[(i + 1) % 4]
            if np.dot(np.cross(e1, e2), nrm) <= 1e-12:
                ok = False
                break
        if not ok:
            continue
        # squarer quads first: how far its corners are from right angles
        score = 0.0
        for i in range(4):
            e1 = _unit(pts[(i + 1) % 4] - pts[i])
            e2 = _unit(pts[(i - 1) % 4] - pts[i])
            score += abs(np.dot(e1, e2))
        pairs.append((score - np.dot(normals[t1], normals[t2]), t1, t2,
                      quad))
    pairs.sort(key=lambda p: p[0])
    used = [False] * n_t
    faces = []
    for _score, t1, t2, quad in pairs:
        if used[t1] or used[t2]:
            continue
        used[t1] = used[t2] = True
        # the quad's corners in T1's own order round
        faces.append(quad[::-1] if False else quad)
    for ti, t in enumerate(tris):
        if not used[ti]:
            faces.append(list(t))
    return faces


def from_mesh(mesh, quads: bool = True) -> SubDShape:
    """A cage from a triangle mesh: coincident vertices joined, the
    triangles turned to agree, and (by default) paired into quads where a
    pair makes a good flat one."""
    from .mesh import _weld
    V = np.asarray(mesh.vertices, float)
    pts, canon = _weld(V)
    tris = canon[np.asarray(mesh.triangles, np.int64)]
    keep = ((tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2])
            & (tris[:, 0] != tris[:, 2]))
    tris = [list(t) for t in tris[keep].tolist()]
    if not tris:
        raise ValueError("this mesh has no faces to make a cage of")
    # each pair of faces may only share an edge once each way; repeated
    # triangles are dropped
    seen = set()
    uniq = []
    for t in tris:
        key = tuple(sorted(t))
        if key not in seen:
            seen.add(key)
            uniq.append(t)
    oriented = _orient(uniq)
    faces = (_quads_from_triangles(pts, oriented) if quads
             else oriented)
    used = sorted({v for f in faces for v in f})
    remap = {v: i for i, v in enumerate(used)}
    shape = SubDShape(pts[used], [[remap[v] for v in f] for f in faces])
    return _facing_out(shape)


def _facing_out(shape: SubDShape) -> SubDShape:
    """A closed cage whose faces were all turned the wrong way round, as
    a mesh's can be, turned back."""
    c = shape.topology.cage
    if not np.all(c.edge_nfaces == 2):
        return shape
    P = shape.vertices
    vol = np.einsum("ij,ij->i", P[c.fv],
                    np.cross(P[c.fv[c.next_corner]],
                             P[c.fv[c.next_corner[c.next_corner]]]))
    # fan volume from each face's corners, signed by the faces' winding
    if vol.sum() >= 0:
        return shape
    return SubDShape(P, [tuple(reversed(f)) for f in shape.faces()],
                     shape.creases, shape.corners, display=shape.display)


def from_brep(shape) -> SubDShape:
    """A cage from a B-rep. Flat faces with straight edges (a box, an
    extruded polyline, anything made of polygons) become those polygons
    exactly; a single untrimmed NURBS surface becomes its control net;
    anything else is meshed first and goes the mesh's way."""
    from . import geometry as g
    poly = _polyhedron(shape)
    if poly is not None:
        return poly
    net = _control_net(shape)
    if net is not None:
        return net
    from .mesh import mesh_from_brep
    return from_mesh(mesh_from_brep(shape))


def _polyhedron(shape):
    from . import geometry as g
    from . import occ
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
    from OCP.GeomAbs import GeomAbs_CurveType
    from OCP.TopExp import TopExp_Explorer
    faces = g.faces_of(shape)
    if not faces:
        return None
    lo, hi = g.bbox(shape)
    tol = max(float(np.linalg.norm(np.subtract(hi, lo))) * 1e-7, 1e-9)
    points: list = []
    keys: dict = {}

    def vid(p):
        key = tuple(int(round(c / tol)) for c in p)
        if key not in keys:
            keys[key] = len(points)
            points.append(p)
        return keys[key]
    polys = []
    for face in faces:
        try:
            normal = np.asarray(g.face_normal(face))
        except g.GeometryError:
            return None
        n_wires = 0
        exp = TopExp_Explorer(face, occ.WIRE)
        while exp.More():
            n_wires += 1
            exp.Next()
        if n_wires != 1:
            return None              # a hole has no place in a cage
        outer = BRepTools.OuterWire_s(face)
        walk = BRepTools_WireExplorer(outer, face)
        loop = []
        while walk.More():
            edge = occ.to_edge(walk.Current())
            if BRepAdaptor_Curve(edge).GetType() != \
                    GeomAbs_CurveType.GeomAbs_Line:
                return None
            v = occ.to_vertex(walk.CurrentVertex())
            loop.append(vid(g.pnt_tuple(occ.point_of_vertex(v))))
            walk.Next()
        # straight edges that carry on in a line are one cage edge
        if len(loop) < 3:
            return None
        P = np.asarray([points[i] for i in loop], float)
        n = np.cross(P, np.roll(P, -1, axis=0)).sum(axis=0)
        if np.dot(n, normal) < 0:
            loop = loop[::-1]
        polys.append(loop)
    return SubDShape(np.asarray(points, float), polys)


def _control_net(shape):
    from . import geometry as g
    faces = g.faces_of(shape)
    if len(faces) != 1:
        return None
    try:
        pts, grid = g.surface_control_points(shape)
    except Exception:                                      # noqa: BLE001
        return None
    if grid is None:
        return None
    nu, nv = grid
    if nu < 2 or nv < 2:
        return None
    P = np.asarray(pts, float).reshape(-1, 3)
    if len(P) != nu * nv:
        return None
    faces_ = []
    for i in range(nu - 1):
        for j in range(nv - 1):
            a = i * nv + j
            faces_.append((a, a + nv, a + nv + 1, a + 1))
    sub = SubDShape(P, faces_)
    # turned to face the way the surface does
    try:
        dm = sub.limit_points(1)
        del dm
    except Exception:                                      # noqa: BLE001
        return None
    return sub


# -- pipes -------------------------------------------------------------------

def pipe(frames, radius: float, sides: int = 4, caps: bool = True,
         closed: bool = False) -> SubDShape:
    """A tube along a path, its cross-section `sides` faces round: a ring
    of cage vertices at each frame (origin, tangent, up), quads between
    them, and a polygon closing each end unless `caps` is False. A closed
    path joins its last ring to its first, the frames' twist spread along
    it so the seam does not show. The cage is fitted so the smooth tube
    is `radius` round, half way along."""
    sides = max(3, int(sides))
    F = [(np.asarray(o, float), _unit(t), _unit(u)) for o, t, u in frames]
    if closed and len(F) > 2 and np.allclose(F[0][0], F[-1][0]):
        F = F[:-1]
    n = len(F)
    if n < 2:
        raise ValueError("a pipe needs a path at least two points long")
    twist = 0.0
    if closed:
        # carried all the way round, the frame comes back turned about the
        # tangent; spread that turn along the path so the ends meet
        o0, t0, u0 = F[0]
        _o, t1, u1 = F[-1]
        side0 = np.cross(t0, u0)
        u1p = u1 - np.dot(u1, t0) * t0
        twist = math.atan2(np.dot(u1p, side0), np.dot(u1p, u0))
    verts = []
    for k, (o, t, u) in enumerate(F):
        s = np.cross(t, u)
        turn = -twist * k / n if closed else 0.0
        for i in range(sides):
            a = 2 * math.pi * i / sides + math.pi / sides + turn
            verts.append(o + radius * (math.cos(a) * u + math.sin(a) * s))
    faces = []
    rows = n if closed else n - 1
    for k in range(rows):
        k2 = (k + 1) % n
        for i in range(sides):
            j = (i + 1) % sides
            faces.append((k * sides + i, k * sides + j, k2 * sides + j,
                          k2 * sides + i))
    origin_of = [F[k][0] for k in range(n)]
    oriented = []
    P = np.asarray(verts)
    for f in faces:
        ks = {v // sides for v in f}
        mid = np.mean([origin_of[k] for k in ks], axis=0)
        oriented.append(_outward(P, [f], lambda c, m=mid: c - m)[0])
    if caps and not closed:
        start = tuple(range(sides))
        end = tuple(range((n - 1) * sides, n * sides))
        oriented += _outward(P, [start], lambda c: -F[0][1])
        oriented += _outward(P, [end], lambda c: F[-1][1])
    shape = SubDShape(P, oriented)
    # one scale of the rings about their own middles, read half way along
    lim = shape.limit_points(1)[: len(P)]
    k = n // 2
    ring = slice(k * sides, (k + 1) * sides)
    got = float(np.linalg.norm(lim[ring] - F[k][0], axis=1).mean())
    if got < 1e-300:
        return shape
    centres = np.repeat(np.asarray(origin_of), sides, axis=0)
    return shape.with_vertices(centres + (P - centres) * (radius / got))


# -- pipe networks -------------------------------------------------------------

_FACTOR_CACHE: dict = {}


def _cage_factor(sides: int) -> float:
    """How much bigger than the smooth tube a ring of `sides` cage points
    has to be: measured once on a long straight tube."""
    if sides not in _FACTOR_CACHE:
        frames = [((x, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
                  for x in np.linspace(0, 20, 11)]
        t = pipe(frames, 1.0, sides=sides, caps=False)
        mid = t.vertices[5 * sides:6 * sides]
        _FACTOR_CACHE[sides] = float(np.hypot(mid[:, 1], mid[:, 2]).mean())
    return _FACTOR_CACHE[sides]


def _rmf(points, tangents, closed: bool = False):
    """Rotation-minimising frames (origin, tangent, up) along a polyline,
    by Wang's double reflection: each up is the last one carried forward by
    the least rotation that lines the tangents up."""
    P = [np.asarray(p, float) for p in points]
    T = [_unit(t) for t in tangents]
    seed = np.array([0.0, 0.0, 1.0])
    if abs(np.dot(seed, T[0])) > 0.9:
        seed = np.array([1.0, 0.0, 0.0])
    up = _unit(seed - np.dot(seed, T[0]) * T[0])
    out = [(P[0], T[0], up)]
    for k in range(1, len(P)):
        v1 = P[k] - P[k - 1]
        c1 = float(np.dot(v1, v1))
        if c1 < 1e-300:
            out.append((P[k], T[k], up))
            continue
        rL = up - (2 / c1) * np.dot(v1, up) * v1
        tL = T[k - 1] - (2 / c1) * np.dot(v1, T[k - 1]) * v1
        v2 = T[k] - tL
        c2 = float(np.dot(v2, v2))
        up = rL if c2 < 1e-300 else rL - (2 / c2) * np.dot(v2, rL) * v2
        up = _unit(up - np.dot(up, T[k]) * T[k])
        out.append((P[k], T[k], up))
    return out


def _hull(P: np.ndarray) -> list[tuple]:
    """The convex hull of a few dozen points as outward triangles of their
    indices. Worked out on a copy of the points nudged by a ten-millionth
    of their spread, so points that lie exactly in one plane (a ring's do,
    and often a side's) cannot fall through it."""
    n = len(P)
    span = float(np.linalg.norm(P.max(axis=0) - P.min(axis=0))) or 1.0
    Q = P + np.random.default_rng(75).normal(size=P.shape) * span * 1e-7
    eps = span * 1e-12
    a = 0
    b = int(np.argmax(np.linalg.norm(Q - Q[a], axis=1)))
    ab = Q[b] - Q[a]
    c = int(np.argmax(np.linalg.norm(np.cross(Q - Q[a], ab), axis=1)))
    nrm = np.cross(ab, Q[c] - Q[a])
    d = int(np.argmax(np.abs((Q - Q[a]) @ nrm)))
    faces = [(a, b, c), (a, c, d), (a, d, b), (b, d, c)]
    inside = Q[[a, b, c, d]].mean(axis=0)

    def normal(f):
        return np.cross(Q[f[1]] - Q[f[0]], Q[f[2]] - Q[f[0]])
    faces = [f if np.dot(normal(f), Q[f[0]] - inside) > 0
             else (f[0], f[2], f[1]) for f in faces]
    for p in range(n):
        if p in (a, b, c, d):
            continue
        seen = [f for f in faces if np.dot(normal(f), Q[p] - Q[f[0]]) > eps]
        if not seen:
            continue
        edges = {(f[i], f[(i + 1) % 3]) for f in seen for i in range(3)}
        horizon = [(u, w) for (u, w) in edges if (w, u) not in edges]
        faces = [f for f in faces if f not in seen]
        faces += [(u, w, p) for (u, w) in horizon]
    return faces


def _junction(P, rings) -> list | None:
    """Faces joining the tube ends `rings` (lists of point indices into P)
    meeting at a node: the hull of all their points with each ring's own
    face taken out, its triangles paired into quads where they make good
    ones. None when the tubes come in too close for every ring to be a
    face of that hull, which is the caller's cue to leave them apart."""
    idx = [v for r in rings for v in r]
    local = {v: i for i, v in enumerate(idx)}
    tris = _hull(np.asarray([P[v] for v in idx]))
    ring_of = {}
    for k, r in enumerate(rings):
        for v in r:
            ring_of[local[v]] = k
    kept, dropped = [], [0] * len(rings)
    for t in tris:
        owners = {ring_of[v] for v in t}
        if len(owners) == 1:
            dropped[owners.pop()] += 1
        else:
            kept.append(list(t))
    if any(dropped[k] != len(r) - 2 for k, r in enumerate(rings)):
        return None
    used = {v for t in tris for v in t}
    if len(used) != len(idx):
        return None
    pts = np.asarray([P[v] for v in idx])
    faces = _quads_from_triangles(pts, kept)
    return [[idx[v] for v in f] for f in faces]


def pipe_network(curves, radius: float, sides: int = 4, caps: bool = True,
                 notes: list | None = None) -> list[SubDShape]:
    """Curves wrapped in Sub-D tubes, as one network: curves that meet end
    to end are one tube, and where three or more meet the tubes are joined
    at the node. Each piece of the network that hangs together is one
    Sub-D. Free ends are capped unless `caps` is False. Anything that could
    not be joined is said in `notes`."""
    from . import geometry as g
    sides = max(3, int(sides))
    r = float(radius)
    rc = r * _cage_factor(sides)
    curves = list(curves)
    ends, closed_ones = [], []
    for i, c in enumerate(curves):
        if g.is_closed_curve(c):
            closed_ones.append(i)
        else:
            a, b = g.curve_endpoints(c)
            ends.append((i, np.asarray(a, float), np.asarray(b, float)))
    lo = np.min([e[1] for e in ends] + [e[2] for e in ends], axis=0) \
        if ends else np.zeros(3)
    hi = np.max([e[1] for e in ends] + [e[2] for e in ends], axis=0) \
        if ends else np.ones(3)
    tol = max(float(np.linalg.norm(hi - lo)) * 1e-6, 1e-9)
    nodes: list = []

    def node_of(p):
        for k, q in enumerate(nodes):
            if np.linalg.norm(q - p) <= tol:
                return k
        nodes.append(p)
        return len(nodes) - 1
    at = {}                                  # curve -> (start node, end node)
    touching: dict = {}                      # node -> [(curve, which end)]
    for i, a, b in ends:
        na, nb = node_of(a), node_of(b)
        at[i] = (na, nb)
        touching.setdefault(na, []).append((i, 0))
        touching.setdefault(nb, []).append((i, 1))
    degree = {k: len(v) for k, v in touching.items()}

    # chains: walked through every node where exactly two curves meet
    chains, done = [], set()

    def walk(i, forward):
        chain = []
        while True:
            done.add(i)
            chain.append((i, forward))
            here = at[i][1] if forward else at[i][0]
            if degree.get(here, 0) != 2:
                return chain, here, False
            nxt = [(j, e) for j, e in touching[here] if j != i or
                   (at[i][0] == at[i][1])]
            nxt = [(j, e) for j, e in nxt if j not in done]
            if not nxt:
                return chain, here, True
            i, e = nxt[0]
            forward = e == 0
    for k in range(len(nodes)):
        if degree.get(k, 0) == 2:
            continue
        for i, e in touching.get(k, []):
            if i not in done:
                chain, last, loop = walk(i, e == 0)
                chains.append((k, last, chain, False))
    for i, _a, _b in ends:
        if i not in done:
            chain, last, loop = walk(i, True)
            chains.append((at[i][0], last, chain, True))
    for i in closed_ones:
        chains.append((None, None, [(i, True)], True))

    def sample(chain):
        pts, tans = [], []
        for i, forward in chain:
            length = g.curve_length(curves[i])
            count = max(3, min(200, int(round(length / (2 * r))) + 1))
            fr = g.sample_curve_frames(curves[i], count)
            o = [np.asarray(f[0], float) for f in fr]
            t = [np.asarray(f[1], float) for f in fr]
            if not forward:
                o, t = o[::-1], [-x for x in t[::-1]]
            if pts:
                # a joint is mitred: its ring is square to the way in and
                # the way out alike, not to the curve it happened to end
                tans[-1] = _unit(_unit(tans[-1]) + _unit(t[0]))
                o, t = o[1:], t[1:]
            pts += o
            tans += t
        if len(chain) and np.allclose(pts[0], pts[-1]):
            # where a loop closes on itself, the same
            tans[0] = tans[-1] = _unit(_unit(tans[0]) + _unit(tans[-1]))
        return pts, tans

    sampled = [sample(ch[2]) for ch in chains]
    junctions = [k for k in range(len(nodes)) if degree.get(k, 0) >= 3]
    gap = {}
    for k in junctions:
        dirs = []
        for ci, (s, e, _ch, loop) in enumerate(chains):
            pts, _t = sampled[ci]
            if s == k:
                dirs.append(_unit(pts[1] - pts[0]))
            if e == k:
                dirs.append(_unit(pts[-2] - pts[-1]))
        worst = math.pi
        for i in range(len(dirs)):
            for j in range(i + 1, len(dirs)):
                ang = math.acos(max(-1.0, min(1.0, float(
                    np.dot(dirs[i], dirs[j])))))
                worst = min(worst, ang)
        gap[k] = rc * max(1.5, 1.1 / max(math.sin(worst / 2), 0.1))
    apart = set()
    for _attempt in range(4):
        built = _build_network(chains, sampled, nodes, gap, apart, rc,
                               sides, caps)
        if built[1]:
            for k in built[1]:
                if _attempt < 2:
                    gap[k] *= 1.6
                else:
                    apart.add(k)
            continue
        break
    shapes, failed = built
    if notes is not None and apart:
        notes.append(f"{len(apart)} node(s) where tubes meet too closely "
                     "were left as separate capped ends.")
    return shapes


def _trim(pts, tans, cut_start: float, cut_end: float):
    """A polyline with `cut_start` taken off its start and `cut_end` off
    its end, by length along it."""
    P = [np.asarray(p, float) for p in pts]
    T = list(tans)
    seg = [float(np.linalg.norm(P[i + 1] - P[i])) for i in range(len(P) - 1)]
    total = sum(seg)
    if cut_start + cut_end > 0.8 * total:
        scale = 0.8 * total / max(cut_start + cut_end, 1e-300)
        cut_start *= scale
        cut_end *= scale
    s = np.concatenate([[0.0], np.cumsum(seg)])

    def at(d):
        k = int(np.searchsorted(s, d, side="right") - 1)
        k = max(0, min(k, len(seg) - 1))
        f = (d - s[k]) / max(seg[k], 1e-300)
        return P[k] + (P[k + 1] - P[k]) * f, _unit(P[k + 1] - P[k])
    spacing = total / max(len(seg), 1)
    keep = [i for i in range(len(P))
            if cut_start + 0.4 * spacing < s[i] < total - cut_end
            - 0.4 * spacing]
    outP, outT = [], []
    if cut_start > 0:
        p, t = at(cut_start)
        outP.append(p)
        outT.append(t)
    outP += [P[i] for i in keep]
    outT += [T[i] for i in keep]
    if cut_end > 0:
        p, t = at(total - cut_end)
        outP.append(p)
        outT.append(t)
    if cut_start <= 0:
        outP.insert(0, P[0])
        outT.insert(0, T[0])
    if cut_end <= 0:
        outP.append(P[-1])
        outT.append(T[-1])
    return outP, outT


def _build_network(chains, sampled, nodes, gap, apart, rc, sides, caps):
    """(shapes, nodes whose junction failed) for one choice of gaps."""
    verts: list = []
    faces: list = []
    owner: list = []                  # which chain each face came from
    ends_at: dict = {}                # node -> [(chain, ring)]
    for ci, (s, e, _ch, loop) in enumerate(chains):
        pts, tans = sampled[ci]
        if loop:
            if np.allclose(pts[0], pts[-1]):
                pts, tans = pts[:-1], tans[:-1]
            frames = _rmf(pts, tans)
            # carried once more round to its start, the frame comes back
            # turned about the tangent; that turn is spread along the loop
            o0, t0, u0 = frames[0]
            back = _rmf([frames[-1][0], o0], [frames[-1][1], t0])
            u_end = back[-1][2]
            turn = math.atan2(float(np.dot(t0, np.cross(u_end, u0))),
                              float(np.dot(u_end, u0)))
            base = len(verts)
            n = len(frames)
            for k, (o, t, u) in enumerate(frames):
                side = np.cross(t, u)
                for i in range(sides):
                    a = (2 * math.pi * i / sides + math.pi / sides
                         + turn * k / n)
                    verts.append(o + rc * (math.cos(a) * u
                                           + math.sin(a) * side))
            for k in range(n):
                k2 = (k + 1) % n
                for i in range(sides):
                    j2 = (i + 1) % sides
                    faces.append([base + k * sides + i, base + k * sides + j2,
                                  base + k2 * sides + j2,
                                  base + k2 * sides + i])
                    owner.append(ci)
            continue
        cs = gap.get(s, 0.0) if (s in gap and s not in apart) else 0.0
        ce = gap.get(e, 0.0) if (e in gap and e not in apart) else 0.0
        P, T = _trim(pts, tans, cs, ce)
        frames = _rmf(P, T)
        base = len(verts)
        for o, t, u in frames:
            side = np.cross(t, u)
            for i in range(sides):
                a = 2 * math.pi * i / sides + math.pi / sides
                verts.append(o + rc * (math.cos(a) * u + math.sin(a) * side))
        n = len(frames)
        ring = [[base + k * sides + i for i in range(sides)]
                for k in range(n)]
        for k in range(n - 1):
            for i in range(sides):
                j = (i + 1) % sides
                faces.append([ring[k][i], ring[k][j], ring[k + 1][j],
                              ring[k + 1][i]])
                owner.append(ci)
        for node, rng, outward in ((s, ring[0], False),
                                   (e, ring[-1], True)):
            if node in gap and node not in apart:
                ends_at.setdefault(node, []).append((ci, rng))
            elif caps:
                faces.append(list(rng) if outward else list(rng[::-1]))
                owner.append(ci)
    failed = []
    links = []
    P = np.asarray(verts, float)
    for node, items in ends_at.items():
        joint = _junction(P, [rng for _ci, rng in items])
        if joint is None:
            failed.append(node)
            continue
        faces += joint
        owner += [items[0][0]] * len(joint)
        links.append([ci for ci, _r in items])
    if failed:
        return [], failed
    # chains joined at a node are one object
    parent = list(range(len(chains)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for group in links:
        for ci in group[1:]:
            parent[find(ci)] = find(group[0])
    pieces: dict = {}
    for f, ci in zip(faces, owner):
        pieces.setdefault(find(ci), []).append(f)
    shapes = []
    for fs in pieces.values():
        used = sorted({v for f in fs for v in f})
        remap = {v: i for i, v in enumerate(used)}
        shapes.append(SubDShape(P[used], [[remap[v] for v in f] for f in fs]))
    return shapes, []
