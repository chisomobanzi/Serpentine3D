"""The parts of an imported mesh: what an STL of an assembly is made of.

An STL keeps no parts, only triangles. Its pieces (triangles that reach
one another through shared corners) are a start, but a real file has far
more pieces than parts: a product model of 733,000 triangles measured
1,916 pieces, of which 434 were closed solids and the rest open surfaces
and fragments of a few triangles, the leftovers of an export. Splitting it
piece by piece gives 1,916 objects nobody can work with.

A part here is a closed piece, with any cavities inside it: the inner wall
of a hollow part is a closed piece too, but one facing the other way, and
taken for a part of its own it would fill the hole. Every other piece, an open surface or a
fragment, belongs to the smallest part whose box holds it, or failing that
the smallest one it touches; what belongs nowhere is kept apart as loose.
A file of nothing but open surfaces has its large pieces as parts. All
of it is done on arrays, so the 733,000 triangles take seconds.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .mesh import MeshShape, _weld

# in a file with no closed pieces at all, a piece is a part when its box is
# at least this share of the whole model's
_SURFACE_PART_SHARE = 0.05
# how far a box may stick out of another's and still count as inside it
_PAD = 0.01
# rows of pieces compared against all parts at once
_CHUNK = 2048


@dataclass
class MeshParts:
    parts: list             # [MeshShape], largest first
    loose: MeshShape | None  # what belongs to no part, in one mesh
    pieces: int             # separate pieces found
    closed: int             # of which closed
    folded: int             # pieces folded into a part
    cavities: int = 0       # closed pieces that are the inside of a part


def components(n: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """For n nodes joined in pairs (a[i], b[i]), each node's component,
    named by its smallest node. Labels flow to the smallest along every
    pair and are chased to their root, until nothing moves: a few dozen
    array passes where a Python union-find walks every pair."""
    label = np.arange(n)
    if not len(a):
        return label
    while True:
        lowest = np.minimum(label[a], label[b])
        moved = label.copy()
        np.minimum.at(moved, a, lowest)
        np.minimum.at(moved, b, lowest)
        while True:
            chased = moved[moved]
            if np.array_equal(chased, moved):
                break
            moved = chased
        if np.array_equal(moved, label):
            return label
        label = moved


def smart_parts(mesh: MeshShape, smallest: float = 0.0) -> MeshParts:
    """Split a mesh into its parts. `smallest` is a size (the diagonal of
    a part's box): a closed piece smaller than that is folded into the part
    around it rather than kept as a part of its own; 0 keeps every one.

    A mesh that is all one part comes back as itself. Parts keep the
    mesh's own vertices, and its normals where it has them."""
    points, canonical = _weld(np.asarray(mesh.vertices, np.float64))
    tris = canonical[np.asarray(mesh.triangles, np.int64)]
    real = ((tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2])
            & (tris[:, 0] != tris[:, 2]))
    tris = tris[real]
    if not len(tris):
        return MeshParts([mesh], None, 1, 0, 0)
    own = mesh.triangles[real]          # the same triangles, not welded
    label = components(len(points), np.concatenate((tris[:, 0], tris[:, 1])),
                       np.concatenate((tris[:, 1], tris[:, 2])))
    _, piece, counts = np.unique(label[tris[:, 0]], return_inverse=True,
                                 return_counts=True)
    piece = np.asarray(piece).ravel()
    n_pieces = len(counts)
    closed = _closed_pieces(tris, piece, n_pieces, len(points))
    lo, hi = _boxes(points, tris, piece, n_pieces)
    diag = np.linalg.norm(hi - lo, axis=1)
    model = float(np.linalg.norm(points.max(0) - points.min(0)))

    around = cavity_owners(points, tris, piece, closed, lo, hi)
    cavity = around >= 0
    solid = closed & ~cavity
    is_part = solid & (diag >= smallest)
    if not is_part.any():
        if solid.any():
            # every one is under the size asked for: the largest is what
            # the others are folded into
            is_part[int(np.argmax(np.where(solid, diag, -1.0)))] = True
        else:
            is_part = diag >= _SURFACE_PART_SHARE * model
    if not is_part.any():
        is_part[int(np.argmax(counts))] = True
    owner = _owners(lo, hi, is_part, _PAD * model)

    group = np.where(is_part, np.arange(n_pieces), owner)   # -1: loose
    group[cavity] = group[around[cavity]]   # wherever the part it is in went
    tri_group = group[piece]
    parts = []
    for g in sorted(set(np.flatnonzero(is_part).tolist()),
                    key=lambda g: -int((tri_group == g).sum())):
        parts.append(submesh(mesh, own[tri_group == g]))
    loose_tris = own[tri_group < 0]
    loose = submesh(mesh, loose_tris) if len(loose_tris) else None
    if len(parts) == 1 and loose is None:
        parts = [mesh]
    folded = int((~is_part & ~cavity & (owner >= 0)).sum())
    return MeshParts(parts, loose, n_pieces, int(closed.sum()), folded,
                     int(cavity.sum()))


