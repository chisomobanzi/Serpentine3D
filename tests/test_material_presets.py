"""Material presets: what the `material` command offers, and what each one
means to Cycles.

A preset is a material dict like any other, so every display reads it the
way it reads one made by hand. Raytraced mode reads a few more keys
(transmission, ior, dispersion, coat), and `cycles_material` turns any
material, old ones included, into what the Cycles binding takes.
"""
from __future__ import annotations

import pytest

from serpentine3d.core import geometry as g
from serpentine3d.core.materials import PRESETS, cycles_material

KEYS = {"metallic", "roughness", "opacity", "transmission", "ior",
        "dispersion", "coat", "preset"}
METALS = ("Gold", "Rose gold", "White gold", "Platinum", "Silver", "Copper")
GEMS = ("Diamond", "Sapphire", "Ruby", "Emerald")


def test_every_preset_carries_every_key_and_its_name():
    for name, mat in PRESETS.items():
        assert KEYS <= set(mat), f"{name} lacks {KEYS - set(mat)}"
        assert mat["preset"] == name
        assert 0.0 <= mat["opacity"] <= 1.0


def test_the_first_four_keep_the_look_they_always_had():
    was = {"Matte": (0.0, 0.9, 1.0), "Plastic": (0.0, 0.35, 1.0),
           "Metal": (1.0, 0.25, 1.0), "Glass": (0.0, 0.05, 0.35)}
    assert list(PRESETS)[:4] == list(was)
    for name, (metallic, roughness, opacity) in was.items():
        mat = PRESETS[name]
        assert (mat["metallic"], mat["roughness"], mat["opacity"]) == \
            (metallic, roughness, opacity), name
    assert PRESETS["Glass"]["transmission"] == 1.0
    assert PRESETS["Glass"]["ior"] == pytest.approx(1.5)
    # colourless presets take the object's own colour
    for name in was:
        assert "color" not in PRESETS[name]


def test_metals_are_polished_metal_in_their_own_colour():
    for name in METALS:
        mat = PRESETS[name]
        assert mat["metallic"] == 1.0 and mat["transmission"] == 0.0, name
        assert 0.12 <= mat["roughness"] <= 0.2, name
        assert mat["opacity"] == 1.0, name
        assert all(0.0 < c <= 1.0 for c in mat["color"]), name
    gold = PRESETS["Gold"]["color"]
    assert gold == pytest.approx((1.0, 0.77, 0.34), abs=0.03)
    assert PRESETS["Silver"]["color"] == pytest.approx((0.97, 0.96, 0.92),
                                                      abs=0.03)
    # gold is yellow, copper and rose gold redder, platinum and silver grey
    assert gold[0] > gold[1] > gold[2]
    for warm in ("Copper", "Rose gold"):
        r, g_, b = PRESETS[warm]["color"]
        assert r > g_ > b and g_ / r < gold[1] / gold[0]
    for grey in ("Platinum", "Silver", "White gold"):
        c = PRESETS[grey]["color"]
        assert max(c) - min(c) < 0.15, grey


def test_gems_are_clear_and_bend_light_by_their_own_index():
    for name in GEMS:
        mat = PRESETS[name]
        assert mat["transmission"] == 1.0 and mat["metallic"] == 0.0, name
        assert mat["roughness"] == 0.0, name
        # the GL views have no refraction: a see-through gem stands in
        assert mat["opacity"] == pytest.approx(0.35, abs=0.1), name
    assert PRESETS["Diamond"]["ior"] == pytest.approx(2.42)
    assert PRESETS["Diamond"]["dispersion"] > 0.0
    assert PRESETS["Sapphire"]["ior"] == pytest.approx(1.77)
    assert PRESETS["Ruby"]["ior"] == pytest.approx(1.77)
    assert PRESETS["Emerald"]["ior"] == pytest.approx(1.58)
    # the colour is the tint light picks up passing through
    r, g_, b = PRESETS["Sapphire"]["color"]
    assert b > g_ > r and b >= 0.9
    r, g_, b = PRESETS["Ruby"]["color"]
    assert r > max(g_, b) and r >= 0.9
    r, g_, b = PRESETS["Emerald"]["color"]
    assert g_ > max(r, b) and g_ >= 0.7


