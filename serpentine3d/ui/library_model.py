"""What the Library holds, and how it finds things, without any Qt.

Every command, once, under its family, with a name, a line on what it does
and the shortest word that types it. Above the families: what can take
what you hold (best first, the capsule's row leading), what you ran
lately and what you pinned. A search looks at names and typed words
first, then at what commands do, so "round corner" finds Fillet when the
word will not come.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..commands.base import all_commands, resolve
from . import capsule_model as cm

# Where a command is defined says what kind of thing it is.
_FAMILY_OF = {
    "curves": "Curve",
    "surfaces": "Surface", "surfaces2": "Surface",
    "solids": "Solid", "solids_edit": "Solid",
    "subd": "Sub-D",
    "transform": "Transform", "deform_cmds": "Transform",
    "boolean": "Boolean",
    "edit": "Edit",
    "drafting": "Drafting",
    "organize": "Organise",
    "select": "Select",
    "view": "View", "camera_cmds": "View", "capture": "View",
    "help_cmd": "View",
    "file": "File",
}
# A tool defined with others of another kind: where you would look for it.
_FAMILY_OVERRIDES = {
    "selall": "Select", "selnone": "Select", "selclippingplane": "Select",
    "blendcrv": "Curve", "helix": "Curve", "extend": "Curve",
    "matchcrv": "Curve",
    "booleansplit": "Boolean",
}
# Measuring and checking, as Rhino's Analyze menu gathers them: defined
# among the views, edits and transforms, and looked for together.
_FAMILY_OVERRIDES.update(dict.fromkeys((
    "distance", "angle", "radius", "length", "area", "volume", "curvature",
    "curvatureanalysis", "curvaturegraph", "draftanalysis", "zebra",
    "printcheck", "dir", "audit", "what"), "Analyse"))
FAMILIES = ("Curve", "Surface", "Sub-D", "Solid", "Transform", "Boolean",
            "Edit", "Analyse", "Drafting", "Organise", "Select", "View",
            "File")
OTHER = "Other"          # a plugin's commands, defined anywhere else


@dataclass(frozen=True)
class Entry:
    """One command as the Library shows it."""
    command: str
    label: str
    word: str            # the shortest thing to type for it
    family: str
    summary: str         # a line on what it does
    aliases: tuple = ()


@dataclass(frozen=True)
class Section:
    key: str             # "held", "recent", "pinned", or a family's title
    title: str
    entries: tuple
    note: str = ""


def _summary(doc: str | None) -> str:
    """The first sentence of a docstring, on one line."""
    text = " ".join((doc or "").split())
    # "(#132)" says where it came from, which is nothing to someone choosing
    text = re.sub(r"\s*\(#\d+(?:,\s*#\d+)*\)", "", text)
    if not text:
        return ""
    m = re.search(r"[.!?](\s|$)", text)
    return text[:m.end()].strip() if m else text + "."


def _label(cd, top: dict) -> str:
    """The command's own name, when it gives one; else the capsule's, else
    its typed name. The capsule may say just "Close" beside "2 curves",
    but among every tool there is, it is Close curve."""
    if cd.label and cd.label != cd.name.capitalize():
        return cd.label
    return top.get(cd.name) or cd.label or cd.name.capitalize()


def entries() -> list[Entry]:
    """Every command, by name."""
    top = {v.command: v.label for v in cm.all_verbs() + cm.all_makers()
           if v.command}
    out = []
    for cd in all_commands():
        module = cd.fn.__module__.rsplit(".", 1)[-1]
        words = [cd.name, *(a.lower() for a in cd.aliases)]
        out.append(Entry(
            command=cd.name, label=_label(cd, top),
            word=min(words, key=len),
            family=_FAMILY_OVERRIDES.get(cd.name)
            or _FAMILY_OF.get(module, OTHER),
            summary=_summary(cd.fn.__doc__), aliases=tuple(cd.aliases)))
    return sorted(out, key=lambda e: e.command)


def _by_label(found) -> tuple:
    return tuple(sorted(found, key=lambda e: e.label.lower()))


def families() -> list[Section]:
    """A section per family, in a fixed order, each in order of name."""
    every = entries()
    order = FAMILIES + (OTHER,)
    out = []
    for title in order:
        found = [e for e in every if e.family == title]
        if found:
            out.append(Section(title, title, _by_label(found)))
    return out


def _lookup() -> dict[str, Entry]:
    return {e.command: e for e in entries()}


def _resolved(names, by: dict) -> tuple:
    """`names` (typed words or command names) as entries, once each, in
    order, leaving out anything that is not a command."""
    out, seen = [], set()
    for name in names:
        cd = resolve(str(name).strip().lower()) if name else None
        if cd is None or cd.name in seen or cd.name not in by:
            continue
        seen.add(cd.name)
        out.append(by[cd.name])
    return tuple(out)


def held_section(held: cm.Held) -> Section | None:
    """Everything that can take what you hold, best first: the capsule's
    row in its order, then the rest family by family."""
    if held.kind == "nothing":
        return None
    names = []
    for verb in cm.verbs_for(held):
        names += [c.command for c in verb.children] or [verb.command]
    for _family, verbs in cm.more_for(held):
        for verb in verbs:
            names += [c.command for c in verb.children] or [verb.command]
    found = _resolved(names, _lookup())
    return Section("held", f"For {held.label}", found,
                   f"Best first. {len(found)} tools take what you hold.")


def recent_section(typed: list[str]) -> Section:
    """What you ran lately, newest first, from the words you typed."""
    return Section("recent", "Recent", _resolved(typed, _lookup()))


def pinned_section(pins: list[str]) -> Section:
    return Section("pinned", "Pinned", _resolved(pins, _lookup()))


def toggle_pin(pins: list[str], command: str) -> list[str]:
    """`pins` with `command` taken off if it was on, added last if not."""
    return ([p for p in pins if p != command] if command in pins
            else [*pins, command])


def fuzzy_score(query: str, text: str) -> int | None:
    """Subsequence match score (higher is better); None if no match."""
    q = query.lower()
    t = text.lower()
    if not q:
        return 0
    score, ti, streak = 0, 0, 0
    for ch in q:
        i = t.find(ch, ti)
        if i < 0:
            return None
        if i == ti:                       # consecutive
            streak += 1
            score += 3 + streak
        else:
            streak = 0
            score += 1
        if i == 0 or t[i - 1] in " _-":   # word start
            score += 4
        ti = i + 1
    score -= len(t) // 8                  # mild bias toward short names
    return score


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _score(entry: Entry, query: str) -> int | None:
    """How well `entry` answers `query`; None if it does not."""
    q = query.lower()
    typed = [entry.command, *(a.lower() for a in entry.aliases)]
    label = entry.label.lower()
    if q in typed or q == label:
        return 10_000 - len(entry.command)
    if any(t.startswith(q) for t in typed) or label.startswith(q):
        return 5_000 - len(entry.command)
    tokens = _words(q)
    if not tokens:
        return None
    # every word a word of the name begins with: "fillet edg"
    named = _words(entry.label)
    if all(any(w.startswith(t) for w in named) for t in tokens):
        return 3_000 - len(entry.label)
    best = max((s for s in (fuzzy_score(q.replace(" ", ""), t)
                            for t in typed) if s is not None), default=None)
    if best is not None and best >= 2 * len(q.replace(" ", "")):
        return 1_000 + best
    # what it does: every word the start of a word in the description
    told = _words(entry.summary) + named
    if all(any(w.startswith(t) for w in told) for t in tokens):
        return 500 - len(entry.summary) // 10
    if best is not None:
        return best
    return None


def search(query: str) -> list[Entry]:
    """Commands answering `query`, best first; nothing for an empty one."""
    query = " ".join(query.split())
    if not query:
        return []
    scored = []
    for entry in entries():
        s = _score(entry, query)
        if s is not None:
            scored.append((-s, entry.label.lower(), entry))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [entry for _s, _l, entry in scored]