def cavity_owners(points, tris, piece, closed, lo, hi) -> np.ndarray:
    """For each piece that is the wall of a cavity, the piece it hollows
    out; -1 for every other piece.

    A cavity's wall is a closed piece inside another and facing the other
    way. Facing is compared between the two rather than with outward, since
    a whole file can be wound inside out. A piece inside a cavity is a part
    again, loose in the hollow."""
    n_pieces = len(closed)
    around = np.full(n_pieces, -1)
    if int(closed.sum()) < 2:
        return around
    # six times each piece's signed volume, about its own corner so that a
    # part far from the origin keeps its digits
    p0, p1, p2 = (points[tris[:, i]] - lo[piece] for i in range(3))
    volume = np.bincount(piece, np.einsum("ij,ij->i", p0, np.cross(p1, p2)),
                         minlength=n_pieces)
    size = np.linalg.norm(hi - lo, axis=1)
    facing = np.where(np.abs(volume) > 1e-9 * size ** 3, np.sign(volume), 0)
    if not (np.any(facing[closed] > 0) and np.any(facing[closed] < 0)):
        return around                   # nothing faces the other way
    order = np.argsort(piece, kind="stable")
    members = np.split(order, np.flatnonzero(np.diff(piece[order])) + 1)
    bulk = np.abs(volume)
    solid = closed & (facing != 0)
    # largest first, so what is around a piece has been settled before it
    for k in sorted(np.flatnonzero(solid), key=lambda k: -bulk[k]):
        holds = np.flatnonzero(solid & (bulk > bulk[k])
                               & np.all(lo <= lo[k], axis=1)
                               & np.all(hi >= hi[k], axis=1))
        if not np.any(facing[holds] == -facing[k]):
            continue
        corners = np.unique(tris[members[k]])
        probes = points[corners[[0, len(corners) // 2, -1]]]
        for h in sorted(holds, key=lambda h: bulk[h]):
            if _holds(points[tris[members[h]]], probes):
                # the nearest piece around it is what decides
                if facing[h] == -facing[k] and around[h] < 0:
                    around[k] = h
                break
    return around


def _holds(corners, probes) -> bool:
    """Whether the closed surface these (T, 3, 3) triangles make goes round
    most of the probes: the solid angle it fills, seen from each, is a whole
    sphere from inside and nothing from outside."""
    turns = []
    for p in probes:
        a, b, c = (corners[:, i] - p for i in range(3))
        la, lb, lc = (np.linalg.norm(v, axis=1) for v in (a, b, c))
        top = np.einsum("ij,ij->i", a, np.cross(b, c))
        under = (la * lb * lc + np.einsum("ij,ij->i", a, b) * lc
                 + np.einsum("ij,ij->i", b, c) * la
                 + np.einsum("ij,ij->i", c, a) * lb)
        turns.append(abs(np.arctan2(top, under).sum()) / (2 * np.pi))
    return float(np.median(turns)) > 0.75


def hollow(mesh: MeshShape):
    """(outer, [cavities]) for a mesh that is one solid with cavities in
    it, each a mesh of its own; None for any other mesh."""
    points, canonical = _weld(np.asarray(mesh.vertices, np.float64))
    tris = canonical[np.asarray(mesh.triangles, np.int64)]
    real = ((tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2])
            & (tris[:, 0] != tris[:, 2]))
    tris, own = tris[real], mesh.triangles[real]
    if not len(tris):
        return None
    label = components(len(points), np.concatenate((tris[:, 0], tris[:, 1])),
                       np.concatenate((tris[:, 1], tris[:, 2])))
    _, piece = np.unique(label[tris[:, 0]], return_inverse=True)
    piece = np.asarray(piece).ravel()
    n_pieces = int(piece.max()) + 1
    if n_pieces < 2:
        return None
    closed = _closed_pieces(tris, piece, n_pieces, len(points))
    lo, hi = _boxes(points, tris, piece, n_pieces)
    around = cavity_owners(points, tris, piece, closed, lo, hi)
    outer = np.flatnonzero(around < 0)
    if len(outer) != 1:
        return None
    return (submesh(mesh, own[piece == outer[0]]),
            [submesh(mesh, own[piece == k])
             for k in np.flatnonzero(around >= 0)])


def _closed_pieces(tris, piece, n_pieces, n_points) -> np.ndarray:
    """Which pieces have every edge shared by exactly two triangles."""
    start = tris.ravel()
    end = tris[:, [1, 2, 0]].ravel()
    key = np.minimum(start, end) * n_points + np.maximum(start, end)
    owner = np.repeat(piece, 3)
    keys, first, uses = np.unique(key, return_index=True, return_counts=True)
    open_pieces = np.unique(owner[first[uses != 2]])
    closed = np.ones(n_pieces, bool)
    closed[open_pieces] = False
    return closed


def _boxes(points, tris, piece, n_pieces):
    corners = points[tris]                       # (T, 3, 3)
    tlo, thi = corners.min(axis=1), corners.max(axis=1)
    lo = np.full((n_pieces, 3), np.inf)
    hi = np.full((n_pieces, 3), -np.inf)
    np.minimum.at(lo, piece, tlo)
    np.maximum.at(hi, piece, thi)
    return lo, hi


def _owners(lo, hi, is_part, pad) -> np.ndarray:
    """For each piece that is not a part, the smallest part whose box holds
    its box, else the smallest whose box touches it; -1 for neither."""
    parts = np.flatnonzero(is_part)
    owner = np.full(len(lo), -1)
    others = np.flatnonzero(~is_part)
    if not len(parts) or not len(others):
        return owner
    plo, phi = lo[parts], hi[parts]
    volume = np.prod(np.maximum(phi - plo, 1e-12), axis=1)
    for start in range(0, len(others), _CHUNK):
        rows = others[start:start + _CHUNK]
        olo, ohi = lo[rows][:, None, :], hi[rows][:, None, :]
        inside = np.all((plo[None] - pad <= olo) & (ohi <= phi[None] + pad),
                        axis=2)
        touching = np.all((olo <= phi[None] + pad) & (plo[None] - pad <= ohi),
                          axis=2)
        for k, row in enumerate(rows):
            for fit in (inside[k], touching[k]):
                if fit.any():
                    candidates = np.flatnonzero(fit)
                    owner[row] = parts[candidates[np.argmin(
                        volume[candidates])]]
                    break
    return owner


def submesh(mesh: MeshShape, tris) -> MeshShape:
    """Some of a mesh's triangles as a mesh, with the vertices they use as
    they were, and the normals that go with them."""
    used, local = np.unique(tris, return_inverse=True)
    return MeshShape(mesh.vertices[used], np.asarray(local).reshape(-1, 3),
                     None if mesh.normals is None else mesh.normals[used])
