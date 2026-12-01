"""Safe arithmetic and mixed-unit expression evaluation for CAD inputs."""

from __future__ import annotations

import ast
import math
import operator
import re
import warnings
from fractions import Fraction

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_CONSTANTS = {"pi": math.pi}

_UNIT_PAT = r"(?:mm|cm|m|in|ft|\")"
_FTIN_TERM = re.compile(
    r"(?<![\w.])(?P<ft>\d+(?:\.\d+)?)\s*'\s*-?\s*"
    r"(?:(?P<inch>\d+(?:\.\d+)?)\s*(?:(?P<num>\d+)/(?P<den>\d+)\s*)?\"?)?"
    r"(?![a-zA-Z_])"
)
_MIXED_INCH_TERM = re.compile(
    r"(?<![\w.])(?P<inch>\d+(?:\.\d+)?)\s+(?P<num>\d+)/(?P<den>\d+)"
    r"\s*(?:\"|in)(?![a-zA-Z_])",
    re.IGNORECASE,
)
_FRAC_UNIT_TERM = re.compile(
    rf"(?<![\w.])(?P<num>\d+(?:\.\d+)?)\s*/\s*(?P<den>\d+(?:\.\d+)?)"
    rf"\s*(?P<unit>{_UNIT_PAT})(?![a-zA-Z_])",
    re.IGNORECASE,
)
_NUM_UNIT_TERM = re.compile(
    r"(?<![\w.])(?P<val>\d+(?:\.\d+)?|\.\d+)\s*"
    r"(?P<unit>mm|cm|m|in|ft|\"|')(?![a-zA-Z_])",
    re.IGNORECASE,
)
_UNIT_ALIASES = {'"': "in", "'": "ft"}


def _eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
            and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.Name):
        key = node.id.lower()
        if key in _CONSTANTS:
            return _CONSTANTS[key]
        raise ValueError(f"Unknown name: {node.id}")
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_ast(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_ast(node.left)
        right = _eval_ast(node.right)
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id.lower() == "sqrt" and len(node.args) == 1 \
            and not node.keywords:
        arg = _eval_ast(node.args[0])
        if arg < 0:
            raise ValueError("sqrt of negative number")
        return math.sqrt(arg)
    raise ValueError("Unsupported expression")


def eval_number_expr(text: str) -> float | None:
    """Safely evaluate a numeric expression (+, -, *, /, (), pi, sqrt)."""
    text = str(text).strip()
    if not text:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(text, mode="eval")
        val = float(_eval_ast(tree))
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError,
            # too deep for the parser or the walk: a pasted wall of
            # terms is not a number, and must not take the prompt down
            RecursionError, MemoryError):
        return None
    if not math.isfinite(val):
        return None
    return val


def eval_length_expr(text: str, doc_units: str = "mm",
                     convert_fn=None) -> float | None:
    """Safely evaluate a length expression with optional mixed unit terms."""
    text = str(text).strip()
    if not text:
        return None
    if convert_fn is None:
        from .units import convert as convert_fn

    def _conv(value: float, unit: str) -> str:
        norm = _UNIT_ALIASES.get(unit.lower(), unit.lower())
        return f"({convert_fn(value, norm, doc_units)!r})"

    def _sub_ftin(m: re.Match) -> str:
        feet = float(m.group("ft"))
        inches = float(m.group("inch") or 0.0)
        if m.group("num"):
            den = int(m.group("den"))
            if den == 0:
                raise ZeroDivisionError
            inches += float(Fraction(int(m.group("num")), den))
        return _conv(feet * 12.0 + inches, "in")

    def _sub_mixed_in(m: re.Match) -> str:
        den = int(m.group("den"))
        if den == 0:
            raise ZeroDivisionError
        inches = float(m.group("inch")) + float(
            Fraction(int(m.group("num")), den))
        return _conv(inches, "in")

    def _sub_frac_unit(m: re.Match) -> str:
        den = float(m.group("den"))
        if den == 0:
            raise ZeroDivisionError
        return _conv(float(m.group("num")) / den, m.group("unit"))

    def _sub_num_unit(m: re.Match) -> str:
        return _conv(float(m.group("val")), m.group("unit"))

    try:
        expr = _FTIN_TERM.sub(_sub_ftin, text)
        expr = _MIXED_INCH_TERM.sub(_sub_mixed_in, expr)
        expr = _FRAC_UNIT_TERM.sub(_sub_frac_unit, expr)
        expr = _NUM_UNIT_TERM.sub(_sub_num_unit, expr)
    except (ValueError, ZeroDivisionError):
        return None
    return eval_number_expr(expr)
