"""A Sub-D out to Rhino as a Sub-D: a SubDShape as a real rhino3dm.SubD.

rhino3dm reads a Sub-D (rhino.r3_subd_to_shape) but has no way to build
one: SubD() is empty and every part of it is read-only. What it can do
is decode an object from the bytes its own Encode() makes, which are an
openNURBS binary archive holding that one object. So this module writes
those bytes itself, in the layout opennurbs_subd_archive.cpp reads, and
hands them to CommonObject.Decode. What comes back is an ON_SubD like
any other, so it goes into a File3dm and out to a .3dm with nothing
more said.

The archive, as ON_BinaryArchive::WriteObject frames it: a class chunk
holding the ON_SubD class id and a data chunk, and in the data chunk
ON_SubD::Write's one byte, ON_SubDimple's chunk (level count, largest
ids) and one level's chunk: its vertices, then edges, then faces, each
naming the others by an archive id (vertices from 1, the edges after
them, then the faces). A vertex lists its edges and faces, an edge its
two vertices and its faces, a face its edges in order round it, and
each edge reference says which way round it is taken. The version 8
layout (archive 80) is the one written, as it is the first to carry a
semi-sharp edge's sharpness; version 6 (archive 60, what rhino3dm's
Encode writes) is kept as well, as the test that this framing is exact
is a byte-for-byte match with a real Encode.

Rhino needs more than the cage and its creases: a tag on every vertex
and edge, and on each smooth edge that ends at a creased vertex the
"sector coefficient" its subdivision rule weights that end by. Those
are worked out here the way openNURBS works them out
(ON_SubDVertex::SuggestedVertexTag, ON_SubDSectorType), so a decoded
Sub-D needs nothing fixed; UpdateAllTagsAndSectorCoefficients is still
asked afterwards, and the tests hold it to changing nothing.

Those weights are where Rhino's surface and ours part. Ours is plain
Catmull-Clark at every creased vertex; Rhino weights a smooth edge's
tagged end by the angle of its sector, which comes to plain
Catmull-Clark only at a crease vertex with two faces either side, a
dart with four faces round it, or a corner the crease runs straight
through. Elsewhere (a dart on a cube, a crease ending in three faces, a
corner on a bend) the cage, creases and corners still go across exactly,
and Rhino draws its own surface from them: a little different from ours
near that vertex.

What a Rhino Sub-D cannot hold is refused with a ValueError rather than
written as something else: an edge with three or more faces on it, and
a corner Rhino has no word for (one on a vertex with fewer than two
hard creases through it, or a corner of finite sharpness), since Rhino
tags corners only where creases already meet and has no per-vertex
sharpness at all.
"""

from __future__ import annotations

import base64
import functools
import math
import struct
import uuid
import zlib

import rhino3dm as r3

# opennurbs_3dm.h
TCODE_SHORT = 0x80000000
TCODE_CRC = 0x8000
TCODE_ANONYMOUS_CHUNK = 0x40000000 | TCODE_CRC
TCODE_OPENNURBS_CLASS = 0x00020000 | 0x7FFA
TCODE_OPENNURBS_CLASS_UUID = 0x00020000 | TCODE_CRC | 0x7FFB
TCODE_OPENNURBS_CLASS_DATA = 0x00020000 | TCODE_CRC | 0x7FFC
TCODE_OPENNURBS_CLASS_END = 0x00020000 | TCODE_SHORT | 0x7FFF

# ON_OBJECT_IMPLEMENT(ON_SubD, ...) in opennurbs_subd.cpp
SUBD_CLASS_ID = uuid.UUID("F09BA4D9-455B-42C3-BA3B-E6CCACEF853B")

# the archive version written; see the module docstring
ARCHIVE_VERSION = 80

# ON_SubDVertexTag and ON_SubDEdgeTag
V_SMOOTH, V_CREASE, V_CORNER, V_DART = 1, 2, 3, 4
E_SMOOTH, E_CREASE, E_SMOOTHX = 1, 2, 4

# a vertex or face holds at most this many edges (ON_SubDVertex,
# ON_SubDFace MaximumEdgeCount)
_MAX_EDGES = 0xFFF0

# ON_SubDEdgeSharpness::MaximumValue: Rhino's sharpest semi-sharp edge
_MAX_SHARPNESS = 4.0

_ADDITIONS_END = 255     # ON_SubDComponentArchiveAdditionEndMark

