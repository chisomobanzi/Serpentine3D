"""Shape tessellation: TopoDS_Shape -> numpy arrays for the GL viewport."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np

from ..utils.math3d import offsets_from, origin_between
from . import occ, geometry
from .occ import (
    BRepMesh_IncrementalMesh, TopExp_Explorer, TopLoc_Location,
    GCPnts_TangentialDeflection, TopAbs_Orientation,
)
from .spatial import build_index

_UNINDEXED = object()

_LOCALS = ("local", "local_edges", "local_isos", "local_points")


def _extent(*arrays) -> tuple:
    """(lo, hi) over every point in `arrays`, without joining them."""
    lows, highs = [], []
    for a in arrays:
        if len(a):
            flat = a.reshape(-1, 3)
            lows.append(np.asarray(flat.min(axis=0), np.float64))
            highs.append(np.asarray(flat.max(axis=0), np.float64))
    if not lows:
        return None, None
    return np.min(lows, axis=0), np.max(highs, axis=0)

# Serial numbers for display meshes; see DisplayMesh.uid. next() on a count
# is a single bytecode, so the tessellation workers can share one.
_uids = itertools.count(1)


@dataclass
class DisplayMesh:
    """GPU-ready geometry for one scene object.

    Coordinates are kept as float32 offsets from `origin`, the point this
    mesh sits at. Four bytes hold a offset of a few hundred units to a
    fraction of a micron, so a survey mesh is drawn as exactly as one at
    home and costs no more memory than it: a million vertices are 12MB
    either way, where keeping doubles for the far one made it 24.

    The arrays a caller sees, `vertices` and the rest, are the world's own
    coordinates, worked out on the way out. Anything asking for them by
    the frame or by the click asks `local` and `origin` instead and does
    its arithmetic there, where the numbers are small: the viewport
    uploads offsets and folds the origin into the matrix, and a pick
    moves the ray rather than the mesh.
    """
    origin: np.ndarray = field(
        default_factory=lambda: np.zeros(3), compare=False)
    local: np.ndarray = field(
        default_factory=lambda: np.zeros((0, 3), np.float32))
    normals: np.ndarray = field(
        default_factory=lambda: np.zeros((0, 3), np.float32))
    triangles: np.ndarray = field(
        default_factory=lambda: np.zeros((0, 3), np.uint32))
    # edge polylines flattened to GL_LINES segment pairs: (K, 2, 3)
    local_edges: np.ndarray = field(
        default_factory=lambda: np.zeros((0, 2, 3), np.float32))
    # isoparametric curves on curved faces (display only, not pickable)
    local_isos: np.ndarray = field(
        default_factory=lambda: np.zeros((0, 2, 3), np.float32))
    # from each isocurve point to the plane of the triangle drawn under it,
    # along that triangle's normal: a pane draws the point at whichever end
    # is nearer the eye, so the line never sinks behind its face (#168)
    iso_lift: np.ndarray = field(
        default_factory=lambda: np.zeros((0, 2, 3), np.float32))
    # signed mean curvature per vertex (for curvature analysis display)
    curvature: np.ndarray = field(
        default_factory=lambda: np.zeros(0, np.float32))
    # sub-object topology maps: segment -> edge index, triangle -> face index
    edge_of_segment: np.ndarray = field(
        default_factory=lambda: np.zeros(0, np.int32))
    face_of_triangle: np.ndarray = field(
        default_factory=lambda: np.zeros(0, np.int32))
    # isocurve segment -> face index, for redrawing one face's (core/refine)
    face_of_iso: np.ndarray = field(
        default_factory=lambda: np.zeros(0, np.int32))
    # free-standing point objects (vertex shapes): (N, 3)
    local_points: np.ndarray = field(
        default_factory=lambda: np.zeros((0, 3), np.float32))
    # A point cloud (core/pointcloud.py) shows as vertices with no faces:
    # the same bounds, culling and box-picking as everything else, and a
    # points draw of its own. cloud_colors is (N, 3) uint8 or None;
    # cloud_levels the cumulative point counts per LOD level, or None.
    is_cloud: bool = False
    cloud_colors: object = field(default=None, repr=False, compare=False)
    cloud_levels: tuple | None = field(default=None, repr=False,
                                       compare=False)

    has_curvature: bool = False
    # A serial number for this mesh, for caches that have to answer "is this
    # still the mesh I was given?" after the mesh in question may be gone.
    # id() cannot answer that: it is an address, and a freed one is handed
    # straight back out — a new mesh lands on a dead one's address 49 times
    # out of 50 — so a cache keyed on it goes on serving what it built from
    # geometry that no longer exists. Never reused, and out of the equality
    # comparison, since two meshes of the same geometry are still equal.
    uid: int = field(default_factory=lambda: next(_uids),
                     repr=False, compare=False)
    _far: bool = field(default=False, repr=False, compare=False)
    _bounds: tuple | None = field(default=None, repr=False, compare=False)
    # spatial indexes for picking, built on first click and kept: None means
    # "not looked at yet", _UNINDEXED means "looked at, not worth indexing"
    _tri_index: object = field(default=None, repr=False, compare=False)
    _seg_index: object = field(default=None, repr=False, compare=False)

    # -- the world's coordinates, and this mesh's own ---------------------

    def to_world(self, local) -> np.ndarray:
        """Offsets from this mesh's origin, as world coordinates."""
        if not self.far:
            return np.asarray(local)
        return np.asarray(local, np.float64) + self.origin

    def place(self, *, vertices=None, edge_segments=None, iso_segments=None,
              points=None) -> None:
        """Store world coordinates, deciding once where the mesh sits.

        The origin is chosen from everything the mesh holds, what it is
        given here and what it was given before, so faces at home and a
        stray point far out share one origin rather than the faces being
        measured from where the point is.
        """
        given = {name: np.asarray(pts) for name, pts in (
            ("local", vertices), ("local_edges", edge_segments),
            ("local_isos", iso_segments), ("local_points", points))
            if pts is not None}
        if not self.far:
            held = {name: getattr(self, name) for name in _LOCALS
                    if name not in given and len(getattr(self, name))}
            found = origin_between(*_extent(
                *given.values(), *held.values()))
            if found is not None:
                self.origin = found
                self._far = True
                given.update(held)
                self._bounds = self._tri_index = self._seg_index = None
        for name, pts in given.items():
            setattr(self, name, self._offsets(pts))

    def _offsets(self, pts) -> np.ndarray:
        if not len(pts) or not self.far:
            return np.ascontiguousarray(pts, np.float32)
        flat = offsets_from(pts.reshape(-1, 3), self.origin)
        return flat.reshape(pts.shape)

    @property
    def far(self) -> bool:
        """Whether this mesh keeps its coordinates relative to an origin."""
        return self._far

    @property
    def vertices(self) -> np.ndarray:
        return self.to_world(self.local)

    @vertices.setter
    def vertices(self, points):
        self.place(vertices=points)

    @property
    def edge_segments(self) -> np.ndarray:
        return self.to_world(self.local_edges)

    @edge_segments.setter
    def edge_segments(self, points):
        self.place(edge_segments=points)

    @property
    def iso_segments(self) -> np.ndarray:
        return self.to_world(self.local_isos)

    @iso_segments.setter
    def iso_segments(self, points):
        self.place(iso_segments=points)

    @property
    def points(self) -> np.ndarray:
        return self.to_world(self.local_points)

    @points.setter
    def points(self, points):
        self.place(points=points)

    @property
    def has_faces(self) -> bool:
        return len(self.triangles) > 0

    def triangle_index(self):
        """Spatial index over the triangles, or None to test them all.

        Built lazily: a mesh only pays for this if it is ever picked in,
        and most objects in a drawing never are. In the mesh's own
        coordinates, like everything else about picking: a ray is three
        numbers and a mesh is millions, so the ray is the one that moves.
        """
        if self._tri_index is None:
            self._tri_index = (build_index(self.local[self.triangles])
                               or _UNINDEXED)
        return None if self._tri_index is _UNINDEXED else self._tri_index

    def segment_index(self):
        """Spatial index over the edge segments, in the mesh's own
        coordinates; see triangle_index."""
        if self._seg_index is None:
            self._seg_index = build_index(self.local_edges) or _UNINDEXED
        return None if self._seg_index is _UNINDEXED else self._seg_index

    def bounds(self) -> tuple | None:
        """Cached (min_xyz, max_xyz) over vertices, edge and point data.

        Reduced source by source rather than over one concatenation of them
        all: concatenating copies every vertex in the mesh to read six
        numbers off it, and on a scanned survey the vertices are the file.
        Read off the offsets and moved out to the world at the end, so a
        far mesh is not built in doubles just to be measured.
        """
        if self._bounds is None:
            los, his = [], []
            for p in (self.local, self.local_edges.reshape(-1, 3),
                      self.local_points):
                if len(p):
                    los.append(p.min(axis=0))
                    his.append(p.max(axis=0))
            if not los:
                return None
            self._bounds = (np.min(los, axis=0) + self.origin,
                            np.max(his, axis=0) + self.origin)
        return self._bounds


