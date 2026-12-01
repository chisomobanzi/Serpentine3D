"""Transform commands accept Rhino's Copy=No/Yes option chip across prompts.

Rotate, Rotate3D, Scale, Scale1D, Scale2D, ScaleNU, Orient, and Orient3Pt
default to Copy=No and create transformed copies (leaving originals untouched)
when Copy=Yes. Mirror exposes Copy=Yes/No across its line prompts while
keeping backward-compatible post-line confirmation if Copy was not toggled.
"""

from __future__ import annotations

import pytest

from serpentine3d.core import geometry as g


def _run_paper(win, name, *inputs):
    win.command_line.run_command(name)
    for text in inputs:
        win.processor.provide_text(text)


@pytest.fixture
def bare_sheet(tmp_path, monkeypatch):
    from serpentine3d.app import MainWindow
    from serpentine3d.core.layout import Layout
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    w = MainWindow()
    w.resize(1200, 800)
    lay = Layout(name="Sheet1")
    w.scene.layouts.append(lay)
    w.switch_space(lay.id)
    w.viewport.layout_view.selected = []
    yield w, lay
    w.processor.cancel()
    w.mark_saved()
    w.close()


def test_rotate_copy_yes_by_angle_and_by_reference_points(env):
    scene, sel, _hist, _ctx, proc = env
    box = scene.add(g.make_box((10.0, 0.0, 0.0), 2.0, 2.0, 2.0), name="Box")

    # Toggle Copy=Yes at center prompt, rotate by typed angle 90
    proc.run("rotate")
    assert dict(proc.option_chips()) == {"Copy": "No"}
    proc.click_object(box.id)
    proc.finish_selection()
    proc.provide_text("c=Yes")
    assert dict(proc.option_chips())["Copy"] == "Yes"
    proc.provide_text("0,0,0")
    proc.provide_text("90")

    assert not proc.busy
    objs = scene.all()
    assert len(objs) == 2
    orig = scene.get(box.id)
    copy_obj = next(o for o in objs if o.id != box.id)
    # Original unchanged, copy rotated to -Y/X rotated quadrant (0, 10)
    assert g.bbox(orig.shape)[0][:2] == pytest.approx((10.0, 0.0), abs=1e-6)
    assert g.bbox(copy_obj.shape)[1][:2] == pytest.approx((0.0, 12.0), abs=1e-6)
    assert sel.ids == [copy_obj.id]

    # Reset Copy to No explicitly on next run, toggle Copy=Yes at second ref
    proc.run("rotate")
    proc.click_object(box.id)
    proc.finish_selection()
    proc.provide_text("Copy=No")
    proc.provide_text("0,0,0")
    proc.provide_text("10,0,0")
    proc.provide_text("c=Yes")
    proc.provide_text("0,-10,0")
    assert len(scene.all()) == 3


def test_scale_scale1d_scale2d_and_scalenu_support_copy_option(env):
    scene, sel, _hist, _ctx, proc = env
    box = scene.add(g.make_box((0.0, 0.0, 0.0), 10.0, 10.0, 10.0), name="Box")

    # Scale uniform with Copy=Yes
    proc.run("scale")
    assert dict(proc.option_chips()) == {"Copy": "No"}
    proc.provide_text("Copy=Yes")
    proc.click_object(box.id)
    proc.finish_selection()
    proc.provide_text("0,0,0")
    proc.provide_text("2")
    assert len(scene.all()) == 2
    assert g.volume(scene.get(box.id).shape) == pytest.approx(1000.0, rel=1e-4)
    sc_copy = next(o for o in scene.all() if o.id != box.id)
    assert g.volume(sc_copy.shape) == pytest.approx(8000.0, rel=1e-4)
    assert sel.ids == [sc_copy.id]

    # Scale1D with c=Yes toggled at factor prompt
    sel.clear()
    proc.run("scale1d")
    proc.click_object(box.id)
    proc.finish_selection()
    proc.provide_text("Copy=No")
    proc.provide_text("0,0,0")
    proc.provide_text("c=Yes")
    proc.provide_text("10,0,0")
    proc.provide_text("30,0,0")
    assert len(scene.all()) == 3
    s1_copy = [o for o in scene.all() if o.id not in (box.id, sc_copy.id)][0]
    assert g.volume(s1_copy.shape) == pytest.approx(3000.0, rel=1e-4)

    # Scale2D with Copy=Yes
    sel.clear()
    proc.run("scale2d")
    proc.click_object(box.id)
    proc.finish_selection()
    proc.provide_text("c=Yes")
    proc.provide_text("0,0,0")
    proc.provide_text("2")
    assert len(scene.all()) == 4
    s2_copy = [o for o in scene.all()
               if o.id not in (box.id, sc_copy.id, s1_copy.id)][0]
    assert g.volume(s2_copy.shape) == pytest.approx(4000.0, rel=1e-4)

    # ScaleNU with Copy=Yes
    sel.clear()
    proc.run("scalenu")
    proc.click_object(box.id)
    proc.finish_selection()
    proc.provide_text("c=Yes")
    proc.provide_text("0,0,0")
    proc.provide_text("2")
    proc.provide_text("3")
    proc.provide_text("1")
    assert len(scene.all()) == 5
    snu_copy = scene.all()[-1]
    assert g.volume(snu_copy.shape) == pytest.approx(6000.0, rel=1e-4)