# ON_SubDSectorType
_IGNORED = 0.0
_UNSET = -8883.0
_CORNER_STEPS = 72                                   # MaximumCornerAngleIndex
_MIN_CORNER = (2.0 * math.pi) / float(_CORNER_STEPS)
_MAX_CORNER = 2.0 * math.pi - _MIN_CORNER
_DBL_MIN = 2.22507385850720200e-308
_EPSILON = 2.2204460492503131e-16


class _Writer:
    """An ON_BinaryArchive being written, as much of one as an ON_SubD
    needs: little-endian values in nested chunks. A long chunk is its
    type code, its length (eight bytes from archive version 5 on) and its
    body, then a CRC-32 when the type code asks for one. The CRC covers
    only the bytes written straight into that chunk, not the chunks
    inside it: ON_BinaryArchive keeps one running CRC, the innermost
    chunk's, and does not feed a chunk's header or tail to its parent."""

    def __init__(self):
        self.buf = bytearray()
        # per open chunk: [type code, body start, CRC so far, start of
        # the bytes written into it since its last child closed]
        self._open = []

    def put(self, fmt: str, *values):
        self.buf += struct.pack("<" + fmt, *values)

    def put_bytes(self, data: bytes):
        self.buf += data

    def _pause(self):
        if self._open:
            top = self._open[-1]
            top[2] = zlib.crc32(self.buf[top[3]:], top[2])

    def _resume(self):
        if self._open:
            self._open[-1][3] = len(self.buf)

    def begin(self, typecode: int, major: int | None = None,
              minor: int = 0):
        self._pause()
        self.buf += struct.pack("<Iq", typecode, 0)
        start = len(self.buf)
        self._open.append([typecode, start, 0, start])
        if major is not None:
            # BeginWrite3dmChunk(tcode, major, minor) opens its body so
            self.put("ii", major, minor)

    def end(self):
        typecode, start, crc, since = self._open.pop()
        if typecode & TCODE_CRC:
            crc = zlib.crc32(self.buf[since:], crc)
            self.buf += struct.pack("<I", crc)
        struct.pack_into("<q", self.buf, start - 8, len(self.buf) - start)
        self._resume()

    def short_chunk(self, typecode: int, value: int = 0):
        self._pause()
        self.buf += struct.pack("<Iq", typecode, value)
        self._resume()


# -- what openNURBS works out for itself -------------------------------------

def _coefficient_from_theta(theta: float) -> float:
    """ON_SubDSectorType::SectorCoefficientFromTheta: the weight a
    smooth edge's subdivision point gives its tagged end, from the
    sector's angle. A crease vertex with two faces either side gives
    one half, which is plain Catmull-Clark."""
    if not (0.0 < theta <= math.pi):
        return _UNSET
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


def _corner_angle(corner, p, q) -> float | None:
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


def _corner_coefficient(n_faces: int, angle: float | None) -> float:
    if angle is None:
        return _UNSET
    a = _clamp_corner(angle)
    if not (0.0 < a <= math.pi):
        return _UNSET
    return _coefficient_from_theta(_step_angle(_corner_step(a)) / n_faces)


# -- the cage as Rhino sees it -----------------------------------------------