# A shape is meshed to stray at most this fraction of its diagonal, and never
# less than MIN_DEFLECTION. core/refine.py works out the same for many boxes.
DEFLECTION_FRACTION = 0.002
MIN_DEFLECTION = 1e-4
# The most a face's mesh turns between one facet and the next, in radians.
FACE_ANGLE = 0.35


def _deflection_for(shape) -> float:
    (mn, mx) = geometry.bbox(shape)
    diag = float(np.linalg.norm(np.subtract(mx, mn)))
    return max(diag * DEFLECTION_FRACTION, MIN_DEFLECTION)


def default_deflection(shape) -> float:
    """The adaptive mesh deflection tessellate() uses when none is given —
    exposed so callers (e.g. STL export) can scale off it for quality presets."""
    return _deflection_for(shape)


def merged(meshes) -> DisplayMesh:
    """One mesh holding all of `meshes`, to be drawn in a single call.

    For meshes near home, whose offsets are already world coordinates: a
    far mesh's are measured from an origin of its own. Only what a draw
    reads comes across, so nothing is picked or measured on the result.
    """
    mesh = DisplayMesh()
    faced = [m for m in meshes if m.has_faces]
    if faced:
        starts = np.cumsum([0] + [len(m.local) for m in faced[:-1]],
                           dtype=np.uint32)
        mesh.local = np.concatenate([m.local for m in faced])
        mesh.normals = np.concatenate(
            [np.asarray(m.normals, np.float32) for m in faced])
        mesh.triangles = np.concatenate(
            [m.triangles.astype(np.uint32) + start
             for m, start in zip(faced, starts)])
        mesh.curvature = np.concatenate(
            [m.curvature if len(m.curvature) == len(m.local)
             else np.zeros(len(m.local), np.float32) for m in faced])
    for name in ("local_edges", "local_isos"):
        parts = [getattr(m, name) for m in meshes if len(getattr(m, name))]
        if parts:
            setattr(mesh, name, np.concatenate(parts))
    lifts = [m.iso_lift if len(m.iso_lift) == len(m.local_isos)
             else np.zeros(m.local_isos.shape, np.float32)
             for m in meshes if len(m.local_isos)]
    if lifts:
        mesh.iso_lift = np.concatenate(lifts)
    return mesh


