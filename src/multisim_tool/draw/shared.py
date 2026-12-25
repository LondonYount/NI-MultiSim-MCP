# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Ground and supply symbols at the side of a logic part.

Its pins lie so close together that a symbol at each of them would cover the next one. Pins on
the same net are joined by one line beside the part, with a single symbol.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import product

from .request import GROUND, Wanted
from .shape import GRID, Box, Point, Shape

Path = tuple[Point, ...]
LINES, SYMBOLS = range(1, 5), range(0, 7)  # Steps from the pins to the line, and from there to the symbol.
UPSIDE_DOWN = 3  # Steps that a supply symbol may go further before it points the other way.
FREE = 5 * GRID  # In front of a pin with a wire.
_HALF = GRID / 2 - 1


def shared_tags(part: Wanted, shape: Shape, rails: Mapping[str, float], tag_type: type) -> tuple[list, set[str]]:
    """The symbols for pins that point left or right, and the pins they serve."""
    found, served = [], set()
    taken: list[Box] = [shape.body, *([shape.text] if shape.text else [])]
    for side in (-1, 1):
        pins = [pin for pin in part.nets if shape.ways[pin] == (side, 0)]
        groups: dict[tuple[int, str], list[str]] = {}
        wired = 0  # A line may not run across a pin with a wire, so the pins behind it get their own symbol.
        for pin in sorted(pins, key=lambda pin: shape.pins[pin][1]):
            if part.nets[pin] in rails:
                groups.setdefault((wired, part.nets[pin]), []).append(pin)
            else:
                wired += 1
        taken += [_room(shape.pins[pin], side, FREE) for pin in pins if part.nets[pin] not in rails]
        waiting = {pin for its in groups.values() for pin in its}
        for (_, net), its in groups.items():
            waiting -= set(its)
            blocked = [*taken, *(_room(shape.pins[pin], side, GRID) for pin in waiting)]
            tag = _best(net, its, shape, side, net == GROUND or rails[net] <= 0, blocked, tag_type)
            found.append(tag)
            served |= set(its)
            taken += [tag.box, *(line_box(a, b) for path in tag.pieces for a, b in zip(path, path[1:]))]
    return found, served


def _room(pin: Point, side: int, far: float) -> Box:
    x, y = pin
    return (min(x, x + side * far), y - _HALF, max(x, x + side * far), y + _HALF)


def line_box(a: Point, b: Point) -> Box:
    return (min(a[0], b[0]) - _HALF, min(a[1], b[1]) - _HALF, max(a[0], b[0]) + _HALF, max(a[1], b[1]) + _HALF)


def _best(net: str, pins: Sequence[str], shape: Shape, side: int, down: bool, blocked: Sequence[Box], tag_type: type):
    """The nearest place where neither the lines nor the symbol touch anything."""
    choices = []
    ways = (True,) if net == GROUND else (down, not down)
    for line, more, last, way in product(LINES, SYMBOLS, (True, False), ways):
        tag = _tag(net, pins, shape, side, way, line, more, last, tag_type)
        needed = [tag.box, *(line_box(a, b) for path in tag.pieces for a, b in zip(path, path[1:]))]
        own = [_room(shape.pins[pin], side, line * GRID) for pin in pins] + [line_box(a, b) for a, b in tag.pieces[len(pins):-1]] if len(pins) > 1 else []
        hits = sum(_meet(tag.box, box) for box in own) + sum(_meet(one, box) for one in needed for box in blocked)
        choices.append((hits, line + more + UPSIDE_DOWN * (way != down), line, last != down, tag))
    return min(choices, key=lambda choice: choice[:4])[4]


def _meet(a: Box, b: Box) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _tag(net: str, pins: Sequence[str], shape: Shape, side: int, down: bool, line: int, more: int, last: bool, tag_type: type):
    """`last` lets the wire to the symbol leave at the lowest pin, otherwise at the highest."""
    spots = [shape.pins[pin] for pin in pins]
    x = spots[0][0] + side * line * GRID
    column = [(x, y) for _, y in spots]
    main = -1 if last else 0
    outer = x + side * more * GRID
    end = (outer, column[main][1] + (GRID if down else -GRID))
    away = _clean([column[main], (outer, column[main][1]), end])
    pieces = [(spot, joint) for spot, joint in zip(spots, column)] + list(zip(column, column[1:])) + [away]
    if len(pins) == 1:
        pieces = [_clean([spots[0], *away])]
    return tag_type(net, pins[main], _clean([spots[main], *away]), down, tuple(pin for pin in pins if pin != pins[main]), tuple(pieces))


def _clean(path: Sequence[Point]) -> Path:
    return tuple(point for i, point in enumerate(path) if i == 0 or point != path[i - 1])