class _Cage:
    """A SubDShape's cage as the lists ON_SubD keeps: vertices, edges and
    faces each numbered from 0 here (ids and archive ids add one), and
    every reference between them with its direction."""

    def __init__(self, shape, edges=None):
        faces = [tuple(int(v) for v in f) for f in shape.faces()]
        if not faces:
            raise ValueError("a Sub-D with no faces cannot go to Rhino")
        # a vertex on no face shapes nothing, and Rhino has nowhere to
        # hang it: it is left out, and the rest keep their order
        used = sorted({v for f in faces for v in f})
        renum = {v: i for i, v in enumerate(used)}
        self.points = [tuple(float(c) for c in shape.vertices[v])
                       for v in used]
        self.faces = [tuple(renum[v] for v in f) for f in faces]
        nv = len(used)

        if edges is None:
            # each edge runs from its lower vertex to its higher one
            edges = sorted({(min(a, b), max(a, b))
                            for f in self.faces
                            for a, b in zip(f, f[1:] + f[:1])})
        else:
            edges = [(renum[int(a)], renum[int(b)]) for a, b in edges]
        self.edges = edges
        index = {}
        for i, (a, b) in enumerate(edges):
            index[(a, b)] = index[(b, a)] = i

        # each side of each face, as (edge, 0 if the face runs along
        # the edge's own direction, else 1)
        self.face_edges = []
        self.edge_faces = [[] for _ in edges]
        for fi, f in enumerate(self.faces):
            if len(f) > _MAX_EDGES:
                raise ValueError(f"face {fi} has {len(f)} sides; a Rhino "
                                 f"Sub-D face has at most {_MAX_EDGES}")
            sides = []
            for a, b in zip(f, f[1:] + f[:1]):
                try:
                    e = index[(a, b)]
                except KeyError:
                    raise ValueError("the edge list given does not match "
                                     "the faces") from None
                d = 0 if edges[e][0] == a else 1
                sides.append((e, d))
                self.edge_faces[e].append((fi, d))
            self.face_edges.append(sides)
        if len(index) != 2 * len(edges):
            raise ValueError("an edge is listed twice")
        for e, on in enumerate(self.edge_faces):
            if not on:
                raise ValueError("the edge list given has an edge on no "
                                 "face")
            if len(on) > 2:
                a, b = (used[v] for v in edges[e])
                raise ValueError(
                    f"edge ({min(a, b)}, {max(a, b)}) has {len(on)} faces "
                    f"on it; a Rhino Sub-D edge has one or two")

        self.vertex_edges = [[] for _ in range(nv)]
        for e, (a, b) in enumerate(edges):
            self.vertex_edges[a].append((e, 0))
            self.vertex_edges[b].append((e, 1))
        self.vertex_faces = [[] for _ in range(nv)]
        # where in each face its vertices are, for walking round them
        self.at = {}
        for fi, f in enumerate(self.faces):
            for k, v in enumerate(f):
                self.vertex_faces[v].append(fi)
                self.at[(fi, v)] = k
        for v in range(nv):
            if len(self.vertex_edges[v]) > _MAX_EDGES:
                raise ValueError(f"vertex {used[v]} has more than "
                                 f"{_MAX_EDGES} edges; Rhino holds fewer")

        self._sharpness(shape, used, renum)
        self._tags(shape, used, renum)
        self._coefficients()

    def _sharpness(self, shape, used, renum):
        """Which edges are hard creases, and the semi-sharp ones' sharpness.
        An open edge is a crease by nature, listed or not."""
        given = {}
        for (a, b), s in shape.creases.items():
            if a in renum and b in renum:
                given[frozenset((renum[a], renum[b]))] = float(s)
        self.hard, self.sharp = [], []
        for e, (a, b) in enumerate(self.edges):
            s = given.get(frozenset((a, b)), 0.0)
            open_ = len(self.edge_faces[e]) != 2
            self.hard.append(open_ or math.isinf(s))
            self.sharp.append(0.0 if open_ or math.isinf(s) or s <= 0
                              else min(s, _MAX_SHARPNESS))

    def _tags(self, shape, used, renum):
        """Vertex tags as ON_SubDVertex::SuggestedVertexTag gives them,
        with this shape's corners where Rhino keeps a corner tag."""
        corners = {renum[v]: s for v, s in shape.corners.items()
                   if v in renum}
        self.vertex_tag = []
        for v in range(len(self.points)):
            ve = self.vertex_edges[v]
            n_hard = sum(1 for e, _ in ve if self.hard[e])
            # the corner of an open cage, two edges and one face, is
            # pinned in our subdivision and Rhino calls it a corner
            pinned = len(ve) == 2 and len(self.vertex_faces[v]) == 1
            asked = corners.get(v, 0.0)
            if n_hard >= 3:
                tag = V_CORNER
            elif n_hard == 2:
                tag = V_CORNER if pinned or math.isinf(asked) else V_CREASE
            elif n_hard == 1:
                tag = V_DART
            else:
                tag = V_SMOOTH
            if asked > 0 and not (n_hard >= 3 or pinned):
                where = used[v]
                if n_hard < 2:
                    raise ValueError(
                        f"vertex {where} is a corner with fewer than two "
                        f"hard creases through it; a Rhino Sub-D corner "
                        f"is where creases meet")
                if not math.isinf(asked):
                    raise ValueError(
                        f"vertex {where} is a corner of sharpness "
                        f"{asked:g}; a Rhino Sub-D corner is hard, it has "
                        f"no sharpness")
            self.vertex_tag.append(tag)
        self.edge_tag = []
        for e, (a, b) in enumerate(self.edges):
            if self.hard[e]:
                self.edge_tag.append(E_CREASE)
            elif (self.vertex_tag[a] != V_SMOOTH
                  and self.vertex_tag[b] != V_SMOOTH):
                # both ends tagged: subdivided as plain smooth, the
                # coefficients kept but not used (ON_SubDEdgeTag::SmoothX)
                self.edge_tag.append(E_SMOOTHX)
            else:
                self.edge_tag.append(E_SMOOTH)

    def _sector(self, v: int, e: int):
        """The faces round vertex `v` on smooth edge `e`'s side of the
        hard creases there, and the creases that bound them: the
        ON_SubDSectorIterator walk, face to face across smooth edges."""
        start = self.edge_faces[e][0][0]
        faces, bounds = {start}, []
        for first in self._edges_at(start, v):
            f, x = start, first
            while True:
                if self.hard[x]:
                    bounds.append(x)
                    break
                g = next(h for h, _ in self.edge_faces[x] if h != f)
                if g == start:
                    break
                faces.add(g)
                a, b = self._edges_at(g, v)
                f, x = g, (b if a == x else a)
        return len(faces), bounds

    def _edges_at(self, f: int, v: int):
        """Face `f`'s two edges at its vertex `v`: in, then out."""
        k = self.at[(f, v)]
        sides = self.face_edges[f]
        return sides[k - 1][0], sides[k][0]

    def _coefficient(self, e: int, end: int) -> float:
        v = self.edges[e][end]
        tag = self.vertex_tag[v]
        n, bounds = self._sector(v, e)
        if tag == V_CREASE:
            return _coefficient_from_theta(math.pi / n)
        if tag == V_DART:
            return (_coefficient_from_theta(2.0 * math.pi / n)
                    if n >= 2 else _UNSET)
        # a corner: the angle between the creases either side
        if len(bounds) < 2 or bounds[0] == bounds[1]:
            angle = _MAX_CORNER
        else:
            ends = [self.points[next(w for w in self.edges[x] if w != v)]
                    for x in bounds[:2]]
            angle = _corner_angle(self.points[v], ends[0], ends[1])
        return _corner_coefficient(n, angle)

    def _coefficients(self):
        """ON_SubDEdge::UpdateEdgeSectorCoefficientsForExperts: a smooth
        edge weights each tagged end by its sector; everything else is
        "ignored", zero."""
        self.coefficients = []
        for e, (a, b) in enumerate(self.edges):
            c = [_IGNORED, _IGNORED]
            if self.edge_tag[e] != E_CREASE:
                for end, v in enumerate((a, b)):
                    if self.vertex_tag[v] != V_SMOOTH:
                        c[end] = self._coefficient(e, end)
            self.coefficients.append(tuple(c))


