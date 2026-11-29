"""Session-sticky command options and radial parameter=value parsing."""

from __future__ import annotations

import re

from ..utils.units import parse_length

_SESSION_OPTIONS: dict[str, dict[str, str]] = {}
# One-shot per-invocation flags (like Move/Copy Vertical) always open on
# their safe default rather than sticking across commands.
_EPHEMERAL_OPTIONS = {("move", "Vertical"), ("copy", "Vertical")}


def get_sticky(command_name: str, option_name: str, default: str) -> str:
    """Return the last-used option value for `command_name` in this session."""
    if not command_name:
        return default
    return _SESSION_OPTIONS.get(command_name.lower(), {}).get(
        option_name, default)


def set_sticky(command_name: str, option_name: str, value: str) -> None:
    """Remember an option value for `command_name` for the rest of the session."""
    if not command_name or (command_name.lower(), option_name) in _EPHEMERAL_OPTIONS:
        return
    _SESSION_OPTIONS.setdefault(command_name.lower(), {})[option_name] = str(
        value)


def command_defaults(command_name: str) -> dict[str, str]:
    """Copy of sticky options recorded for `command_name`."""
    if not command_name:
        return {}
    return dict(_SESSION_OPTIONS.get(command_name.lower(), {}))


def reset_session_options() -> None:
    """Clear all session-sticky command options (used between tests)."""
    _SESSION_OPTIONS.clear()


def parse_radial_assignment(req, text: str, units: str = "mm",
                            per: float = 1.0) -> tuple[str, float] | None:
    """Parse 'Diameter=20', 'd=20', 'Radius=15', or 'r=2cm+5mm' on radial PointReqs.

    Returns (mode, world_radius) where mode is 'Diameter' or 'Radius', or None.
    """
    extras = getattr(req, "extra_options", ()) or ()
    if not ("Diameter" in extras or "Radius" in extras):
        return None
    if "=" not in text:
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
    # Strip trailing non-numeric safety handled by parse_length; convert to radius
    radius = (val * per / 2.0) if mode == "Diameter" else (val * per)
    return mode, radius


def format_number_option(value: str, units: str, *, integer: bool = False) -> str | None:
    """Normalize a numeric or length option string for display on an option chip."""
    from ..utils.math_expr import eval_number_expr

    raw = value.strip()
    if integer:
        num = eval_number_expr(raw)
        if num is None or abs(num - round(num)) > 1e-9:
            return None
        return str(int(round(num)))

    num = eval_number_expr(raw)
    if num is not None:
        return f"{num:g}"
    length = parse_length(raw, units)
    if length is None:
        return None
    # Keep explicit unit expressions readable or normalize to clean float
    return f"{length:g}" if re.search(r"[+\-*/()]", raw) else raw