GHOST_BUDGET = 500_000
"""The most triangles, lines and points the copies in a ghost carry.

Building a ghost and turning it into corners costs about 0.14 us a
triangle (qa/pr-triage-2026-11-14/155/probe_cap_cost.py), so this is
about 70 ms a move of the mouse and 18 MB a pane sends the card on each
paint. A 5 x 5 array of a filleted plate is under half of it; a scan
copied a few times is well past it."""


def _weight(dm) -> int:
    return len(dm.triangles) + len(dm.local_edges) + len(dm.local_points)


def box_segments(mn, mx) -> np.ndarray:
    """12 AABB edges as GL_LINES vertices (24, 3), in doubles so a box far
    from home lands where its object is."""
    xs = (mn[0], mx[0])
    ys = (mn[1], mx[1])
    zs = (mn[2], mx[2])
    c = [(x, y, z) for x in xs for y in ys for z in zs]
    pairs = [(0, 1), (2, 3), (4, 5), (6, 7),      # z edges
             (0, 2), (1, 3), (4, 6), (5, 7),      # y edges
             (0, 4), (1, 5), (2, 6), (3, 7)]      # x edges
    return np.asarray([c[i] for pair in pairs for i in pair], np.float64)


def copies_of(meshes, offsets, budget=None) -> DisplayMesh | None:
    """`meshes` repeated at every offset, as one mesh for a ghost to draw.

    A copy that has only moved is the same triangles somewhere else, and
    the original's are already here. Tessellating 24 copies to show them is
    seconds of work a frame, and a ghost is built again each time the mouse
    moves; adding an offset to arrays that exist takes about a millisecond.

    Only what a ghost draws comes across: positions, triangles, edges and
    free points. None if there are no offsets to put anything at.

    Copies past `budget` (GHOST_BUDGET unless given) are the box each one
    fills instead, the heaviest meshes first: a scan copied 24 times over
    is gigabytes, rebuilt with every move of the mouse.
    """
    shifts = np.asarray(offsets, np.float64).reshape(-1, 1, 3)
    if not len(shifts):
        return None
    return _shifted([(dm, shifts) for dm in meshes], budget)