# -- writing it ---------------------------------------------------------------

def _base(w: _Writer, archive_id: int, cid: int, version: int):
    """WriteBase: what every vertex, edge and face starts with."""
    w.put("IIH", archive_id, cid, 0)          # level 0, the cage
    if version < 70:
        # no saved subdivision point, and a byte never used
        w.put("BB", 0, 0)
    else:
        # additions, each a size byte: none for the displacement, group
        # id and symmetry set, then the end mark
        w.put("BBBB", 0, 0, 0, _ADDITIONS_END)


def _refs(w: _Writer, refs, offset: int):
    w.put("H", len(refs))
    for i, flag in refs:
        w.put("IB", offset + i, flag)


def _write_level(w: _Writer, cage: _Cage, version: int):
    nv, ne, nf = len(cage.points), len(cage.edges), len(cage.faces)
    ev, fv = 1 + nv, 1 + nv + ne              # first edge, face archive id
    w.begin(TCODE_ANONYMOUS_CHUNK, 1, 1)
    w.put("H", 0)                              # level index
    w.put("BBB", 4, 4, 4)                      # Catmull-Clark quads
    # the control net's box, left empty for Rhino to work out
    w.put("6d", 1.0, 0.0, 0.0, -1.0, 0.0, 0.0)
    w.put("4I", 1, ev, fv, fv + nf)

    for v, p in enumerate(cage.points):
        _base(w, 1 + v, 1 + v, version)
        w.put("B", cage.vertex_tag[v])
        w.put("3d", *p)
        w.put("HH", len(cage.vertex_edges[v]), len(cage.vertex_faces[v]))
        w.put("B", 0)                          # no saved limit points
        _refs(w, cage.vertex_edges[v], ev)
        _refs(w, [(f, 0) for f in cage.vertex_faces[v]], fv)
        w.put("B", 0 if version < 70 else _ADDITIONS_END)

    for e, (a, b) in enumerate(cage.edges):
        _base(w, ev + e, 1 + e, version)
        w.put("B", cage.edge_tag[e])
        w.put("H", len(cage.edge_faces[e]))
        w.put("2d", *cage.coefficients[e])
        s = cage.sharp[e]
        w.put("d", s)
        _refs(w, [(a, 0), (b, 0)], 1)
        _refs(w, cage.edge_faces[e], fv)
        if version < 70:
            w.put("B", 0)
        else:
            if version >= 80:
                # the sharpness at the edge's other end, an addition of
                # eight bytes; ours is the same at both
                w.put("Bd", 8, s)
            w.put("B", _ADDITIONS_END)

    for f, sides in enumerate(cage.face_edges):
        _base(w, fv + f, 1 + f, version)
        # level zero face id (none on level zero) and an obsolete parent
        w.put("II", 0, 0)
        w.put("H", len(sides))
        _refs(w, sides, ev)
        if version < 70:
            w.put("B", 0)
        else:
            # no packing rectangle, material channel, colour, pack id or
            # texture points
            w.put("6B", 0, 0, 0, 0, 0, _ADDITIONS_END)

    w.put("B", 0)                              # no meshes saved
    w.end()


