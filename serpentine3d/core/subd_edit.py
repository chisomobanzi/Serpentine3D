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