def each_moved(meshes, offsets, budget=None) -> DisplayMesh:
    """`meshes`, each moved by its own one of `offsets`, as one mesh for a
    ghost to draw: objects going different distances, Distribute's, with
    the triangles they already have. Past `budget` as `copies_of`."""
    return _shifted([(dm, np.asarray(off, np.float64).reshape(1, 1, 3))
                     for dm, off in zip(meshes, offsets)], budget)


def _shifted(moves, budget) -> DisplayMesh:
    """One mesh of every (mesh, shifts) in `moves`, the mesh repeated at
    each of its shifts, the heaviest boxed once past `budget`."""
    budget = GHOST_BUDGET if budget is None else budget
    whole, boxed = [], []
    for dm, shifts in sorted(moves, key=lambda m: _weight(m[0])):
        budget -= _weight(dm) * len(shifts)
        (whole if budget >= 0 else boxed).append((dm, shifts))
    verts, tris, edges, points = [], [], [], []
    base = 0
    for dm, shifts in whole:
        if dm.has_faces:
            n = len(dm.local)
            verts.append((dm.vertices + shifts).reshape(-1, 3))
            starts = base + n * np.arange(len(shifts), dtype=np.uint32)
            tris.append((dm.triangles + starts[:, None, None]).reshape(-1, 3))
            base += n * len(shifts)
        if len(dm.local_edges):
            edges.append((dm.edge_segments.reshape(-1, 3) + shifts)
                         .reshape(-1, 2, 3))
        if len(dm.local_points):
            points.append((dm.points + shifts).reshape(-1, 3))
    for dm, shifts in boxed:
        if dm.bounds() is not None:
            edges.append((box_segments(*dm.bounds()) + shifts)
                         .reshape(-1, 2, 3))
    mesh = DisplayMesh()
    mesh.place(
        vertices=np.concatenate(verts) if verts else None,
        edge_segments=np.concatenate(edges) if edges else None,
        points=np.concatenate(points) if points else None)
    if tris:
        mesh.triangles = np.concatenate(tris)
    return mesh


def _face_mesh(face) -> tuple | None:
    loc = TopLoc_Location()
    tri = occ.triangulation(face, loc)
    if tri is None:
        return None
    trsf = loc.Transformation()
    n = tri.NbNodes()
    verts = np.empty((n, 3), np.float64)
    for i in range(1, n + 1):
        p = tri.Node(i).Transformed(trsf)
        verts[i - 1] = (p.X(), p.Y(), p.Z())
    m = tri.NbTriangles()
    idx = np.empty((m, 3), np.uint32)
    for i in range(1, m + 1):
        t = tri.Triangle(i)
        idx[i - 1] = (t.Value(1) - 1, t.Value(2) - 1, t.Value(3) - 1)
    reversed_face = (face.Orientation()
                     == TopAbs_Orientation.TopAbs_REVERSED)
    if reversed_face:
        idx = idx[:, ::-1].copy()
    normals = _smooth_normals(verts, idx)
    # the per-vertex curvature loop is pure Python (~17% of tessellation)
    # and only the curvature display mode reads it — skip unless latched
    if _CURVATURE:
        curv = _vertex_curvature(face, tri, n, reversed_face)
    else:
        curv = np.zeros(n, np.float32)
    return verts, normals, idx, curv


