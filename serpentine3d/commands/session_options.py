"""Session-sticky command options and radial parameter=value parsing.

A command's options open on the values they had when it last ran, for as
long as the window, or the scripting Document, runs. So do the numbers its
prompts were given: fillet at 2.5 once and the next fillet offers 2.5.
Both are kept on the command context, never in the module: one Document's
choices are not another's, so a script asking for radius 10 gets radius 10
whatever was clicked in another window or run in another Document before it.
"""

from __future__ import annotations

import re

from ..utils.math_expr import eval_number_expr
from ..utils.units import parse_length


def _store(ctx) -> dict | None:
    return getattr(ctx, "sticky_options", None)


def get_sticky(ctx, command_name: str, option_name: str,
               default: str) -> str:
    """The value `option_name` had when `command_name` last ran here."""
    store = _store(ctx)
    if store is None or not command_name:
        return default
    return store.get(command_name.lower(), {}).get(option_name, default)


def set_sticky(ctx, command_name: str, option_name: str, value: str) -> None:
    """Remember an option's value for `command_name`'s next run here."""
    store = _store(ctx)
    if store is None or not command_name:
        return
    store.setdefault(command_name.lower(), {})[option_name] = str(value)


def command_defaults(ctx, command_name: str) -> dict[str, str]:
    """A copy of the options `command_name` opens on here."""
    store = _store(ctx)
    if store is None or not command_name:
        return {}
    return dict(store.get(command_name.lower(), {}))


def _question(command_name: str, prompt: str) -> tuple[str, str]:
    return command_name.lower(), " ".join(prompt.split()).lower()


def recall_value(ctx, command_name: str, prompt: str, offered):
    """The answer `prompt` was given when `command_name` last asked it
    here, None if it never was, or was asked with another default since.

    A default that changed is the command knowing something new (the
    size of what is held, a sheet's scale), so the old answer gives way.
    """
    store = getattr(ctx, "remembered_values", None)
    if store is None or not command_name:
        return None
    last = store.get(_question(command_name, prompt))
    if last is None or last[0] != offered:
        return None
    return last[1]


def remember_value(ctx, command_name: str, prompt: str, offered,
                   answer) -> None:
    """Keep `answer` for the next time `prompt` is asked with `offered`."""
    store = getattr(ctx, "remembered_values", None)
    if store is None or not command_name:
        return
    store[_question(command_name, prompt)] = (offered, answer)


def parse_radial_assignment(req, text: str, units: str = "mm",
                            per: float = 1.0) -> tuple[str, float] | None:
    """Read 'Diameter=20', 'd=20', 'Radius=15' or 'r=2cm+5mm' typed at a
    radius prompt, as (mode, world radius); None for anything else.

    Only a prompt that asks for a radius takes them: another prompt can
    offer Diameter as something else (Ellipse's center, to draw from an
    axis) and asks for a point there.
    """
    if not getattr(req, "radial", False) or "=" not in text:
        return None
    lhs, _, rhs = text.partition("=")
    key = lhs.strip().removeprefix("_").lower()
    if not key:
        return None
    matches = [mode for mode in ("Diameter", "Radius")
               if mode.lower().startswith(key)]
    if len(matches) != 1:
        return None
    mode = matches[0]
    val = parse_length(rhs.strip(), units)
    if val is None or val <= 0:
        return None
    radius = (val * per / 2.0) if mode == "Diameter" else (val * per)
    return mode, radius


def format_number_option(value: str, units: str, *,
                         integer: bool = False) -> str | None:
    """Normalize a numeric or length option string for its chip."""
    raw = value.strip()
    num = eval_number_expr(raw)
    if integer:
        if num is None or abs(num - round(num)) > 1e-9:
            return None
        return str(int(round(num)))
    if num is not None:
        return f"{num:g}"
    length = parse_length(raw, units)
    if length is None:
        return None
    # an expression shows as what it comes to; a plain length as typed
    return f"{length:g}" if re.search(r"[+\-*/()]", raw) else raw
