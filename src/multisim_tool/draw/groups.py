# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Circuits on one sheet that no wire joins, and the named connectors between them.

Each circuit is laid out alone, and then they stand side by side at the same height.
A named connector such as `Ix` replaces the wire between two of them.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace

from ..parts.template import UPRIGHT
from .arrange import Placed
from .block import Block, Tag, around
from .request import Wanted
from .shape import GRID, Box, Shape, text_width

APART = 8 * GRID  # Between two circuits.
LINES_APART = 5 * GRID
CONNECTOR = "connector"
SIGNAL = ("ac ", "pulse ", "clock ", "triangle ", "piecewise ", "digital clock")
_MARK = "\x1d"  # Between a net and the circuit it belongs to.
_DOWN = (1, 0, 0, -1)
_SIDEWAYS = (0, 1, -1, 0)
NAME_HALF = 6.0  # So that a wire fits between the names at two pins of a chip.
NAME_AT = 13  # Where the name of a sideways connector starts, counted from its pin.
TURNED_UP = 30.0  # The name of an output stands at the end of a straight wire.


@dataclass(frozen=True)
class Link:
    """One symbol of a named connector on the sheet."""

    net: str
    placed: Placed

    @property
    def down(self) -> bool:
        return self.placed.block.shape.turn == _DOWN

    @property
    def sideways(self) -> bool:
        return self.placed.block.shape.turn == _SIDEWAYS


def own_net(net: str) -> str:
    """The net as the user knows it."""
    return net.partition(_MARK)[0]


def is_linked(net: str) -> bool:
    return _MARK in net


def split(parts: Sequence[Wanted], rails: Collection[str], connectors: Collection[str] = (),
          ends: Collection[str] = ()) -> tuple[list[list[int]], list[Wanted], list[Wanted]]:
    """The separate circuits, the parts with a net of their own on each side of a connector, and the connectors as parts.

    A connector that joins parts of the same circuit stays a wire. The connectors count on after the last part.
    `ends` are nets with a single pin, such as the output of a gate. Each ends in a connector with its name.
    """
    asked = {net.lower() for net in connectors}
    links = {net for part in parts for net in part.nets.values() if net.lower() in asked and net not in rails}
    while True:
        group = _with_loads(parts, joined(parts, {*rails, *links}), links)
        useless = {net for net in links if len({group[i] for i, part in enumerate(parts) if net in part.nets.values()}) < 2}
        if not useless:
            break
        links -= useless
    links |= set(ends)
    order = sorted(set(group), key=lambda g: (not any(parts[i].kind.startswith(SIGNAL) for i in range(len(parts)) if group[i] == g), _first_name(parts, group, g)))
    place = {g: number for number, g in enumerate(order)}
    local = [replace(part, nets={pin: f"{net}{_MARK}{place[group[i]]}" if net in links else net for pin, net in part.nets.items()}) for i, part in enumerate(parts)]
    marks = [Wanted(f"connector {net} {place[g]}", CONNECTOR, {"1": f"{net}{_MARK}{place[g]}"})
             for net in sorted(links) for g in order if any(net in parts[i].nets.values() for i in range(len(parts)) if group[i] == g)]
    groups = [[i for i in range(len(parts)) if group[i] == g] for g in order]
    for number, mark in enumerate(marks):
        groups[int(mark.nets["1"].partition(_MARK)[2])].append(len(parts) + number)
    return groups, local, marks


def _with_loads(parts: Sequence[Wanted], group: Sequence[int], links: Collection[str]) -> list[int]:
    """Loads and coupling parts at a connector stay with the circuit that has the signal, or else with the first one."""
    found = list(group)
    for one in sorted(set(group)):
        mine = [i for i in range(len(parts)) if group[i] == one]
        if any(len(parts[i].nets) > 2 or parts[i].kind.endswith(("voltage", "current")) for i in mine):
            continue
        shared = {net for i in mine for net in parts[i].nets.values()} & set(links)
        near = {group[i] for i, part in enumerate(parts) if shared & set(part.nets.values())} - {one}
        if near:
            home = min(near, key=lambda g: (not any(parts[i].kind.startswith(SIGNAL) for i in range(len(parts)) if group[i] == g), g))
            found = [home if g == one else g for g in found]
    return found


def joined(parts: Sequence[Wanted], cut: Collection[str]) -> list[int]:
    """The circuit each part belongs to, if the nets in `cut` join nothing."""
    group = list(range(len(parts)))
    for net in sorted({net for part in parts for net in part.nets.values()} - set(cut)):
        old = {group[i] for i, part in enumerate(parts) if net in part.nets.values()}
        group = [min(old) if g in old else g for g in group]
    return group


def _first_name(parts: Sequence[Wanted], group: Sequence[int], one: int) -> tuple[int, int]:
    """Circuits follow the numbers of their transistors, or else the order of the parts."""
    mine = [parts[i] for i in range(len(parts)) if group[i] == one]
    numbers = [int(found[0]) for part in mine if len(part.nets) > 2 and (found := re.search(r"\d+", part.name))]
    return min(numbers, default=10_000), one


def link_blocks(mark: Wanted, is_end: bool = False) -> list[Block]:
    """A connector points up, or down where it closes the lower end of a circuit. At an output it points to the right."""
    net = mark.nets["1"]
    found = []
    if is_end:
        box = (0.0, -NAME_HALF, NAME_AT + text_width(own_net(net)), NAME_HALF)
        found.append(Block(Shape({"1": (0, 0)}, {"1": (-1, 0)}, box, None, _SIDEWAYS, "", 0, 0), (), ((net, "1", (0, 0), (-1, 0)),), box, 0.0))
    for down in (False, True):
        box = Tag(own_net(net), "1", ((0, 0),), down).box
        way = (0, -1) if down else (0, 1)
        shape = Shape({"1": (0, 0)}, {"1": way}, box, None, _DOWN if down else UPRIGHT, "", 0, 0)
        found.append(Block(shape, (), ((net, "1", (0, 0), way),), box, TURNED_UP * is_end))
    return found


def side_by_side(circuits: Sequence[Sequence[Placed]], widest: float) -> list[list[Placed]]:
    """All circuits in lines, each line at the same height. Equal circuits get equal room."""
    areas = [area_of(circuit) for circuit in circuits]
    found, x, y, high = [], 0.0, 0.0, 0.0
    for circuit, (left, top, right, bottom) in zip(circuits, areas):
        if x and x + right - left > widest:
            x, y, high = 0.0, y + high + LINES_APART, 0.0
        dx, dy = _snap(x - left), _snap(y - top)
        found.append([Placed(p.block, p.x + dx, p.y + dy) for p in circuit])
        x, high = x + right - left + APART, max(high, bottom - top)
    return found


def area_of(placed: Sequence[Placed]) -> Box:
    return around([(p.block.box[0] + p.x, p.block.box[1] + p.y, p.block.box[2] + p.x, p.block.box[3] + p.y) for p in placed])


def _snap(value: float) -> int:
    return round(value / GRID) * GRID


__all__ = ["CONNECTOR", "Link", "NAME_AT", "area_of", "is_linked", "joined", "link_blocks", "own_net", "side_by_side", "split"]
