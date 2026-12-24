"""A copy is what it was copied from, not a loose shape that looks like it.

Copy, Copy=Yes on Rotate and the rest, the arrays and CopyToLayer all make
their copies through Scene.add_from. That carried colour, material and the
like but not linetype or draw order, so a dashed curve's copy came out
solid; and it was only ever a piece's carry-over, so a copy also lost its
name, a clipping plane's copy was a plain surface, and a block instance's
copy was loose geometry. A copy also joined its original's group: copy a
grouped pair and the group held four, so clicking an original picked the
copies up as well. Rhino makes the copies a group of their own.

What a piece of an object keeps (Split, Explode, Trim) stays a display
matter: linetype and draw order, but not a name, a block or a plane role.
"""

from __future__ import annotations

from serpentine3d.core import geometry as g


def _copy(proc, objs, *, by=(0.0, 0.0, 20.0), times=1):
    proc.run("copy")
    for o in objs:
        proc.click_object(o.id)
    proc.finish_selection()
    proc.provide_text("0,0,0")
    for i in range(1, times + 1):
        proc.provide_text(",".join(str(c * i) for c in by))
    proc.provide_text("")
    assert not proc.busy


def _made(scene, before):
    return [o for o in scene.all() if o.id not in before]


def _box(scene, x=0.0, **fields):
    obj = scene.add(g.make_box((x, 0.0, 0.0), 2.0, 2.0, 2.0))
    if fields:
        obj = scene.update(obj.id, **fields)
    return obj


# -- what a copy keeps --

def test_a_copy_keeps_its_linetype_and_draw_order(env):
    scene, _sel, _h, _ctx, proc = env
    box = _box(scene, linetype="Dashed", draw_order=3)
    before = set(scene.objects)
    _copy(proc, [box])
    (copy,) = _made(scene, before)
    assert copy.linetype == "Dashed"
    assert copy.draw_order == 3


def test_a_named_copy_keeps_its_name(env):
    scene, _sel, _h, _ctx, proc = env
    box = _box(scene, name="Bracket")
    before = set(scene.objects)
    _copy(proc, [box])
    (copy,) = _made(scene, before)
    assert copy.name == "Bracket"


def test_a_numbered_name_is_numbered_on(env):
    scene, _sel, _h, _ctx, proc = env
    bolt = _box(scene, name="Bolt 03")
    _box(scene, x=10.0, name="Bolt 04")
    before = set(scene.objects)
    _copy(proc, [bolt], times=2)
    names = sorted(o.name for o in _made(scene, before))
    assert names == ["Bolt 05", "Bolt 06"]


def test_an_automatic_name_is_the_next_automatic_one(env):
    scene, _sel, _h, _ctx, proc = env
    box = _box(scene)
    assert box.name == "Solid 01"
    before = set(scene.objects)
    _copy(proc, [box])
    (copy,) = _made(scene, before)
    assert copy.name == "Solid 02"
    assert scene.add(g.make_box((50, 0, 0), 1, 1, 1)).name == "Solid 03"


def test_a_clipping_plane_s_copy_is_a_clipping_plane(env):
    scene, _sel, _h, _ctx, proc = env
    proc.run("clippingplane")
    proc.provide_text("0,0,0")
    proc.provide_text("5,5,0")
    (plane,) = scene.all()
    assert plane.clip_plane
    before = set(scene.objects)
    _copy(proc, [plane])
    (copy,) = _made(scene, before)
    assert copy.clip_plane == plane.clip_plane
    assert copy.clip_plane is not plane.clip_plane


def test_a_block_instance_s_copy_is_another_instance(env):
    scene, sel, _h, _ctx, proc = env
    ring = scene.add(g.make_circle((0.0, 0.0, 0.0), 1.0))
    sel.set([ring.id])
    proc.run("block")
    proc.provide_text("Washer")
    (inst,) = scene.all()
    assert inst.block_id
    before = set(scene.objects)
    _copy(proc, [inst])
    (copy,) = _made(scene, before)
    assert copy.block_id == inst.block_id


# -- groups --

