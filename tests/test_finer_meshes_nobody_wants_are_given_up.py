"""Finer meshes no pane will draw are given up (#232).

A pane asks for finer meshes each time its camera settles. Zoomed in notch
by notch, it settled again before the last ask was done, and every ask
still ran to its end on the pane's three workers: the work went on after
the wheel stopped, and after the window closed, until the last of it was
done. An ask now stops between faces once a newer one has taken its place
or its pane has closed, and a closed pane's queue is dropped.
"""

from __future__ import annotations

import math
import threading

import numpy as np
import pytest
from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound
from PySide6.QtWidgets import QApplication

from serpentine3d.core import geometry as g
from serpentine3d.core import refine
from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.core.tessellate import tessellate
from serpentine3d.ui.camera import Camera
from serpentine3d.ui.viewport import Viewport

W, H = 800, 600


class _Later:
    """A worker pool that runs what it was handed only when told to."""

    def __init__(self):
        self.queued = []

    def submit(self, fn, *args, **kw):
        self.queued.append(lambda: fn(*args, **kw))

    def run(self):
        while self.queued:
            self.queued.pop(0)()


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def pane(app, monkeypatch):
    scene = Scene()
    vp = Viewport(scene, SelectionManager(scene))
    vp.resize(W, H)
    pool = _Later()
    monkeypatch.setattr(vp, "_worker_pool", lambda: pool)
    try:
        yield vp, scene, pool
    finally:
        vp.deleteLater()
        QApplication.processEvents()


def _look(camera, target, half_height):
    """Parallel, along -X at `target`, `2 * half_height` units tall."""
    camera.projection = "parallel"
    camera.target = np.asarray(target, float)
    camera.distance = half_height / math.tan(math.radians(camera.fov) / 2)
    camera.azimuth = 0.0
    camera.elevation = 0.0


def _three_balls():
    """Three spheres side by side, one face each."""
    out = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(out)
    for y in (-45.0, 0.0, 45.0):
        b.Add(out, g.make_sphere((0, y, 0), 20.0))
    return out


def test_a_mesh_no_longer_wanted_stops_between_faces(monkeypatch):
    shape = _three_balls()
    base = tessellate(shape)
    camera = Camera()
    _look(camera, (20, 0, 0), 25.0)
    levels = refine.plan(shape, base, refine.View.of(camera, W, H))
    assert len(levels) == 3
    made = []
    real = refine._piece
    monkeypatch.setattr(refine, "_piece",
                        lambda base, facts, face, level:
                        made.append(face) or real(base, facts, face, level))
    answers = iter([True])          # wanted for the first face, then not
    assert refine.refined(shape, base, levels,
                          wanted=lambda: next(answers, False)) is None
    assert len(made) == 1


def _foreseen_short(shape, base):
    """Make `plan` foresee an eighth of what the faces really mesh to, as
    it did for #232's B-spline faces, which BRepMesh meshed with 7,526
    triangles where it had made 32 for one deflection more."""
    facts = refine._facts_for(shape, base)
    facts.counts = facts.counts // 8


def test_faces_that_mesh_finer_than_foreseen_still_keep_to_the_budget():
    shape = _three_balls()
    base = tessellate(shape)
    camera = Camera()
    _look(camera, (20, 0, 0), 25.0)
    view = refine.View.of(camera, W, H)
    # left to `plan`, they would come to more; measured on a mesh of their
    # own, so this one has learnt nothing from it
    other = tessellate(shape)
    _foreseen_short(shape, other)
    facts = refine._facts_for(shape, other)
    assert sum(len(refine._piece(other, facts, face, level)[2])
               for face, level in refine.plan(shape, other, view,
                                              6000).items()) > 6000
    _foreseen_short(shape, base)
    levels = refine.budgeted(shape, base, view, budget=6000)
    assert levels
    fine = refine.refined(shape, base, levels)
    assert np.isin(fine.face_of_triangle, list(levels)).sum() <= 6000


def test_a_face_that_will_not_fit_is_never_meshed(monkeypatch):
    # The face nearest the eye asks for the finest mesh, and meshing it is
    # the dearest thing there is to do: for #232's B-spline faces a second
    # and a half, with the view frozen. The coarser faces are meshed first,
    # and say by how much the plan falls short, before it is.
    out = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(out)
    for x, y in ((0.0, -45.0), (-60.0, 0.0), (-180.0, 45.0)):
        b.Add(out, g.make_sphere((x, y, 0), 20.0))
    base = tessellate(out)
    camera = Camera()
    camera.projection = "perspective"
    camera.target = np.zeros(3)
    camera.distance = 40.0
    camera.azimuth = camera.elevation = 0.0
    view = refine.View.of(camera, W, H)
    first = refine.plan(out, base, view)
    assert first[0] > first[1] > first[2]     # nearest finest
    _foreseen_short(out, base)
    made = []
    real = refine._piece
    monkeypatch.setattr(refine, "_piece",
                        lambda base, facts, face, level:
                        made.append((face, level))
                        or real(base, facts, face, level))
    levels = refine.budgeted(out, base, view, budget=12_000)
    assert (0, first[0]) not in made
    fine = refine.refined(out, base, levels)
    assert np.isin(fine.face_of_triangle, list(levels)).sum() <= 12_000