def test_rotate3d_orient_and_orient3pt_accept_copy_at_any_prompt(env):
    scene, sel, _hist, _ctx, proc = env
    pt = scene.add(g.make_point((5.0, 3.0, 0.0)))

    # Rotate3D: set Copy=Yes right at the first prompt (before axis picks)
    proc.run("rotate3d")
    assert dict(proc.option_chips()) == {"Copy": "No"}
    proc.provide_text("c=Yes")
    proc.click_object(pt.id)
    proc.finish_selection()
    proc.provide_text("0,0,0")
    proc.provide_text("10,0,0")
    proc.provide_text("90")
    assert len(scene.all()) == 2
    r3_copy = next(o for o in scene.all() if o.id != pt.id)
    assert g.point_coords(r3_copy.shape) == pytest.approx((5.0, 0.0, 3.0), abs=1e-6)
    assert sel.ids == [r3_copy.id]

    # Orient: set Copy=Yes right at reference point prompt and select result copy
    line = scene.add(g.make_line((0.0, 0.0, 0.0), (5.0, 0.0, 0.0)))
    proc.run("orient")
    assert "Copy" in dict(proc.option_chips())
    proc.click_object(line.id)
    proc.finish_selection()
    proc.provide_text("c=Yes")
    proc.provide_text("0,0,0")
    proc.provide_text("5,0,0")
    proc.provide_text("0,10,0")
    proc.provide_text("5,10,0")
    assert not proc.busy
    assert len(scene.all()) == 4
    o2_copy = scene.all()[-1]
    assert sel.ids == [o2_copy.id]

    # Orient3Pt: set Copy=Yes during selection
    proc.run("orient3pt")
    assert dict(proc.option_chips()) == {"Copy": "No"}
    proc.provide_text("c=Yes")
    proc.click_object(line.id)
    proc.finish_selection()
    proc.provide_text("0,0,0")
    proc.provide_text("5,0,0")
    proc.provide_text("0,5,0")
    proc.provide_text("0,20,0")
    proc.provide_text("5,20,0")
    proc.provide_text("0,25,0")
    assert not proc.busy
    assert len(scene.all()) == 5
    assert sel.ids == [scene.all()[-1].id]


def test_mirror_copies_by_default_and_asks_nothing_after_the_line(env):
    """Copy=Yes on its chip is Mirror's answer to whether the original
    stays, so the line finishes it, as in Rhino."""
    scene, sel, _hist, _ctx, proc = env
    box = scene.add(g.make_box((2.0, 0.0, 0.0), 2.0, 2.0, 2.0))

    # Copy=No on the line prompt mirrors in place
    proc.run("mirror")
    assert dict(proc.option_chips()) == {"Copy": "Yes"}
    proc.click_object(box.id)
    proc.finish_selection()
    proc.provide_text("0,0,0")
    proc.provide_text("c=No")
    proc.provide_text("0,10,0")
    assert not proc.busy
    assert len(scene.all()) == 1
    _mn, mx = g.bbox(scene.get(box.id).shape)
    assert mx[0] == pytest.approx(-2.0, abs=1e-6)

    # Copy left alone keeps the original and selects the mirrored copy
    proc.run("mirror")
    proc.click_object(box.id)
    proc.finish_selection()
    proc.provide_text("0,0,0")
    proc.provide_text("0,10,0")
    assert not proc.busy
    assert len(scene.all()) == 2
    copy = next(o for o in scene.all() if o.id != box.id)
    assert g.bbox(copy.shape)[0][0] == pytest.approx(2.0, abs=1e-6)
    assert sel.ids == [copy.id]


@pytest.mark.parametrize("command", [
    "rotate", "rotate3d", "scale", "scale1d", "scale2d", "scalenu", "mirror"])
def test_a_held_face_is_offered_no_copy(env, command):
    """A held face or edge is part of its object: there is nothing to copy,
    so it is transformed in place and Copy is not offered for it."""
    scene, sel, _hist, _ctx, proc = env
    box = scene.add(g.make_box((0.0, 0.0, 0.0), 10.0, 10.0, 10.0))
    sel.set_subobjects([(box.id, "face", 2)])

    proc.run(command)

    assert proc.busy
    assert "Copy" not in dict(proc.option_chips())
    proc.cancel()


def test_paper_rotate_and_scale_support_copy_yes(bare_sheet):
    w, lay = bare_sheet
    shape = g.make_line((10.0, 10.0, 0.0), (30.0, 10.0, 0.0))
    obj = lay.add(shape)
    w.viewport.layout_view.selected = [("object", obj)]

    _run_paper(w, "rotate", "Copy=Yes", "10,10,0", "90")
    assert len(lay.objects) == 2

    w.viewport.layout_view.selected = [("object", obj)]
    _run_paper(w, "scale", "Copy=Yes", "10,10,0", "2")
    assert len(lay.objects) == 3
