# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""A part as the layout sees it: its shape plus the ground and supply symbols at its pins."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from math import ceil

from ..parts.template import Template, Turn, UPRIGHT
from ..parts.logic import LOOKERS, is_logic
from .request import GROUND, Wanted
from .shape import GRID, LINE_HEIGHT, Box, Point, Shape, shape_of, text_width
from .shared import shared_tags

TURNS: dict[str, tuple[Turn, ...]] = {
    "any": ((1, 0, 0, 1), (0, 1, -1, 0), (-1, 0, 0, -1), (0, -1, 1, 0)),
    "mirror": ((1, 0, 0, 1), (-1, 0, 0, 1), (1, 0, 0, -1), (-1, 0, 0, -1)),
    "upright": ((1, 0, 0, 1), (-1, 0, 0, -1)),
    "fixed": (UPRIGHT,),
}
_TWO_ENDS = {"resistor", "capacitor", "polarized capacitor", "inductor", "diode", "zener", "led", "switch"}
_IN_THE_PATH = {"resistor", "capacitor", "polarized capacitor", "inductor"}
WRONG_WAY = 90.0  # Higher voltage at the bottom.
SIDEWAYS = 80.0  # A ground or supply symbol that has to turn a corner.
BACKWARDS = 250.0  # One that points against the rule: ground down, plus up.
UNUSUAL = 14.0
STANDING = 40.0  # A part in the path of the signal belongs flat in its wire.
WALLED_IN = 400.0  # The text lies in front of a pin, so no wire can leave it.
COVERED = 120.0  # The text lies on one of the part's own wires or symbols.
STUB = GRID
SYMBOL_HALF = 9.0  # Of a ground symbol.
CLEAR = 3  # A little more than the space the router keeps around text.


@dataclass(frozen=True)
class Tag:
    """A ground or supply symbol at a pin."""

    net: str
    pin: str
    path: tuple[Point, ...]
    down: bool
    others: tuple[str, ...] = ()  # More pins with the same symbol,
    pieces: tuple[tuple[Point, ...], ...] = ()  # and then all wires, in pieces that meet at their ends.

    @property
    def wires(self) -> tuple[tuple[Point, ...], ...]:
        return self.pieces or (self.path,)

    @property
    def spot(self) -> Point:
        return self.path[-1]

    @property
    def box(self) -> Box:
        x, y = self.spot
        if self.net == GROUND:
            return (x - SYMBOL_HALF, y, x + SYMBOL_HALF, y + 12)
        half = max(9.0, text_width(self.net) / 2)
        return (x - half, y, x + half, y + 10 + LINE_HEIGHT) if self.down else (x - half, y - 10 - LINE_HEIGHT, x + half, y)


@dataclass(frozen=True)
class Block:
    """One way to draw a part. Positions count from the corner of its pins."""

    shape: Shape
    tags: tuple[Tag, ...]
    pins: tuple[tuple[str, str, Point, Point], ...]  # Net, pin, spot, way out: only pins that need a wire.
    box: Box
    cost: float


def blocks_of(part: Wanted, template: Template, label: str, rails: Mapping[str, float], volts: Mapping[str, float],
              turn: Turn | None = None) -> list[Block]:
    """Every sensible way to draw the part. With `turn`, only that one."""
    found = []
    seen = set()
    for turn in (turn,) if turn else TURNS[_turns(part)]:
        for side in ("right", "left", "above", "below", "upper right", "upper left", "lower right", "lower left"):
            shape = shape_of(template, label, turn, side)
            if side not in _sides(part, shape) or (key := (tuple(sorted(shape.pins.items())), side)) in seen:
                continue
            seen.add(key)
            shared, served = shared_tags(part, shape, rails, Tag) if is_logic(part.kind) else ([], set())
            tags = (*shared, *(_tag(net, pin, shape, rails) for pin, net in part.nets.items() if net in rails and pin not in served))
            pins = tuple((net, pin, shape.pins[pin], shape.ways[pin]) for pin, net in part.nets.items() if net not in rails)
            boxes = [shape.body, *(tag.box for tag in tags), *([shape.text] if shape.text else [])]
            boxes += [(x, y, x, y) for x, y in shape.pins.values()]
            cost = _cost(part, shape, tags, rails, volts) + COVERED * (_covered(shape, tags) + clashes(tags)) + WALLED_IN * _walled_in(shape, pins)
            found.append(Block(shape, tags, pins, around(boxes), cost))
    return found


def _covered(shape: Shape, tags: tuple[Tag, ...]) -> int:
    if shape.text is None:
        return 0
    lines = [(shape.pins[pin], (shape.pins[pin][0] - 2 * GRID * dx, shape.pins[pin][1] - 2 * GRID * dy))
             for pin, (dx, dy) in shape.ways.items()]
    lines += [line for tag in tags for path in tag.wires for line in zip(path, path[1:])]
    boxes = [tag.box for tag in tags]
    edge = CLEAR if len(shape.pins) > 3 else 0  # Such parts have free sides, so the text need not touch a wire.
    boxes += [(min(a[0], b[0]) - edge, min(a[1], b[1]) - edge, max(a[0], b[0]) + edge, max(a[1], b[1]) + edge) for a, b in lines]
    return sum(overlaps(shape.text, box) for box in boxes)


