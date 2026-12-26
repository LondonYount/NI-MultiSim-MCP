# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Check a drawing: is it the right circuit, and can it be read?"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from ..simulate.export import report_rows
from .arrange import Placed
from .block import clashes, overlaps
from .request import GROUND, Wanted, is_open
from .route import Routes
from .shape import Box, Point

Pin = tuple[str, str]
CLEAR = 2.0  # Text this close to a part looks as if it touches it.


def connections(report: str) -> dict[Pin, str]:
    """Which net each pin is on, from Multisim's own netlist report."""
    return {(part.lower(), pin.lower()): net for net, part, pin in report_rows(report)}


def wrong_connections(parts: Sequence[Wanted], report: str) -> list[str]:
    """Every pin that Multisim does not see on the net it was meant for."""
    found = connections(report)
    names: dict[str, set[str]] = defaultdict(set)
    problems = []
    for part in parts:
        for pin, net in part.nets.items():
            if is_open(net):
                continue
            seen = found.get((part.name.lower(), pin.lower()))
            if seen is None:
                problems.append(f"{part.name} pin {pin} is not connected. It belongs to net {net}.")
            elif net == GROUND and seen != GROUND:
                problems.append(f"{part.name} pin {pin} is on net {seen} instead of ground.")
            else:
                names[net].add(seen)
    for net, seen in names.items():
        if len(seen) > 1:
            problems.append(f"Net {net} is split into {', '.join(sorted(seen))}.")
    owners: dict[str, set[str]] = defaultdict(set)
    for net, seen in names.items():
        for name in seen:
            owners[name].add(net)
    problems += [f"Nets {' and '.join(sorted(nets))} are joined." for nets in owners.values() if len(nets) > 1]
    return problems


def untidy(parts: Sequence[Wanted], placed: Sequence[Placed], routes: Routes, page: tuple[float, float]) -> list[str]:
    """What makes the drawing hard to read. An empty list means it is clean."""
    problems = []
    outlines = [[_at(box, where) for box in (where.block.shape.body, *(t.box for t in where.block.tags))] for where in placed]
    texts = [_at(where.block.shape.text, where) if where.block.shape.text else None for where in placed]
    for a, first in enumerate(parts):
        for b, second in enumerate(parts):
            text = texts[a]
            if text and a != b and any(overlaps(_wider(text), box) for box in outlines[b]):
                problems.append(f"The text of {first.name} touches {second.name}.")
            if a < b:
                if text and texts[b] and overlaps(text, texts[b]):
                    problems.append(f"The texts of {first.name} and {second.name} touch.")
                if any(overlaps(one, other) for one in outlines[a] for other in outlines[b]):
                    problems.append(f"{first.name} and {second.name} touch.")
        if texts[a] and any(overlaps(texts[a], box) for box in outlines[a][1:]):
            problems.append(f"The text of {first.name} touches its own ground or supply symbol.")
        if clashes(placed[a].block.tags):
            problems.append(f"The ground and supply symbols of {first.name} touch each other.")
    for net, paths in routes.paths.items():
        for line in (_line(*ends) for path in paths for ends in zip(path, path[1:])):
            for name, text in zip((part.name for part in parts), texts):
                if text and overlaps(line, text):
                    problems.append(f"A wire of net {net} runs through the text of {name}.")
    right = max(_at(where.block.box, where)[2] for where in placed)
    bottom = max(_at(where.block.box, where)[3] for where in placed)
    if right > page[0] or bottom > page[1]:
        problems.append("The drawing is larger than the largest sheet. Split the circuit into parts.")
    return problems


def _wider(box: Box) -> Box:
    return (box[0] - CLEAR, box[1] - CLEAR, box[2] + CLEAR, box[3] + CLEAR)


def _line(a: Point, b: Point) -> Box:
    return (min(a[0], b[0]) - 1, min(a[1], b[1]) - 1, max(a[0], b[0]) + 1, max(a[1], b[1]) + 1)


def _at(box: Box, placed: Placed) -> Box:
    return (box[0] + placed.x, box[1] + placed.y, box[2] + placed.x, box[3] + placed.y)