def test_what_faces_came_to_is_foreseen_the_next_time():
    shape = _three_balls()
    base = tessellate(shape)
    camera = Camera()
    _look(camera, (20, 0, 0), 25.0)
    view = refine.View.of(camera, W, H)
    _foreseen_short(shape, base)
    levels = refine.budgeted(shape, base, view, budget=6000)
    assert refine.plan(shape, base, view, 6000) == levels


def test_faces_that_mesh_as_foreseen_get_the_levels_planned():
    shape = _three_balls()
    base = tessellate(shape)
    camera = Camera()
    _look(camera, (20, 0, 0), 25.0)
    view = refine.View.of(camera, W, H)
    planned = refine.plan(shape, base, view)
    assert refine.budgeted(shape, base, view) == planned


def test_a_budgeted_plan_no_longer_wanted_gives_up():
    shape = _three_balls()
    base = tessellate(shape)
    camera = Camera()
    _look(camera, (20, 0, 0), 25.0)
    assert refine.budgeted(shape, base, refine.View.of(camera, W, H),
                           wanted=lambda: False) is None


def test_an_ask_overtaken_before_it_started_meshes_nothing(pane,
                                                           monkeypatch):
    vp, scene, pool = pane
    ball = scene.add(g.make_sphere((0, 0, 0), 20.0), name="Ball")
    ball.mesh                                       # noqa: B018
    planned = []
    real = refine.plan
    monkeypatch.setattr(refine, "plan", lambda shape, *a, **kw:
                        planned.append(shape) or real(shape, *a, **kw))
    _look(vp.camera, (20, 0, 0), 1.0)
    vp._refine.plan()
    _look(vp.camera, (20, 0, 0), 0.5)  # the wheel turned before it started
    vp._refine.plan()
    pool.run()
    QApplication.processEvents()
    assert len(planned) == 1
    assert vp._refine.shown(ball) is not ball.mesh  # the newer one landed


def test_an_ask_overtaken_while_meshing_stops_at_the_next_face(pane,
                                                               monkeypatch):
    vp, scene, pool = pane
    balls = scene.add(_three_balls(), name="Balls")
    balls.mesh                                      # noqa: B018
    _look(vp.camera, (20, 0, 0), 25.0)
    vp._refine.plan()
    made = []
    real = refine._piece

    def piece(base, facts, face, level):
        made.append(face)
        if len(made) == 1:          # the camera settles somewhere else
            _look(vp.camera, (20, 0, 0), 20.0)
            vp._refine.plan()
        return real(base, facts, face, level)
    monkeypatch.setattr(refine, "_piece", piece)
    pool.queued.pop(0)()            # the first ask, alone
    assert len(made) == 1


def test_a_closed_pane_meshes_nothing_it_had_asked_for(pane, monkeypatch):
    vp, scene, pool = pane
    ball = scene.add(g.make_sphere((0, 0, 0), 20.0), name="Ball")
    ball.mesh                                       # noqa: B018
    planned = []
    real = refine.plan
    monkeypatch.setattr(refine, "plan", lambda shape, *a, **kw:
                        planned.append(shape) or real(shape, *a, **kw))
    _look(vp.camera, (20, 0, 0), 1.0)
    vp._refine.plan()
    vp.stop_workers()
    pool.run()
    assert planned == []


def test_a_closed_pane_drops_the_work_still_queued(app):
    scene = Scene()
    vp = Viewport(scene, SelectionManager(scene))
    release = threading.Event()
    try:
        pool = vp._worker_pool()
        busy = [pool.submit(release.wait, 10) for _ in range(3)]
        ran = []
        queued = pool.submit(lambda: ran.append(True))
        vp.stop_workers()
        release.set()
        for f in busy:
            f.result(timeout=10)
        assert queued.cancelled()
        assert ran == []
    finally:
        release.set()               # never leave the workers waiting
        vp.deleteLater()
        QApplication.processEvents()


def test_closing_the_window_stops_every_panes_workers(app, monkeypatch):
    from serpentine3d.app import MainWindow
    stopped = []
    monkeypatch.setattr(Viewport, "stop_workers",
                        lambda self: stopped.append(self))
    w = MainWindow()
    panes = w.findChildren(Viewport)
    assert panes
    w.mark_saved()
    w.close()
    assert all(any(p is s for s in stopped) for p in panes)
