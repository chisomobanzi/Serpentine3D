"""Looks an object can wear: the presets the `material` command offers, and
what any material means to Cycles.

A material is a plain dict on the object (``SceneObject.material``). Every
display reads ``metallic``, ``roughness`` and ``opacity``; ``color`` is read
by the rendered modes only (``Scene.render_color_of``), and a material
without one renders in the object's own colour. Raytraced mode reads four
more keys the GL views have no use for: ``transmission`` (light passes
through, as through glass or a gem), ``ior`` (how far it bends on the way),
``dispersion`` (how far it splits into colours: 20 over the Abbe number, the
way Blender's Principled BSDF and OpenPBR count it) and ``coat`` (a clear
layer on top, as a glaze). ``preset`` names the preset a material came from.

Colours are linear RGB, as Cycles takes them. A metal's is its measured
reflectance head-on; a gem's is the tint light picks up passing through, so
the channels it lets through stay high and the depth of colour comes from
the bounces inside the stone.
"""
from __future__ import annotations


def _preset(name, metallic, roughness, opacity=1.0, color=None,
            transmission=0.0, ior=1.5, dispersion=0.0, coat=0.0) -> dict:
    mat = {"metallic": metallic, "roughness": roughness, "opacity": opacity,
           "transmission": transmission, "ior": ior,
           "dispersion": dispersion, "coat": coat, "preset": name}
    if color is not None:
        mat["color"] = color
    return mat


# The GL views cannot bend light, so a gem shows there as see-through.
_GEM_OPACITY = 0.35

PRESETS: dict[str, dict] = {m["preset"]: m for m in (
    # the four the command always offered, as they were; no colour, so
    # they take the object's own
    _preset("Matte", 0.0, 0.9),
    _preset("Plastic", 0.0, 0.35),
    _preset("Metal", 1.0, 0.25),
    _preset("Glass", 0.0, 0.05, opacity=0.35, transmission=1.0, ior=1.5),
    # polished metals
    _preset("Gold", 1.0, 0.15, color=(1.0, 0.766, 0.336)),
    _preset("Rose gold", 1.0, 0.15, color=(0.98, 0.66, 0.56)),
    # rhodium-plated, as most white gold is sold: a bright, faintly warm grey
    _preset("White gold", 1.0, 0.12, color=(0.86, 0.83, 0.77)),
    _preset("Platinum", 1.0, 0.15, color=(0.672, 0.637, 0.585)),
    _preset("Silver", 1.0, 0.12, color=(0.972, 0.960, 0.915)),
    _preset("Copper", 1.0, 0.2, color=(0.955, 0.638, 0.538)),
    # gems. Diamond's own dispersion (Abbe number 55) would be 0.36; a little
    # less keeps the colour noise of a live view down.
    _preset("Diamond", 0.0, 0.0, opacity=_GEM_OPACITY, color=(1.0, 1.0, 1.0),
            transmission=1.0, ior=2.42, dispersion=0.2),
    _preset("Sapphire", 0.0, 0.0, opacity=_GEM_OPACITY,
            color=(0.25, 0.4, 1.0), transmission=1.0, ior=1.77),
    _preset("Ruby", 0.0, 0.0, opacity=_GEM_OPACITY,
            color=(1.0, 0.15, 0.2), transmission=1.0, ior=1.77),
    _preset("Emerald", 0.0, 0.0, opacity=_GEM_OPACITY,
            color=(0.15, 0.85, 0.4), transmission=1.0, ior=1.58),
    # glazed: a plastic-like body under a clear coat, in the object's colour
    _preset("Ceramic", 0.0, 0.3, coat=1.0),
)}


def cycles_material(material: dict | None, color) -> dict:
    """The keyword arguments for the Cycles binding's ``add_material`` (and
    ``set_material``) that render ``material`` in ``color``, the object's
    render colour (``Scene.render_color_of``).

    Any material will do, including one saved before the Cycles keys: one
    below full opacity that says nothing of transmission is glass, as
    raytraced mode always rendered it.
    """
    m = material or {}
    see_through = float(m.get("opacity", 1.0)) < 0.999
    transmission = float(m.get("transmission", 1.0 if see_through else 0.0))
    return {
        "color": tuple(float(c) for c in color),
        # what light passes through renders as glass, never as metal
        "metallic": 0.0 if transmission > 0.0 else float(m.get("metallic",
                                                                0.0)),
        "roughness": float(m.get("roughness", 0.5)),
        "transmission": transmission,
        "ior": float(m.get("ior", 1.5)),
        "dispersion": float(m.get("dispersion", 0.0)),
        "coat": float(m.get("coat", 0.0)),
    }