def clashes(tags: Sequence[Tag]) -> int:
    """How many ground and supply symbols of one part stand on each other."""
    return sum(overlaps(one.box, other.box) for one, other in combinations(tags, 2))


def _walled_in(shape: Shape, pins: Iterable[tuple[str, str, Point, Point]]) -> int:
    if shape.text is None:
        return 0
    exits = [(x + GRID * dx, y + GRID * dy) for _, _, (x, y), (dx, dy) in pins]
    return sum(overlaps(shape.text, (x - CLEAR, y - CLEAR, x + CLEAR, y + CLEAR)) for x, y in exits)


def overlaps(first: Box, second: Box) -> bool:
    return first[0] < second[2] and first[2] > second[0] and first[1] < second[3] and first[3] > second[1]


def around(boxes: Iterable[Box]) -> Box:
    boxes = list(boxes)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _turns(part: Wanted) -> str:
    if is_logic(part.kind) or part.kind in LOOKERS:
        return "fixed"  # Inputs on the left, and text that reads normally.
    if part.kind in _TWO_ENDS:
        return "any"
    if part.kind.endswith(("voltage", "current")) and len(part.nets) == 2:
        return "upright"
    return "mirror"


def _sides(part: Wanted, shape: Shape) -> tuple[str, ...]:
    if len(shape.pins) == 2:
        return ("right", "left") if shape.upright else ("above", "below")
    if part.kind.startswith("op-amp"):
        return ("upper right", "lower right") if shape.turn[0] > 0 else ("upper left", "lower left")
    left_pins = sum(way == (-1, 0) for way in shape.ways.values())
    right_pins = sum(way == (1, 0) for way in shape.ways.values())
    if left_pins and right_pins:
        return ("above", "below", "upper left", "upper right", "lower left", "lower right")
    return ("right",) if left_pins else ("left",)


def _tag(net: str, pin: str, shape: Shape, rails: Mapping[str, float]) -> Tag:
    (x, y), (dx, dy) = shape.pins[pin], shape.ways[pin]
    down = net == GROUND or (dy > 0 if dy else rails[net] <= 0)  # A supply symbol follows its pin.
    sign = 1 if down else -1
    path = [(x, y)]
    if dy != sign:  # Go out first, so the symbol does not land on the part.
        path.append((x + (dx or 1) * STUB, y) if dy == 0 else (x, y + dy * STUB))
        if dy:
            away = -1 if shape.text and shape.text[0] >= x else 1  # The text needs the other side.
            path.append((x + _past(shape, x, away) * away * STUB, y + dy * STUB))
    last = path[-1]
    path.append((last[0], last[1] + sign * STUB))
    return Tag(net, pin, tuple(path), down)


def _past(shape: Shape, x: float, away: int) -> int:
    """Steps to the side until a ground symbol stands clear of a wide part, such as a battery. Beside a pin it needs two."""
    left, _, right, _ = shape.body
    edge = right - x if away > 0 else x - left
    return 2 if len(shape.pins) > 2 else max(2, ceil((edge + SYMBOL_HALF + CLEAR) / STUB))


def _cost(part: Wanted, shape: Shape, tags: tuple[Tag, ...], rails: Mapping[str, float],
          volts: Mapping[str, float]) -> float:
    is_source = part.kind.endswith(("voltage", "current"))
    cost = 0.0
    for tag in tags:
        if tag.pieces:
            continue  # The inputs of a chip are at its side.
        way = shape.ways[tag.pin][1]
        belongs_down = tag.net == GROUND or rails[tag.net] <= 0
        if way == 0:
            cost += SIDEWAYS
        elif part.kind.startswith("op-amp"):
            cost += UNUSUAL * ((way > 0) != belongs_down)  # Upside down is usual where two op-amps face each other.
        elif (way > 0) != belongs_down and not (is_source and tag.net != GROUND):
            cost += BACKWARDS
    if part.kind.startswith("op-amp"):
        return cost + (0 if shape.turn[0] > 0 else 2 * UNUSUAL) + 2 * shape.side.startswith("lower")
    ends = [pin for pin, way in shape.ways.items() if way[1] and pin in part.nets]
    if len(ends) >= 2:
        top = min(ends, key=lambda pin: shape.pins[pin][1])
        bottom = max(ends, key=lambda pin: shape.pins[pin][1])
        high, low = volts.get(part.nets[top], 0.0), volts.get(part.nets[bottom], 0.0)
        if high < low - 1e-3:
            cost += WRONG_WAY
        if part.kind in _IN_THE_PATH and not tags:
            cost += STANDING
    if is_source and shape.turn != UPRIGHT:
        cost += UNUSUAL
    if shape.side == "left" and len(shape.pins) == 2 or shape.side == "below":
        cost += 2
    return cost
