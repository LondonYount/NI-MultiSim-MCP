# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Parts on a supply share one level at the top, parts on ground another one at the bottom.

Readers find their way fastest when all resistors on the supply start at the same
height. The search then only shifts such a part sideways, or its whole row up and down.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from .block import Block
from .request import GROUND, Wanted

Spot = tuple[int, int]
FEWEST = 2  # One part alone is no row.


class Rows:
    """Which parts stand in the top row and in the bottom row. Empty: every part may stand anywhere."""

    def __init__(self, parts: Sequence[Wanted] = (), options: Sequence[Sequence[Block]] = (),
                 rails: Mapping[str, float] | None = None, free: Collection[str] = ()) -> None:
        self.options: list[Sequence[Block]] = []
        self.members: list[list[int]] = []
        found: dict[bool, list[int]] = {True: [], False: []}
        kept = list(options)
        for index, part in enumerate(parts):
            standing = [block for block in options[index] if stands(block)]
            if standing and part.name not in free:
                kept[index] = standing
                found[is_top(standing[0], rails or {})].append(index)
        if any(len(row) >= FEWEST for row in found.values()):
            self.options = kept
            self.members = [row for row in found.values() if len(row) >= FEWEST]
        self._row = {index: row for row in self.members for index in row}

    def of(self, index: int) -> set[int]:
        return set(self._row.get(index, ()))

    def _level(self, index: int, y: float, choice: int) -> float:
        """The height of the pin at the supply or ground."""
        block = self.options[index][choice]
        return y + block.shape.pins[block.tags[0].pin][1]

    def straighten(self, spots: Sequence[Spot], choices: Sequence[int]) -> list[Spot]:
        """Bring every row to its usual level: the middle one of its parts."""
        found = list(spots)
        for row in self.members:
            levels = sorted(self._level(i, spots[i][1], choices[i]) for i in row)
            level = levels[len(levels) // 2]
            for i in row:
                found[i] = (spots[i][0], round(level - self._level(i, 0, choices[i])))
        return found

    def keep(self, change: Mapping[int, tuple[Spot, int]], spots: Sequence[Spot], choices: Sequence[int]) -> dict[int, tuple[Spot, int]]:
        """The same change, but no part leaves its row. A row moves up or down only as a whole."""
        found = dict(change)
        for row in self.members:
            mine = [i for i in row if i in change]
            if not mine:
                continue
            now = self._level(row[0], spots[row[0]][1], choices[row[0]])
            wanted = {self._level(i, change[i][0][1], change[i][1]) for i in mine}
            level = wanted.pop() if len(mine) == len(row) and len(wanted) == 1 else now
            for i in mine:
                (x, _), choice = change[i]
                found[i] = ((x, round(level - self._level(i, 0, choice))), choice)
        return found


def is_top(block: Block, rails: Mapping[str, float]) -> bool:
    net = block.tags[0].net
    return net != GROUND and rails.get(net, 0.0) > 0


def stands(block: Block) -> bool:
    """A part with two pins right under its supply or above its ground."""
    if len(block.shape.pins) != 2 or len(block.tags) != 1:
        return False
    tag = block.tags[0]
    return block.shape.ways[tag.pin] == (0, 1 if tag.down else -1)