def _write_subdimple(w: _Writer, cage: _Cage, version: int,
                     content_serial: int):
    w.begin(TCODE_ANONYMOUS_CHUNK, 1, 0 if version < 70 else 4)
    w.put("I", 1)                              # one level
    w.put("3I", len(cage.points), len(cage.edges), len(cage.faces))
    # a bounding box no longer read, but still in the layout
    w.put("6d", 1.0, 0.0, 0.0, -1.0, 0.0, 0.0)
    _write_level(w, cage, version)
    if version >= 70:
        w.put("B", 0)                          # texture coordinates unset
        # ON_MappingTag::Unset: no mapping, the identity transform
        w.begin(TCODE_ANONYMOUS_CHUNK, 1, 1)
        w.put_bytes(bytes(16))
        w.put("I", 0)
        w.put("16d", *(1.0 if i % 5 == 0 else 0.0 for i in range(16)))
        w.put("I", 0)
        w.end()
        # ON_Symmetry::Unset
        w.begin(TCODE_ANONYMOUS_CHUNK, 1, 4)
        w.put("B", 0)
        w.end()
        # a content serial number from the writer's session, read and
        # dropped; then not symmetric, no face packing
        w.put("Q", content_serial)
        w.put("B", 0)
        w.put_bytes(bytes(16))
        w.put("B", 0)
        # an empty ON_SubDHash
        w.begin(TCODE_ANONYMOUS_CHUNK, 1, 1)
        w.put("B", 1)
        w.end()
    w.end()


def _archive(shape, *, version: int = ARCHIVE_VERSION, edges=None,
             content_serial: int = 0) -> bytes:
    """The bytes CommonObject.Decode reads `shape` from. `edges`, an
    ordered list of (from, to) vertex pairs, fixes the edges' numbering
    and direction, which are otherwise lowest vertex first; it is there
    to rebuild an existing Rhino Sub-D's bytes exactly."""
    if version not in (60, 70, 80):
        raise ValueError(f"cannot write archive version {version}")
    cage = _Cage(shape, edges)
    w = _Writer()
    w.begin(TCODE_OPENNURBS_CLASS)
    w.begin(TCODE_OPENNURBS_CLASS_UUID)
    w.put_bytes(SUBD_CLASS_ID.bytes_le)
    w.end()
    w.begin(TCODE_OPENNURBS_CLASS_DATA)
    w.put("B", 1)                              # ON_SubD::Write: has a cage
    _write_subdimple(w, cage, version, content_serial)
    w.end()
    w.short_chunk(TCODE_OPENNURBS_CLASS_END)
    w.end()
    return bytes(w.buf)


@functools.lru_cache(maxsize=1)
def _opennurbs_version() -> int:
    """The openNURBS version rhino3dm stamps on what it encodes, so the
    archive is read as one of its own."""
    return int(r3.Point(r3.Point3d(0, 0, 0)).Encode()["opennurbs"])


def _decode(data: bytes, version: int = ARCHIVE_VERSION):
    return r3.CommonObject.Decode({
        "version": 10000,
        "archive3dm": version,
        "opennurbs": _opennurbs_version(),
        "data": base64.b64encode(data).decode("ascii"),
    })


def subd_to_r3(shape) -> r3.SubD:
    """A SubDShape as a rhino3dm SubD: the same cage, its hard creases as
    crease edges, its semi-sharp ones as Rhino 8 edge sharpness (at most
    four, Rhino's sharpest) and its hard corners as corner vertices.
    Raises ValueError for what a Rhino Sub-D cannot hold."""
    subd = _decode(_archive(shape))
    if not isinstance(subd, r3.SubD):
        raise ValueError("rhino3dm did not read back the Sub-D written "
                         "for it")
    # a no-op when the tags and coefficients written are openNURBS's own,
    # which the tests hold them to; it keeps the object right regardless
    subd.UpdateAllTagsAndSectorCoefficients()
    return subd
