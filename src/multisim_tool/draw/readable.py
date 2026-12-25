# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Count what makes a correct drawing slow to read.

`check.untidy` finds real faults, such as covered text. This counts the habits
that every schematic follows: signal from left to right, supplies above and
ground below, matched transistors side by side, wires short and straight.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .arrange import Placed, find_pairs
from .flow import find_feedback, find_flow
from .request import Wanted
from .rows import is_top, stands
from .route import Routes
from .shape import GRID

SLACK = 2 * GRID  # A shift this small does not disturb anyone.
WEIGHTS = {"against_the_signal": 25.0, "lying_down": 25.0, "uneven_pairs": 30.0, "not_beside_its_amplifier": 60.0, "out_of_row": 4.0,
           "long_way_round": 100.0}
ROUND, FAR_ROUND = 2.2, 240.0  # How many times longer than needed, and how much longer. Feedback over an op-amp is shorter.


def habits(parts: Sequence[Wanted], placed: Sequence[Placed], routes: Routes, rails: Mapping[str, float]) -> dict[str, list[str]]:
    """The parts that break each rule."""
    middle = [where.x + (where.block.box[0] + where.block.box[2]) / 2 for where in placed]
    return {
        "against_the_signal": [f"{parts[b].name} is left of {parts[a].name}" for a, b in find_flow(parts, rails).before if middle[b] < middle[a] - SLACK],
        "lying_down": [part.name for part, where in zip(parts, placed) if lies_down(where)],
        "uneven_pairs": [f"{parts[a].name} and {parts[b].name}" for a, b in find_pairs(parts, rails) if abs(placed[a].y - placed[b].y) > GRID],
        "not_beside_its_amplifier": [parts[part].name for part, amplifier in find_feedback(parts) if not _beside(placed[part], placed[amplifier])],
        "out_of_row": [parts[index].name for index in out_of_row(placed, rails)],
        "crossings": ["crossing"] * routes.crossings,
        "short_steps": ["step"] * routes.steps,
        "long_way_round": long_way_round(placed, routes),
    }


def long_way_round(placed: Sequence[Placed], routes: Routes) -> list[str]:
    """Nets whose wires go around other parts instead of straight to their pins."""
    pins: dict[str, list[tuple[float, float]]] = {}
    for where in placed:
        for net, _, (x, y), _ in where.block.pins:
            pins.setdefault(net, []).append((where.x + x, where.y + y))
    found = []
    for net, paths in routes.paths.items():
        if len(pins.get(net, ())) < 2:
            continue
        length = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for path in paths for a, b in zip(path, path[1:]))
        across, down = zip(*pins[net])
        least = max(across) - min(across) + max(down) - min(down)
        if length > ROUND * least and length - least > FAR_ROUND:
            found.append(net)
    return found


def out_of_row(placed: Sequence[Placed], rails: Mapping[str, float]) -> list[int]:
    """Parts on a supply, or on ground, that stand on another level than most of the others."""
    levels: dict[bool, dict[int, float]] = {True: {}, False: {}}
    for index, where in enumerate(placed):
        if stands(where.block) and where.block.pins:
            tag = where.block.tags[0]
            levels[is_top(where.block, rails)][index] = where.y + where.block.shape.pins[tag.pin][1]
    found = []
    for row in levels.values():
        usual = max(row.values(), key=lambda level: (list(row.values()).count(level), level), default=0.0)
        found += [index for index, level in row.items() if abs(level - usual) > GRID / 2]
    return found


def _beside(part: Placed, amplifier: Placed) -> bool:
    """Above or below the op-amp, not before or behind it."""
    left, _, right, _ = amplifier.block.shape.body
    middle = part.x + (part.block.shape.body[0] + part.block.shape.body[2]) / 2
    return amplifier.x + left <= middle <= amplifier.x + right


def lies_down(where: Placed) -> bool:
    """A part with two pins beside its ground or supply symbol instead of above or below it."""
    shape = where.block.shape
    return len(shape.pins) == 2 and any(shape.ways[tag.pin][1] == 0 for tag in where.block.tags)


def price(found: Mapping[str, Sequence[str]]) -> float:
    """Crossings and short steps are part of the price of the wires already."""
    return sum(weight * len(found[name]) for name, weight in WEIGHTS.items())
