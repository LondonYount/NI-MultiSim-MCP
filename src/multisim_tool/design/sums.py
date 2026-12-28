# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Formulas that show their own work: `R = 1/(2*pi*f*C)` with the numbers filled in."""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Mapping

SERIES = {
    "E6": (1.0, 1.5, 2.2, 3.3, 4.7, 6.8),
    "E12": (1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2),
    "E24": (1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
            3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1),
}
_PREFIXES = {9: "G", 6: "M", 3: "k", 0: "", -3: "m", -6: "u", -9: "n", -12: "p"}
_ACTIONS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
            ast.Pow: operator.pow, ast.USub: operator.neg}


def parallel(*ohms: float) -> float:
    """Resistors side by side. An open end counts as infinite."""
    return 1 / sum(1 / ohm for ohm in ohms)


_FUNCTIONS = {"sqrt": math.sqrt, "parallel": parallel, "min": min, "max": max, "abs": abs,
              "exp": math.exp, "ln": math.log, "log10": math.log10,
              "atan_deg": lambda ratio: math.degrees(math.atan(ratio)), "tan_deg": lambda angle: math.tan(math.radians(angle))}


def work_out(formula: str, values: Mapping[str, float]) -> float:
    """Calculate a formula written with names, + - * / **, sqrt(), parallel(), exp(), ln() and a few more."""
    return _value(ast.parse(formula, mode="eval").body, {"pi": math.pi, **values})


def _value(node: ast.AST, values: Mapping[str, float]) -> float:
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        return values[node.id]
    if isinstance(node, ast.BinOp):
        return _ACTIONS[type(node.op)](_value(node.left, values), _value(node.right, values))
    if isinstance(node, ast.UnaryOp):
        return _ACTIONS[type(node.op)](_value(node.operand, values))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return _FUNCTIONS[node.func.id](*(_value(argument, values) for argument in node.args))
    raise ValueError("This formula uses something unknown.")


def filled_in(formula: str, values: Mapping[str, float]) -> str:
    """The formula with numbers instead of names."""
    return re.sub(r"[A-Za-z_]\w*", lambda m: engineering(values[m[0]]) if m[0] in values else m[0], formula)


def engineering(value: float, unit: str = "") -> str:
    """4700 -> 4.7k, with three or four digits."""
    if value == 0 or not math.isfinite(value):
        return f"{value:g} {unit}".strip()
    if re.match(r"\w+\^", unit):  # A prefix would be squared with the unit: 1 Mohm^2 is 1e12 ohm^2.
        return f"{value:.4g} {unit}"
    power = min(max(math.floor(math.log10(abs(value)) / 3 + 1e-9) * 3, -12), 9)
    if unit in ("V/V", "%"):
        power = 0
    if unit in ("", "V") and -1 <= math.log10(abs(value)) < 3:
        power = 0
    text = f"{value / 10**power:.4g}"
    return f"{text} {_PREFIXES[power]}{unit}".strip() if unit else f"{text}{_PREFIXES[power]}"


def standard(value: float, series: str = "E24", up: bool = False) -> float:
    """The nearest standard value, by ratio. `up` never goes below the value."""
    around = _neighbours(value, series)
    if up:
        return next(size for size in around if size >= value * (1 - 1e-9))
    return min(around, key=lambda size: abs(math.log(size / value)))


def next_to(value: float, series: str = "E24") -> tuple[float, float]:
    """The standard values just below and just above."""
    around = _neighbours(value, series)
    return (max(size for size in around if size < value * (1 - 1e-6)), min(size for size in around if size > value * (1 + 1e-6)))


def _neighbours(value: float, series: str) -> list[float]:
    if not value > 0:
        raise ValueError("A part value must be above zero.")
    power = math.floor(math.log10(value))
    return [float(f"{step * 10.0**p:.6g}") for p in (power - 1, power, power + 1) for step in SERIES[series]]
