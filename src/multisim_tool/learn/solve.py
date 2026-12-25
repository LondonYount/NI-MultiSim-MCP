# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Solve the equations of a topic for whatever is unknown, and show the steps."""

from __future__ import annotations

import ast
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ..design.sums import engineering, filled_in, work_out
from .topic import Equation, Topic

AGREES = 0.02  # Rounded numbers of a user may differ this much.
SMALLEST, LARGEST, SCAN = -15, 12, 540  # Powers of ten, and places to look for an answer.


@dataclass
class Solution:
    values: dict[str, float]
    steps: list[dict[str, str]] = field(default_factory=list)
    assumed: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


def names_in(formula: str) -> list[str]:
    tree = ast.parse(formula, mode="eval")
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    return list(dict.fromkeys(node.id for node in ast.walk(tree)
                              if isinstance(node, ast.Name) and id(node) not in called and node.id != "pi"))


def sides(equation: Equation) -> tuple[str, str]:
    left, right = equation.text.split("=", 1)
    return left.strip(), right.strip()


def solve(topic: Topic, given: Mapping[str, float]) -> Solution:
    """Use what is given first, and usual values only where the equations need them."""
    found = Solution(dict(given))
    _go_through(topic, found)
    for name, symbol in topic.symbols.items():
        if symbol.usual is None or name in found.values:
            continue
        if any(name in _all_names(equation) and len(_unknown(equation, found.values)) <= 2 for equation in topic.equations) or _is_tested(topic, name):
            found.values[name] = symbol.usual
            found.assumed.append(f"{name} = {engineering(symbol.usual, symbol.unit)} ({symbol.meaning})")
            _go_through(topic, found)
    _compare(topic, found)
    return found


def missing(topic: Topic, wanted: str, known: Mapping[str, float]) -> list[list[str]]:
    """What else would have to be known, one list for each equation with the wanted value."""
    return [rest for equation in topic.equations if wanted in _all_names(equation)
            and (rest := [name for name in _unknown(equation, known) if name != wanted])]


def _all_names(equation: Equation) -> list[str]:
    left, right = sides(equation)
    return [left, *names_in(right)]


def _unknown(equation: Equation, known: Mapping[str, float]) -> list[str]:
    return [name for name in dict.fromkeys(_all_names(equation)) if name not in known]


def _is_tested(topic: Topic, name: str) -> bool:
    return any(name in names_in(f"({test.left})+({test.right})") for test in topic.tests)


def _go_through(topic: Topic, found: Solution) -> None:
    again = True
    while again:
        again = False
        for equation in topic.equations:
            unknown = _unknown(equation, found.values)
            if len(unknown) == 1 and _one(topic, equation, unknown[0], found):
                again = True


def _one(topic: Topic, equation: Equation, name: str, found: Solution) -> bool:
    left, right = sides(equation)
    formula = right if name == left else rearranged(left, right, name)
    try:
        value = work_out(formula, found.values) if formula else _search(left, right, name, found.values)
    except (ValueError, ZeroDivisionError, OverflowError):
        return False
    if value is None or isinstance(value, complex) or not math.isfinite(value):
        return False
    symbol = topic.symbols[name]
    numbers = f"{filled_in(formula, found.values)} = " if formula else ""
    step = {"find": f"{name}: {symbol.meaning}", "equation": equation.text, "numbers": f"{numbers}{engineering(value, symbol.unit)}"}
    if formula and formula != right:
        step["rearranged"] = f"{name} = {formula}"
    if equation.says:
        step["why"] = equation.says
    found.values[name] = value
    found.steps.append(step)
    return True


def _compare(topic: Topic, found: Solution) -> None:
    for equation in topic.equations:
        left, right = sides(equation)
        if _unknown(equation, found.values):
            continue
        try:
            value = work_out(right, found.values)
        except (ValueError, ZeroDivisionError, OverflowError):
            continue
        mine, unit = found.values[left], topic.symbols[left].unit
        if abs(value - mine) > AGREES * max(abs(value), abs(mine)):
            found.conflicts.append(f"{equation.text} gives {engineering(value, unit)}, but {left} is {engineering(mine, unit)}.")


