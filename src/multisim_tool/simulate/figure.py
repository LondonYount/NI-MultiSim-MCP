# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Lay out a plot once, so every file format draws the same picture."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..netlist import write_number
from .result import Result

WIDTH, HEIGHT = 800, 420
LEFT, RIGHT, TOP, BOTTOM = 70, 190, 20, 45
COLOURS = ("#1f5fa8", "#c8452d", "#2c8a4b", "#8a5bb5", "#b8860b", "#3a8f9e", "#a83f78", "#5d6770")
MOST_PLOTTED = 2000
UNITS = {"time": "time (s)", "frequency": "frequency (Hz)", "temperature": "temperature (°C)"}


@dataclass(frozen=True)
class Line:
    points: tuple[tuple[float, float], ...]
    colour: str
    width: float = 1.0
    is_dashed: bool = False


@dataclass(frozen=True)
class Label:
    x: float
    y: float
    text: str
    side: str = "start"  # Or "middle" or "end".
    colour: str = "#333333"


def figure(result: Result, columns: Mapping[str, Sequence[float]]) -> list[Line | Label]:
    """`columns` holds the curves without the axis. Phases are left out: they need a scale of their own."""
    if not result.axis:
        raise ValueError("Single values cannot be plotted. Save them as a table instead.")
    lines = {name: values for name, values in columns.items() if not name.endswith("[deg]")}
    is_logarithmic = result.axis == "frequency"
    across = [math.log10(x) for x in result.points] if is_logarithmic else list(result.points)
    seen = [value for values in lines.values() for value in values if math.isfinite(value)]
    if not seen:
        raise ValueError("There is nothing to plot.")
    up = _ticks(min(seen), max(seen))
    side = _decade_ticks(across) if is_logarithmic else _ticks(min(across), max(across))
    x_from, x_to = min(across), max(across)
    y_from, y_to = min(up[0], min(seen)), max(up[-1], max(seen))

    def x(value: float) -> float:
        return LEFT + (value - x_from) / (x_to - x_from or 1) * (WIDTH - LEFT - RIGHT)

    def y(value: float) -> float:
        return HEIGHT - BOTTOM - (value - y_from) / (y_to - y_from or 1) * (HEIGHT - TOP - BOTTOM)

    out: list[Line | Label] = []
    for tick in up:
        out.append(Line(((LEFT, y(tick)), (WIDTH - RIGHT, y(tick))), "#dddddd"))
        out.append(Label(LEFT - 8, y(tick) + 4, write_number(tick, 4), "end"))
    for tick in side:
        if x_from <= tick <= x_to:
            out.append(Line(((x(tick), TOP), (x(tick), HEIGHT - BOTTOM)), "#eeeeee"))
            out.append(Label(x(tick), HEIGHT - BOTTOM + 18, write_number(10**tick if is_logarithmic else tick, 4), "middle"))
    out.append(Label((LEFT + WIDTH - RIGHT) / 2, HEIGHT - 8, UNITS.get(result.axis, result.axis), "middle"))
    for number, (name, values) in enumerate(lines.items()):
        colour, is_dashed = COLOURS[number % len(COLOURS)], number >= len(COLOURS)
        for stretch in _unbroken(values, _picked(values)):
            out.append(Line(tuple((x(across[i]), y(values[i])) for i in stretch), colour, 1.8, is_dashed))
        out.append(Label(WIDTH - RIGHT + 10, TOP + 14 + 18 * number, name, "start", colour))
    return out


def _unbroken(values: Sequence[float], picked: Sequence[int]) -> list[list[int]]:
    """A missing value leaves a gap in the curve."""
    stretches: list[list[int]] = [[]]
    for i in picked:
        if math.isfinite(values[i]):
            stretches[-1].append(i)
        elif stretches[-1]:
            stretches.append([])
    return [stretch for stretch in stretches if len(stretch) > 1]


def _picked(values: Sequence[float]) -> list[int]:
    """Thin out long traces, but keep the lowest and highest sample of each stretch."""
    size = math.ceil(len(values) / (MOST_PLOTTED / 2))
    if size <= 2:
        return list(range(len(values)))
    kept = {0, len(values) - 1}
    for begin in range(0, len(values), size):
        stretch = range(begin, min(begin + size, len(values)))
        kept |= {min(stretch, key=values.__getitem__), max(stretch, key=values.__getitem__)}
    return sorted(kept)


def _ticks(low: float, high: float) -> list[float]:
    if high - low <= 1e-9 * max(abs(low), abs(high), 1e-15):
        margin = abs(high) * 0.1 or 1.0
        low, high = low - margin, high + margin
    rough = (high - low) / 5
    size = 10 ** math.floor(math.log10(rough))
    step = next(size * n for n in (1, 2, 5, 10) if size * n >= rough)
    return [n * step for n in range(math.floor(low / step), math.ceil(high / step) + 1)]


def _decade_ticks(across: Sequence[float]) -> list[float]:
    return [float(n) for n in range(math.ceil(across[0] - 1e-9), math.floor(across[-1] + 1e-9) + 1)]
