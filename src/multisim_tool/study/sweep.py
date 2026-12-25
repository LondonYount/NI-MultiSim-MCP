# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Repeat a simulation while one thing changes: the value of a part, or the temperature."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from ..netlist import Circuit, read_number, write_number
from ..simulate import Result

TEMPERATURE = "temperature"
MOST_STEPS = 60
_LEVEL = {"V", "I"}


def steps(start: float, stop: float, count: int, even_ratio: bool = False) -> list[float]:
    """`even_ratio` spaces the values by a factor, which suits resistors and frequencies."""
    if not 2 <= count <= MOST_STEPS:
        raise ValueError(f"A sweep takes 2 to {MOST_STEPS} steps.")
    if even_ratio:
        if start * stop <= 0:
            raise ValueError("Steps with an even ratio need a start and a stop above zero.")
        return [start * (stop / start) ** (i / (count - 1)) for i in range(count)]
    return [start + (stop - start) * i / (count - 1) for i in range(count)]


def with_value(circuit: Circuit, name: str, value: float) -> Circuit:
    """The same circuit with another resistance, capacitance, inductance or DC level."""
    try:
        part = circuit.part(name)
    except KeyError:
        raise KeyError(f"There is no part '{name}'. Parts: {', '.join(circuit.on_sheet(p.name) for p in circuit.parts)}.") from None
    if part.kind in _LEVEL:
        if not _is_plain_dc(part.value):
            raise ValueError(f"{part.name} is not a plain DC source, so its level cannot be swept.")
        text = f"dc {value!r}"
    elif part.kind in "RCL":
        if value <= 0:
            raise ValueError(f"The value of {part.name} must stay above zero.")
        text = repr(value)
    else:
        raise ValueError(f"{part.name} has no single value to sweep. Choose a resistor, capacitor, inductor or DC source, or 'temperature'.")
    return replace(circuit, parts=tuple(replace(p, value=text) if p is part else p for p in circuit.parts))


def _is_plain_dc(text: str) -> bool:
    words = text.lower().split()
    if "ac" in words and words[words.index("ac") + 1:]:
        if any(word not in {"0", "0.0"} for word in words[words.index("ac") + 1:]):
            return False
        words = words[: words.index("ac")]
    try:
        return len([read_number(word) for word in words if word != "dc"]) == 1
    except ValueError:
        return False


def table(name: str, values: Sequence[float], measure: Callable[[float], Mapping[str, float | None]]) -> Result:
    """One row of single numbers for every value."""
    rows = [measure(value) for value in values]
    keys = [key for key in dict.fromkeys(key for row in rows for key in row) if any(row.get(key) is not None for row in rows)]
    return Result(f"Sweep of {name}", name, tuple(values), {key: [math.nan if row.get(key) is None else float(row[key]) for row in rows] for key in keys})


def curves(name: str, values: Sequence[float], run: Callable[[float], Result], nets: Sequence[str]) -> Result:
    """One curve per value, all on the same axis."""
    results = [run(value) for value in values]
    axis = min(results, key=lambda result: len(result.points))
    traces = {}
    for value, result in zip(values, results):
        for net in nets:
            traces[f"{net} at {name}={write_number(value, 4)}"] = _on(axis.points, result, net)
    return Result(axis.plot, axis.axis, axis.points, traces)


def _on(points: Sequence[float], result: Result, net: str) -> list:
    """Read a curve at other points. Transients choose their own time steps, so they rarely match."""
    trace, own = result[net], result.points
    if list(own) == list(points):
        return list(trace)
    found, i = [], 0
    for point in points:
        while i < len(own) - 2 and own[i + 1] < point:
            i += 1
        span = own[i + 1] - own[i]
        share = min(max((point - own[i]) / span, 0.0), 1.0) if span else 0.0
        found.append(trace[i] + (trace[i + 1] - trace[i]) * share)
    return found


__all__ = ["TEMPERATURE", "curves", "steps", "table", "with_value"]