def test_ceramic_is_a_glazed_dielectric():
    mat = PRESETS["Ceramic"]
    assert mat["metallic"] == 0.0 and mat["transmission"] == 0.0
    assert mat["coat"] > 0.0


# -- what Cycles is handed ----------------------------------------------------

def test_no_material_renders_a_plain_dielectric_in_the_objects_colour():
    assert cycles_material(None, (0.2, 0.4, 0.6)) == {
        "color": (0.2, 0.4, 0.6), "metallic": 0.0, "roughness": 0.5,
        "transmission": 0.0, "ior": 1.5, "dispersion": 0.0, "coat": 0.0}


def test_a_preset_goes_through_whole():
    got = cycles_material(PRESETS["Diamond"], PRESETS["Diamond"]["color"])
    assert got["transmission"] == 1.0 and got["ior"] == pytest.approx(2.42)
    assert got["dispersion"] == PRESETS["Diamond"]["dispersion"]
    assert got["roughness"] == 0.0 and got["metallic"] == 0.0
    coat = cycles_material(PRESETS["Ceramic"], (1, 1, 1))["coat"]
    assert coat == PRESETS["Ceramic"]["coat"]


def test_an_old_see_through_material_renders_as_glass_never_metal():
    """Materials saved before the Cycles keys say glass only by opacity."""
    got = cycles_material({"opacity": 0.5, "metallic": 1.0}, (1, 1, 1))
    assert got["transmission"] == 1.0 and got["metallic"] == 0.0
    assert got["ior"] == pytest.approx(1.5)
    solid = cycles_material({"metallic": 1.0, "roughness": 0.2}, (1, 0, 0))
    assert solid["transmission"] == 0.0 and solid["metallic"] == 1.0
    assert solid["roughness"] == 0.2
    assert all(isinstance(c, float) for c in solid["color"])


def test_a_stated_transmission_wins_over_opacity():
    got = cycles_material({"opacity": 0.4, "transmission": 0.0}, (1, 1, 1))
    assert got["transmission"] == 0.0


# -- the command --------------------------------------------------------------

def _assign(proc, scene, answer):
    box = scene.add(g.make_box((0, 0, 0), 1, 1, 1), name="Box")
    proc.run("material")
    proc.click_object(box.id)
    proc.finish_selection()
    proc.provide_text(answer)
    return scene.get(box.id)


def test_the_command_offers_every_preset(env):
    scene, _sel, _hist, _ctx, proc = env
    box = scene.add(g.make_box((0, 0, 0), 1, 1, 1), name="Box")
    proc.run("material")
    proc.click_object(box.id)
    proc.finish_selection()
    assert proc.request.options == [*PRESETS, "Custom", "Remove"]
    proc.cancel()


@pytest.mark.parametrize("typed, name", [("Rose gold", "Rose gold"),
                                         ("sapph", "Sapphire"),
                                         ("diamond", "Diamond"),
                                         ("Glass", "Glass")])
def test_a_preset_is_stored_with_its_name(env, typed, name):
    scene, _sel, _hist, _ctx, proc = env
    obj = _assign(proc, scene, typed)
    assert obj.material == PRESETS[name]
    assert obj.material["preset"] == name
    # a copy, so editing one object's material never edits the preset
    assert obj.material is not PRESETS[name]


def test_rendered_mode_reads_a_metals_colour(env):
    scene, _sel, _hist, _ctx, proc = env
    obj = _assign(proc, scene, "Gold")
    assert scene.render_color_of(obj) == PRESETS["Gold"]["color"]


def test_custom_and_remove_still_work(env):
    scene, _sel, _hist, _ctx, proc = env
    obj = _assign(proc, scene, "Custom")
    for value in ("1", "0.3", "1"):
        proc.provide_text(value)
    obj = scene.get(obj.id)
    assert obj.material == {"metallic": 1.0, "roughness": 0.3,
                            "opacity": 1.0}
    proc.run("material")
    proc.click_object(obj.id)
    proc.finish_selection()
    proc.provide_text("Remove")
    assert scene.get(obj.id).material is None
