"""The Library holds every command once, under its family, with a name, a
line on what it does and the shortest word that types it. It opens on what
you hold, and finds a command by its name, a word that types it, or what
it does."""

import pytest

import serpentine3d.commands  # noqa: F401  registers every command
from serpentine3d.commands.base import all_commands
from serpentine3d.ui import capsule_model as cm
from serpentine3d.ui import library_model as lm


def _names(entries):
    return [e.command for e in entries]


def test_every_command_is_in_one_family_once():
    families = lm.families()
    assert [f.title for f in families][:13] == [
        "Curve", "Surface", "Sub-D", "Solid", "Transform", "Boolean", "Edit",
        "Analyse", "Drafting", "Organise", "Select", "View", "File"]
    held = [n for f in families for n in _names(f.entries)]
    assert sorted(held) == sorted(cd.name for cd in all_commands())
    assert len(held) == len(set(held))
    assert all(f.entries for f in families), "no empty family"


def test_each_family_is_in_alphabetical_order_of_its_names():
    for family in lm.families():
        labels = [e.label.lower() for e in family.entries]
        assert labels == sorted(labels), family.title


def test_every_command_says_what_it_does_in_a_line():
    missing = [e.command for e in lm.entries() if not e.summary]
    assert not missing, f"no description yet: {missing}"
    for e in lm.entries():
        assert e.summary.endswith((".", "?", "!")), (e.command, e.summary)
        assert "—" not in e.summary and "–" not in e.summary, (
            e.command, "a dash in the description")


def test_the_word_shown_is_the_shortest_that_types_it():
    by = {e.command: e for e in lm.entries()}
    assert by["booleanunion"].word == "bu"
    assert by["loft"].word == "loft"
    assert by["extrude"].word == "ext"


def test_a_tool_goes_by_its_full_name_among_all_the_others():
    by = {e.command: e for e in lm.entries()}
    assert by["filletedge"].label == "Fillet edges"
    assert by["sweep1"].label == "Sweep 1 rail"
    assert cm.label_for("closecrv", "") == "Close", "beside 2 curves"
    assert by["closecrv"].label == "Close curve", "among everything"


# Every tool in one list, or among a search's other finds, so a name has
# to say what it is on its own. The typed words stay Rhino's.
@pytest.mark.parametrize("command,label", [
    ("top", "Top view"), ("front", "Front view"), ("right", "Right view"),
    ("back", "Back view"), ("left", "Left view"), ("bottom", "Bottom view"),
    ("perspective", "Perspective view"), ("isometric", "Isometric view"),
    ("show", "Show all"),                 # beside Show selected
    ("insert", "Insert block"),
    ("invert", "Invert selection"),
    ("cap", "Cap holes"),
    ("divide", "Divide curve"),
    ("dir", "Show direction"),
    ("dot", "Text dot"),
    ("block", "Make block"),
    ("what", "Object details"),
    ("audit", "Check geometry"),
    ("snap", "All object snaps"),         # beside Object snap
    ("breptomesh", "To mesh"),            # beside To NURBS and To Sub-D
    ("meshtobrep", "Mesh to polysurface"),
    ("dissolve", "Dissolve Sub-D edges"),
    ("removecrease", "Remove Sub-D creases"),
    ("make2d", "Make 2D"),                # as the capsule says it
    ("ai", "AI assistant"),
    ("turntableui", "Turntable with interface"),
])
def test_a_name_says_what_the_tool_is_on_its_own(command, label):
    by = {e.command: e for e in lm.entries()}
    assert by[command].label == label
    cd, = [c for c in all_commands() if c.name == command]
    assert cd.label == label, "the same name in messages and the assistant"


def test_no_two_tools_share_a_name():
    labels = [e.label.lower() for e in lm.entries()]
    twice = sorted({x for x in labels if labels.count(x) > 1})
    assert not twice, twice


def test_no_description_uses_b_rep_jargon():
    assert not [e.command for e in lm.entries()
                if "brep" in (e.summary + e.label).lower().replace("-", "")]


def test_fillet_edges_says_what_it_does():
    by = {e.command: e for e in lm.entries()}
    assert by["filletedge"].summary.startswith("Round ")