def _grouped_pair(scene, sel, proc):
    a = _box(scene)
    b = _box(scene, x=10.0)
    sel.set([a.id, b.id])
    proc.run("group")
    gid = scene.get(a.id).group_id
    assert gid and scene.get(b.id).group_id == gid
    return scene.get(a.id), scene.get(b.id), gid


def _members(scene, gid):
    return {o.id for o in scene.all() if o.group_id == gid}


def test_copying_a_group_makes_a_group_of_its_own(env):
    scene, sel, _h, _ctx, proc = env
    a, b, gid = _grouped_pair(scene, sel, proc)
    before = set(scene.objects)
    _copy(proc, [a, b])
    made = _made(scene, before)
    assert _members(scene, gid) == {a.id, b.id}
    new = {o.group_id for o in made}
    assert len(new) == 1 and None not in new and gid not in new
    assert _members(scene, new.pop()) == {o.id for o in made}


def test_each_copy_of_a_group_is_its_own_group(env):
    scene, sel, _h, _ctx, proc = env
    a, b, gid = _grouped_pair(scene, sel, proc)
    before = set(scene.objects)
    _copy(proc, [a, b], times=2)
    made = _made(scene, before)
    groups = {o.group_id for o in made}
    assert len(groups) == 2 and gid not in groups
    assert all(len(_members(scene, x)) == 2 for x in groups)


def test_an_ungrouped_copy_stays_ungrouped(env):
    scene, _sel, _h, _ctx, proc = env
    box = _box(scene)
    before = set(scene.objects)
    _copy(proc, [box])
    (copy,) = _made(scene, before)
    assert copy.group_id is None


def test_each_item_of_an_array_of_a_group_is_a_group(env):
    scene, sel, _h, _ctx, proc = env
    a, b, gid = _grouped_pair(scene, sel, proc)
    before = set(scene.objects)
    proc.run("array")
    proc.click_object(a.id)
    proc.click_object(b.id)
    proc.finish_selection()
    proc.provide_text("3")           # count X
    proc.provide_text("1")           # count Y
    proc.provide_text("30")          # spacing X
    assert not proc.busy
    made = _made(scene, before)
    assert len(made) == 4
    groups = {o.group_id for o in made}
    assert len(groups) == 2 and gid not in groups
    assert _members(scene, gid) == {a.id, b.id}


def test_rotate_with_copy_yes_keeps_what_copy_keeps(env):
    scene, sel, _h, _ctx, proc = env
    a, b, gid = _grouped_pair(scene, sel, proc)
    scene.update(a.id, name="Left", linetype="Dashed")
    before = set(scene.objects)
    proc.run("rotate")
    proc.click_object(a.id)
    proc.click_object(b.id)
    proc.finish_selection()
    proc.provide_text("c=Yes")
    proc.provide_text("0,0,0")
    proc.provide_text("90")
    assert not proc.busy
    made = {o.name: o for o in _made(scene, before)}
    assert made["Left"].linetype == "Dashed"
    assert len({o.group_id for o in made.values()}) == 1
    assert gid not in {o.group_id for o in made.values()}


# -- a piece is not a copy --

def test_a_piece_keeps_how_it_looks_but_not_what_it_is(env):
    scene, _sel, _h, _ctx, _proc = env
    box = _box(scene, name="Bracket", linetype="Dashed", draw_order=2,
               clip_plane={"enabled": True})
    piece = scene.add_from(g.make_box((0, 0, 9), 1, 1, 1), scene.get(box.id))
    assert piece.linetype == "Dashed" and piece.draw_order == 2
    assert piece.name != "Bracket"
    assert piece.clip_plane is None


def test_copying_a_group_to_a_layer_makes_a_group_of_its_own(env):
    scene, sel, _h, _ctx, proc = env
    a, b, gid = _grouped_pair(scene, sel, proc)
    layer = scene.layers.create("Copies")
    copies = scene.copy_to_layer([a.id, b.id], layer.id)
    assert _members(scene, gid) == {a.id, b.id}
    new = {o.group_id for o in copies}
    assert len(new) == 1 and gid not in new and None not in new