_CURVATURE = False      # latched on by the first curvature-mode viewport


def set_curvature_enabled(on: bool):
    global _CURVATURE
    _CURVATURE = bool(on)


def curvature_enabled() -> bool:
    return _CURVATURE


def _vertex_curvature(face, tri, n: int, reversed_face: bool) -> np.ndarray:
    """Signed mean curvature at each triangulation vertex (0 on failure)."""
    curv = np.zeros(n, np.float32)
    if not tri.HasUVNodes():
        return curv
    try:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepLProp import BRepLProp_SLProps
        surf = BRepAdaptor_Surface(face)
        props = BRepLProp_SLProps(surf, 2, 1e-6)
        sign = -1.0 if reversed_face else 1.0
        for i in range(1, n + 1):
            uv = tri.UVNode(i)
            props.SetParameters(uv.X(), uv.Y())
            if props.IsCurvatureDefined():
                curv[i - 1] = sign * props.MeanCurvature()
    except Exception:
        pass
    return curv


def _smooth_normals(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Area-weighted per-vertex normals."""
    normals = np.zeros_like(verts)
    if len(tris):
        v0, v1, v2 = (verts[tris[:, k]] for k in range(3))
        face_n = np.cross(v1 - v0, v2 - v0)
        for k in range(3):
            np.add.at(normals, tris[:, k], face_n)
    lens = np.linalg.norm(normals, axis=1, keepdims=True)
    lens[lens < 1e-12] = 1.0
    return (normals / lens).astype(np.float32)


# The most one drawn piece of a curve or edge turns from the next. At 14
# degrees (0.25 rad) a gentle curve showed its kinks (#168), and 4 or 2
# degrees still did when zoomed in. A curve is cheap to draw finely: a
# 48,000-edge polysurface goes from 67k to 173k segments with no change in
# the time to mesh it.
CURVE_ANGLE = math.radians(1.0)


def _edge_polyline(edge, deflection: float) -> np.ndarray | None:
    try:
        adaptor = occ.edge_adaptor(edge)
        disc = GCPnts_TangentialDeflection(adaptor, CURVE_ANGLE, deflection,
                                           2)
        n = disc.NbPoints()
        if n < 2:
            return None
        pts = np.empty((n, 3), np.float64)
        for i in range(1, n + 1):
            p = disc.Value(i)
            pts[i - 1] = (p.X(), p.Y(), p.Z())
        return pts
    except Exception:
        return None


_ISO_FRACTIONS = (0.25, 0.5, 0.75)
_ISO_SAMPLES = 48


def _is_flat(face, surf) -> bool:
    """Is this face flat, whatever OCCT files its surface under?

    Cheap answer first: a surface built as a plane is one, and a
    cylinder, cone, sphere or torus never is. Only the free-form
    spellings are worth fitting a plane to, and those are exactly the
    ones that arrive flat in practice: a wall swept from a NURBS
    profile, or any extrusion read out of a .3dm, where every face
    comes in as a BSpline no matter how straight it is.
    """
    from OCP.BRepLib import BRepLib_FindSurface
    from OCP.GeomAbs import GeomAbs_SurfaceType as T

    kind = surf.GetType()
    if kind == T.GeomAbs_Plane:
        return True
    if kind not in (T.GeomAbs_BSplineSurface, T.GeomAbs_BezierSurface,
                    T.GeomAbs_SurfaceOfExtrusion,
                    T.GeomAbs_SurfaceOfRevolution,
                    T.GeomAbs_OffsetSurface, T.GeomAbs_OtherSurface):
        return False
    if not _normals_agree(surf):
        return False        # provably bent, and far cheaper to prove
    try:
        return bool(BRepLib_FindSurface(face, 1e-7, True).Found())
    except Exception:                                      # noqa: BLE001
        return False


#: Where the flatness sampler looks, in parametric fractions.
_FLAT_SAMPLES = ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0), (0.5, 0.5))


def _normals_agree(surf, tol: float = 1e-6) -> bool:
    """Do a handful of sampled normals all point the same way?

    A fast reject, not a proof: normals that disagree mean the surface
    bends somewhere, which is enough to keep its isocurves without
    paying for a least-squares plane fit that was always going to
    fail. Normals that agree only earn the face the real test.

    Deliberately plain arithmetic. numpy on five three-vectors costs
    more than the plane fit this exists to avoid.
    """
    from ..core.occ import gp_Pnt, gp_Vec

    u0, u1 = surf.FirstUParameter(), surf.LastUParameter()
    v0, v1 = surf.FirstVParameter(), surf.LastVParameter()
    for t in (u0, u1, v0, v1):
        if t != t or t in (float("inf"), float("-inf")):
            return False
    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()      # filled in place
    first = None
    for fu, fv in _FLAT_SAMPLES:
        try:
            surf.D1(u0 + (u1 - u0) * fu, v0 + (v1 - v0) * fv, p, du, dv)
        except Exception:                                  # noqa: BLE001
            return False
        ax, ay, az = du.X(), du.Y(), du.Z()
        bx, by, bz = dv.X(), dv.Y(), dv.Z()
        nx = ay * bz - az * by
        ny = az * bx - ax * bz
        nz = ax * by - ay * bx
        reach = (nx * nx + ny * ny + nz * nz) ** 0.5
        if reach < 1e-12:
            continue                      # degenerate corner, no opinion
        nx, ny, nz = nx / reach, ny / reach, nz / reach
        if first is None:
            first = (nx, ny, nz)
        else:
            fx, fy, fz = first
            if abs(abs(fx * nx + fy * ny + fz * nz) - 1.0) > tol:
                return False
    return first is not None


def _face_isocurves(face, samples: int = _ISO_SAMPLES) -> list[np.ndarray]:
    """Isoparametric polylines on a curved face, clipped to its trims,
    `samples` pieces from one side of the face to the other.

    A flat face gets none. Its isocurves would be straight lines lying
    in the plane of the edges already drawn around them, so they add
    nothing to read and plenty to look at.
    """
    return [run[0] for run in _iso_runs(face, samples)]


def _iso_runs(face, samples: int = _ISO_SAMPLES) -> list[tuple]:
    """`_face_isocurves`, each polyline with the parameter along it at
    each point, which parameter is held (0 for u, 1 for v), and at what."""
    from ..core.occ import (
        BRepAdaptor_Surface, BRepTopAdaptor_FClass2d, TopAbs_State, gp_Pnt2d,
    )

    surf = BRepAdaptor_Surface(face)
    if _is_flat(face, surf):
        return []
    u0, u1 = surf.FirstUParameter(), surf.LastUParameter()
    v0, v1 = surf.FirstVParameter(), surf.LastVParameter()
    if not all(np.isfinite([u0, u1, v0, v1])):
        return []
    classifier = BRepTopAdaptor_FClass2d(face, 1e-9)
    inside = (TopAbs_State.TopAbs_IN, TopAbs_State.TopAbs_ON)

    runs = []
    for held, direction in enumerate(("u", "v")):
        for frac in _ISO_FRACTIONS:
            at = (u0 + (u1 - u0) * frac if direction == "u"
                  else v0 + (v1 - v0) * frac)
            run, along = [], []
            for i in range(samples + 1):
                t = i / samples
                if direction == "u":
                    u = at
                    v = v0 + (v1 - v0) * t
                else:
                    u = u0 + (u1 - u0) * t
                    v = at
                if classifier.Perform(gp_Pnt2d(u, v)) in inside:
                    p = surf.Value(u, v)
                    run.append((p.X(), p.Y(), p.Z()))
                    along.append(v if direction == "u" else u)
                else:
                    if len(run) >= 2:
                        runs.append((np.asarray(run, float),
                                     np.asarray(along), held, at))
                    run, along = [], []
            if len(run) >= 2:
                runs.append((np.asarray(run, float), np.asarray(along),
                             held, at))
    return runs


def _iso_lifts(face, mesh: tuple, runs: list) -> list[np.ndarray]:
    """For each of `runs` (see `_iso_runs`), the vector from each point to
    the plane of the triangle of `mesh`, what `_face_mesh` gave for
    `face`, that the point falls in: along that triangle's normal, so seen
    face-on it moves the point only nearer or further. Zero where a point
    falls in none, or `face` has no triangles to say."""
    zero = [np.zeros_like(run[0]) for run in runs]
    tri = occ.triangulation(face, TopLoc_Location())
    if not runs or tri is None or not tri.HasUVNodes():
        return zero
    verts, tris = mesh[0], mesh[2]
    n = tri.NbNodes()
    if len(verts) != n:
        return zero
    uv = np.empty((n, 2), np.float64)
    for i in range(1, n + 1):
        q = tri.UVNode(i)
        uv[i - 1] = (q.X(), q.Y())
    a = verts[tris[:, 0]]
    normals = np.cross(verts[tris[:, 1]] - a, verts[tris[:, 2]] - a)
    size = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.divide(normals, size, out=np.zeros_like(normals),
                        where=size > 0)
    span = np.ptp(uv, axis=0)

    out = []
    for (pts, along, held, at), lift in zip(runs, zero):
        rows, lo, hi = _crossed(uv[:, held], uv[:, 1 - held], tris, at,
                                span[held] * 1e-9)
        if len(rows):
            # the triangle each point falls in: of those the line is inside
            # at that point, the last it entered. Not simply the last it
            # entered before the point: that one may already be behind it
            # while an earlier one still holds it, as OCCT 8 meshes some
            # surfaces, and the point would be left with no lift.
            slack = span[1 - held] * 1e-9
            inside = ((along[:, None] >= lo[None, :] - slack)
                      & (along[:, None] <= hi[None, :] + slack))
            got = inside.any(axis=1)
            k = np.where(inside, lo[None, :], -np.inf).argmax(axis=1)
            t = rows[k[got]]
            nk = normals[t]
            lift[got] = -np.einsum("ij,ij->i", pts[got] - a[t], nk)[:, None] * nk
        out.append(lift)
    return out


def _crossed(level: np.ndarray, along: np.ndarray, tris: np.ndarray,
             at: float, within: float = 0.0):
    """The triangles of `tris` that the line on which `level`, a value at
    each vertex, equals `at` passes through, and from where to where
    along it, in `along`, another value at each vertex: (rows, lo, hi).

    A corner `within` of the line is on it, and counts as above it, so a
    line along an edge is taken by the triangle below it only, and one
    that only touches a corner by none."""
    d = level[tris] - at
    d[np.abs(d) <= within] = 0.0
    above = d >= 0
    count = above.sum(axis=1)
    rows = np.flatnonzero((count == 1) | (count == 2))
    d, above, corners, count = d[rows], above[rows], tris[rows], count[rows]
    # the corner alone on its side, and where the line crosses the two
    # edges running from it
    lone = np.where(count == 1, above.argmax(axis=1), above.argmin(axis=1))
    each = np.arange(len(lone))
    ends = []
    for step in (1, 2):
        other = (lone + step) % 3
        t = d[each, lone] / (d[each, lone] - d[each, other])
        p, q = corners[each, lone], corners[each, other]
        ends.append(along[p] + (along[q] - along[p]) * t)
    lo, hi = np.minimum(*ends), np.maximum(*ends)
    passes = hi > lo                 # not only touching it at a corner
    return rows[passes], lo[passes], hi[passes]


def _hatch_outline(shape):
    """The edges round a hatch's region, which are not drawn: a hatch is
    its fill, as in Rhino and AutoCAD, and its boundary is whatever curves
    were drawn round it (#92). Editable text is drawn the same way, as its
    filled glyphs. None for anything else."""
    from .hatch import HatchShape
    from .text_object import TextShape
    if isinstance(shape, HatchShape):
        region = shape.region
    elif isinstance(shape, TextShape) and shape.fill() is not None:
        region = shape.fill()
    else:
        return None
    from OCP.TopExp import TopExp
    from .occ import TopTools_IndexedMapOfShape
    edges = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(region, occ.EDGE, edges)
    return edges


def tessellate(shape, deflection: float | None = None,
               angular: float = FACE_ANGLE) -> DisplayMesh:
    """``shape`` as a mesh to draw: faces straying at most ``deflection``
    from the surface (by default a fraction of its size) and turning at most
    ``angular`` radians from one facet to the next, with its edges and
    isocurves. BRepMesh keeps what it makes on ``shape``, so a mesh finer
    than the drawing's own is made on a copy."""
    from .mesh import MeshShape, mesh_to_display
    from .pointcloud import PointCloudShape, cloud_to_display
    from .subd import SubDShape, subd_to_display
    if isinstance(shape, SubDShape):
        return subd_to_display(shape)
    if isinstance(shape, MeshShape):
        return mesh_to_display(shape)
    if isinstance(shape, PointCloudShape):
        return cloud_to_display(shape)
    if deflection is None:
        deflection = _deflection_for(shape)
    outline = _hatch_outline(shape)
    from .text_object import TextShape
    if isinstance(shape, TextShape) and outline is not None:
        shape = shape.fill()
    if geometry.shape_kind(shape) != "curve":
        BRepMesh_IncrementalMesh(shape, deflection, False, angular, True)

    all_verts, all_norms, all_tris, all_curv, isos = [], [], [], [], []
    iso_face_ids = []
    lifts = []
    tri_face_ids = []
    offset = 0
    face_index = -1
    exp = TopExp_Explorer(shape, occ.FACE)
    while exp.More():
        face = occ.to_face(exp.Current())
        face_index += 1
        fm = _face_mesh(face)
        exp.Next()
        if fm is None:
            continue
        verts, norms, tris, curv = fm
        all_verts.append(verts)
        all_norms.append(norms)
        all_tris.append(tris + offset)
        all_curv.append(curv)
        tri_face_ids.append(np.full(len(tris), face_index, np.int32))
        offset += len(verts)
        try:
            runs = _iso_runs(face)
            for run, lift in zip(runs, _iso_lifts(face, fm, runs)):
                pts = run[0]
                isos.append(np.stack([pts[:-1], pts[1:]], axis=1))
                iso_face_ids.append(np.full(len(pts) - 1, face_index,
                                            np.int32))
                lifts.append(np.stack([lift[:-1], lift[1:]], axis=1))
        except Exception:
            pass

    segments = []
    seg_edge_ids = []
    for edge_index, edge in enumerate(geometry.edges_of(shape)):
        if outline is not None and outline.Contains(edge):
            continue
        pts = _edge_polyline(edge, deflection)
        if pts is not None and len(pts) >= 2:
            seg = np.stack([pts[:-1], pts[1:]], axis=1)
            segments.append(seg)
            seg_edge_ids.append(np.full(len(seg), edge_index, np.int32))

    free_pts = geometry.free_points(shape)
    mesh = DisplayMesh()
    mesh.place(
        vertices=np.concatenate(all_verts) if all_verts else None,
        edge_segments=np.concatenate(segments) if segments else None,
        iso_segments=np.concatenate(isos) if isos else None,
        points=np.asarray(free_pts, float) if free_pts else None)
    if all_verts:
        mesh.normals = np.concatenate(all_norms)
        mesh.triangles = np.concatenate(all_tris)
        mesh.curvature = np.concatenate(all_curv).astype(np.float32)
        mesh.has_curvature = _CURVATURE
        mesh.face_of_triangle = np.concatenate(tri_face_ids)
    if segments:
        mesh.edge_of_segment = np.concatenate(seg_edge_ids)
    if isos:
        mesh.face_of_iso = np.concatenate(iso_face_ids)
    if lifts:
        mesh.iso_lift = np.concatenate(lifts).astype(np.float32)
    return mesh
