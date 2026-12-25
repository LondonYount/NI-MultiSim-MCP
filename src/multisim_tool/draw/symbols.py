# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Ground symbols of transistors stand on one level with those of the parts beside them."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace

from .arrange import Placed
from .block import Block, Tag, around, overlaps
from .request import GROUND
from .route import Routes
from .rows import is_top, stands
from .shape import GRID, Box, pin_lines

SPACE = 4  # Between a longer wire and anything else.


def level_symbols(placed: Sequence[Placed], group: Collection[int], routes: Routes, rails: Mapping[str, float]) -> list[Placed]:
    """Lengthen the wires to the ground and supply symbols of one circuit until these reach the level of its rows."""
    rows = [placed[i] for i in group if stands(placed[i].block)]
    levels = {top: [where.y + where.block.tags[0].spot[1] for where in rows if is_top(where.block, rails) == top] for top in (True, False)}
    found = list(placed)
    wires = [_line(*ends) for paths in routes.paths.values() for path in paths for ends in zip(path, path[1:])]
    for index in group:
        for number, tag in enumerate(placed[index].block.tags):
            is_supply = tag.net != GROUND and rails.get(tag.net, 0.0) > 0
            if not levels[is_supply] or tag.down == is_supply or len(tag.path) != 2:
                continue
            level = min(levels[True]) if is_supply else max(levels[False])
            longer = _reaching(tag, level - placed[index].y)
            if longer and _is_free(longer, tag, index, number, found, wires):
                found[index] = replace(found[index], block=_with_tag(found[index].block, number, longer))
    return found


def _reaching(tag: Tag, level: float) -> Tag | None:
    """The same symbol at this height, if that is further from the part."""
    x, y = tag.spot
    if (level - y) * (1 if tag.down else -1) < GRID / 2:
        return None
    return replace(tag, path=(tag.path[0], (x, level)))


def _is_free(longer: Tag, tag: Tag, index: int, number: int, placed: Sequence[Placed], wires: Sequence[Box]) -> bool:
    where = placed[index]
    path = _line(tag.spot, longer.spot)
    needed = [_at(box, where) for box in (path, longer.box)]
    taken = [*wires]
    for other, its in enumerate(placed):
        shape = its.block.shape
        taken += [_at((x - SPACE, y - SPACE, x + SPACE, y + SPACE), its) for cells in pin_lines(shape).values() for x, y in cells] if other != index else []
        taken += [_at(box, its) for box in (shape.body, shape.text) if box]
        for i, one in enumerate(its.block.tags):
            if (other, i) != (index, number):
                taken += [_at(box, its) for box in (one.box, *(_line(*ends) for ends in zip(one.path, one.path[1:])))]
    return not any(overlaps(mine, box) for mine in needed for box in taken)


def _with_tag(block: Block, number: int, tag: Tag) -> Block:
    tags = tuple(tag if i == number else one for i, one in enumerate(block.tags))
    return replace(block, tags=tags, box=around([block.box, tag.box]))


def _line(first: tuple[float, float], last: tuple[float, float]) -> Box:
    """A wire with a little space around it."""
    (x1, y1), (x2, y2) = first, last
    return (min(x1, x2) - SPACE, min(y1, y2) - SPACE, max(x1, x2) + SPACE, max(y1, y2) + SPACE)


def _at(box: Box, where: Placed) -> Box:
    return (box[0] + where.x, box[1] + where.y, box[2] + where.x, box[3] + where.y)
