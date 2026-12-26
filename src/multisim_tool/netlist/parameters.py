# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Circuit parameters: the numbers behind `.param period={1/freq}`."""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Callable, Iterable, Mapping

from .numbers import read_number

_FUNCTIONS: Mapping[str, Callable[..., float]] = {
    "max": max, "min": min, "abs": abs, "sqrt": math.sqrt, "exp": math.exp, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan, "if": lambda test, yes, no: yes if test else no,
}
_ACTIONS: Mapping[type, Callable[[float, float], float]] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: math.pow,
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}
_PIECE = re.compile(r"(?P<number>(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?[a-z]*)|(?P<name>[a-z_]\w*)|\^", re.I)
_GIVEN = re.compile(r"([a-z_]\w*)\s*=\s*(\{[^}]*\}|'[^']*'|\S+)", re.I)


def calculate(text: str, known: Mapping[str, float]) -> float | None:
    """The value of an expression. None if it is not a fixed number, such as one with a voltage in it."""
    try:
        value = _value(ast.parse(_PIECE.sub(_as_python, text).strip(), mode="eval").body, {"pi": math.pi, **known})
    except (SyntaxError, ValueError, TypeError, KeyError, ArithmeticError):
        return None
    return value if math.isfinite(value) else None


def parameters(settings: Iterable[str]) -> dict[str, float]:
    """All parameters with a fixed value, by their name in small letters. They may use each other in any order."""
    waiting = {name.lower(): text.strip("{}'") for line in settings if line.lower().startswith(".param") for name, text in _GIVEN.findall(line)}
    known: dict[str, float] = {}
    while found := {name: value for name, text in waiting.items() if (value := calculate(text, known)) is not None}:
        known |= found
        waiting = {name: text for name, text in waiting.items() if name not in found}
    return known


def _as_python(piece: re.Match[str]) -> str:
    if piece["number"]:
        return repr(read_number(piece["number"]))
    return f"n_{piece['name'].lower()}" if piece["name"] else "**"  # So that `if` and `is` are names like any other.


def _value(node: ast.expr, known: Mapping[str, float]) -> float:
    """Only arithmetic. Anything else is refused, because the text comes from a file."""
    match node:
        case ast.Constant(value=float(number)):
            return number
        case ast.Name(id=name):
            return known[name.removeprefix("n_")]
        case ast.UnaryOp(op=ast.USub(), operand=inner):
            return -_value(inner, known)
        case ast.UnaryOp(op=ast.UAdd(), operand=inner):
            return _value(inner, known)
        case ast.BinOp(left=left, op=action, right=right):
            return _ACTIONS[type(action)](_value(left, known), _value(right, known))
        case ast.Compare(left=left, ops=[action], comparators=[right]):
            return float(_ACTIONS[type(action)](_value(left, known), _value(right, known)))
        case ast.Call(func=ast.Name(id=name), args=given, keywords=[]):
            return _FUNCTIONS[name.removeprefix("n_")](*(_value(each, known) for each in given))
    raise ValueError("not arithmetic")