def rearranged(left: str, right: str, name: str) -> str:
    """Move everything but the wanted name to the other side. Empty when the name occurs twice."""
    if names_used(right, name) != 1:
        return ""
    node, rest = ast.parse(right, mode="eval").body, ast.Name(left)
    while not (isinstance(node, ast.Name) and node.id == name):
        turned = _peel(node, rest, name)
        if turned is None:
            return ""
        node, rest = turned
    return ast.unparse(rest)


def names_used(formula: str, name: str) -> int:
    return sum(isinstance(node, ast.Name) and node.id == name for node in ast.walk(ast.parse(formula, mode="eval")))


def _has(node: ast.AST, name: str) -> bool:
    return any(isinstance(each, ast.Name) and each.id == name for each in ast.walk(node))


def _peel(node: ast.AST, rest: ast.expr, name: str) -> tuple[ast.expr, ast.expr] | None:
    """Undo the outermost step of the formula."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return node.operand, ast.UnaryOp(ast.USub(), rest)
    if isinstance(node, ast.Call):
        return _peel_call(node, rest, name)
    if not isinstance(node, ast.BinOp):
        return None
    a, b, at_left = node.left, node.right, _has(node.left, name)
    inside, other = (a, b) if at_left else (b, a)
    match node.op:
        case ast.Add():
            return inside, ast.BinOp(rest, ast.Sub(), other)
        case ast.Sub():
            return inside, ast.BinOp(rest, ast.Add(), b) if at_left else ast.BinOp(a, ast.Sub(), rest)
        case ast.Mult():
            return inside, ast.BinOp(rest, ast.Div(), other)
        case ast.Div():
            return inside, ast.BinOp(rest, ast.Mult(), b) if at_left else ast.BinOp(a, ast.Div(), rest)
        case ast.Pow() if at_left:
            if isinstance(b, ast.Constant) and b.value == 2:
                return inside, _call("sqrt", rest)
            return inside, ast.BinOp(rest, ast.Pow(), ast.BinOp(ast.Constant(1), ast.Div(), b))
        case ast.Pow():
            return inside, ast.BinOp(_call("ln", rest), ast.Div(), _call("ln", a))
    return None


def _peel_call(node: ast.Call, rest: ast.expr, name: str) -> tuple[ast.expr, ast.expr] | None:
    function, inside = node.func.id, next(each for each in node.args if _has(each, name))
    if function == "sqrt":
        return inside, ast.BinOp(rest, ast.Pow(), ast.Constant(2))
    if function in (turn := {"exp": "ln", "ln": "exp", "atan_deg": "tan_deg", "tan_deg": "atan_deg"}):
        return inside, _call(turn[function], rest)
    if function == "log10":
        return inside, ast.BinOp(ast.Constant(10), ast.Pow(), rest)
    if function == "parallel":
        one = ast.Constant(1)
        for other in (each for each in node.args if each is not inside):
            rest = ast.BinOp(one, ast.Div(), ast.BinOp(ast.BinOp(one, ast.Div(), rest), ast.Sub(), ast.BinOp(one, ast.Div(), other)))
        return inside, rest
    return None


def _call(name: str, value: ast.expr) -> ast.Call:
    return ast.Call(ast.Name(name), [value], [])


def _search(left: str, right: str, name: str, known: Mapping[str, float]) -> float | None:
    """The only positive answer of an equation that cannot be rearranged. None when there are more, or none."""
    def off(power: float) -> float:
        return work_out(right, {**known, name: 10**power}) - known[left]

    places: Sequence[float] = [SMALLEST + (LARGEST - SMALLEST) * i / SCAN for i in range(SCAN + 1)]
    heights = [_or_nan(off, place) for place in places]
    turns = [i for i in range(SCAN) if heights[i] * heights[i + 1] < 0]
    if len(turns) != 1:
        return None
    low, high, start = places[turns[0]], places[turns[0] + 1], heights[turns[0]]
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (middle, high) if off(middle) * start > 0 else (low, middle)
    return 10 ** ((low + high) / 2)


def _or_nan(function, place: float) -> float:
    try:
        return function(place)
    except (ValueError, ZeroDivisionError, OverflowError):
        return math.nan