# Where a tool is defined is not always where you would look for it.
@pytest.mark.parametrize("command,family", [
    ("selall", "Select"), ("selnone", "Select"),
    ("selclippingplane", "Select"),
    ("blendcrv", "Curve"), ("helix", "Curve"), ("extend", "Curve"),
    ("matchcrv", "Curve"),
    ("booleansplit", "Boolean"),
    ("subdbox", "Sub-D"),
    # what Rhino's Analyze menu holds, out of a View family of 67
    ("distance", "Analyse"), ("angle", "Analyse"), ("radius", "Analyse"),
    ("length", "Analyse"), ("area", "Analyse"), ("volume", "Analyse"),
    ("curvature", "Analyse"), ("curvatureanalysis", "Analyse"),
    ("curvaturegraph", "Analyse"), ("draftanalysis", "Analyse"),
    ("zebra", "Analyse"), ("printcheck", "Analyse"), ("dir", "Analyse"),
    ("audit", "Analyse"), ("what", "Analyse"),
])
def test_a_tool_is_in_the_family_you_would_look_in(command, family):
    by = {e.command: e for e in lm.entries()}
    assert by[command].family == family


@pytest.mark.parametrize("query,first", [
    ("loft", "loft"),
    ("bu", "booleanunion"),
    ("fillet edges", "filletedge"),
    ("Sweep 1", "sweep1"),
])
def test_a_name_or_a_word_comes_first(query, first):
    assert _names(lm.search(query))[0] == first


def test_letters_in_order_still_find_it():
    assert "zoomextents" in _names(lm.search("zmext"))


def test_what_it_does_finds_it_when_the_name_will_not_come():
    found = _names(lm.search("round corner"))
    assert "fillet" in found[:5], found[:5]


def test_nothing_found_is_an_empty_list():
    assert lm.search("qqqqzzzz") == []


def test_an_empty_search_finds_nothing_rather_than_everything():
    assert lm.search("   ") == []


def test_what_you_hold_comes_first_best_first():
    held = cm.Held("curve", 2)
    section = lm.held_section(held)
    assert section.title == "For 2 curves"
    names = _names(section.entries)
    row = [v.command for v in cm.verbs_for(held)]
    assert names[:len(row)] == row, "the capsule's row leads, in its order"
    assert len(names) == len(set(names))
    assert section.note == f"Best first. {len(names)} tools take what " \
                           "you hold."


def test_a_fold_on_the_capsule_is_each_of_its_commands_here():
    names = _names(lm.held_section(cm.Held("solid", 1)).entries)
    for one in ("booleanunion", "booleandifference", "booleanintersection"):
        assert one in names


def test_nothing_held_has_no_section_for_it():
    assert lm.held_section(cm.Held("nothing", 0)) is None


def test_recent_reads_typed_words_and_drops_what_is_not_a_command():
    section = lm.recent_section(["ext", "loft", "garble", "extrude", "l"])
    assert _names(section.entries) == ["extrude", "loft", "line"]


def test_pins_toggle_and_keep_their_order():
    pins = lm.toggle_pin([], "loft")
    pins = lm.toggle_pin(pins, "box")
    assert _names(lm.pinned_section(pins).entries) == ["loft", "box"]
    pins = lm.toggle_pin(pins, "loft")
    assert pins == ["box"]
    assert _names(lm.pinned_section(["box", "nonsense"]).entries) == ["box"]


def test_fuzzy_score_ranking():
    assert lm.fuzzy_score("", "line") == 0
    assert lm.fuzzy_score("xyz", "line") is None
    exact = lm.fuzzy_score("line", "line")
    sub = lm.fuzzy_score("lin", "polyline")
    assert exact is not None and sub is not None
    assert exact > sub
    assert lm.fuzzy_score("ze", "zoomextents") > lm.fuzzy_score("ze", "size")


def test_the_measuring_tools_read_alike_side_by_side():
    by = {e.command: e for e in lm.entries()}
    for command in ("distance", "angle", "radius", "length", "area",
                    "volume", "curvature"):
        assert by[command].summary.startswith("Measure "), (
            command, by[command].summary)
