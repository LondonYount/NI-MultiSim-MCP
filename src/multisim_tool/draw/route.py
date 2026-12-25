# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Find a path for every wire, around the parts and their text."""

from __future__ import annotations

import heapq
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations

from .shape import GRID, Box, Point

Cell = tuple[int, int]
Edge = tuple[Cell, Cell]

BEND = 11.0
CROSSING = 7.0  # Less than a corner: wires that cross without a dot are easy to read.
STEP = 30.0
NEAR, NEAR_CELLS = 20.0, 4  # Two junctions almost in line look like a slip.
BESIDE = 1.5  # Running right next to another net's wire.
MARGIN = 6  # Free cells around the drawing.
PASSES = 3
_WAYS = ((1, 0), (0, 1), (-1, 0), (0, -1))


class RouteError(ValueError):
    """There is no room for a wire."""


@dataclass(frozen=True)
class Routes:
    paths: Mapping[str, list[list[Point]]]
    crossings: int
    bends: int
    steps: int  # Sideways steps so short that they look like a mistake.
    length: float
    near: int = 0  # Pairs of junctions of one net that are almost in line.

    @property
    def cost(self) -> float:
        return self.length / GRID + BEND * self.bends + CROSSING * self.crossings + STEP * self.steps + NEAR * self.near


def route(nets: Mapping[str, Sequence[tuple[Point, Point]]], obstacles: Sequence[Box],
          reserved: Mapping[Point, str]) -> Routes:
    """`nets` lists the pins to join, each with the direction its wire leaves. `reserved` cells belong to one net only."""
    return _Router(nets, obstacles, reserved).run()


class _Router:
    def __init__(self, nets, obstacles, reserved) -> None:
        self.pins = {net: list(dict.fromkeys(_cell(spot) for spot, _ in pins)) for net, pins in nets.items()}
        # A wire leaves a pin straight ahead, and only one wire touches a pin.
        self.exits = {_cell(spot): (int(way[0]), int(way[1])) for pins in nets.values() for spot, way in pins}
        self.owner = {_cell(p): net for p, net in reserved.items()}
        self.blocked = {cell for box in obstacles for cell in _inside(box)}
        spots = [c for cells in self.pins.values() for c in cells] + list(self.blocked)
        self.low = (min(x for x, _ in spots) - MARGIN, min(y for _, y in spots) - MARGIN)
        self.high = (max(x for x, _ in spots) + MARGIN, max(y for _, y in spots) + MARGIN)
        self.trees: dict[str, set[Edge]] = {}
        self.uses: dict[Cell, dict[str, set[Cell]]] = defaultdict(dict)  # Cell -> net -> neighbours joined there.

    def run(self) -> Routes:
        order = self._place_all(sorted(self.pins, key=lambda n: (_spread(self.pins[n]), n)))
        for _ in range(PASSES):
            changed = False
            for net in order:
                old = self.trees[net]
                self._take(net)
                before, new = self._price(net, old), self._tree(net) or old
                better = self._price(net, new) < before - 1e-9
                self._put(net, new if better else old)
                changed |= better
            if not changed:
                break
        paths = {net: _paths(tree, set(self.pins[net])) for net, tree in self.trees.items()}
        crossings = sum(len(users) > 1 for users in self.uses.values())
        bends = sum(len(path) - 2 for found in paths.values() for path in found)
        length = sum(len(tree) for tree in self.trees.values()) * GRID
        steps = sum(_short_steps(path) for found in paths.values() for path in found)
        near = sum(_near_junctions(tree) for tree in self.trees.values())
        return Routes(paths, crossings, bends, steps, length, near)

    def _place_all(self, order: list[str]) -> list[str]:
        """Place every net. One that finds no room goes first in the next try, before others wall it in."""
        been_first: set[str] = set()
        while True:
            for net in order:
                tree = self._tree(net)
                if tree is None:
                    break
                self._put(net, tree)
            else:
                return order
            if net in been_first:
                raise RouteError(f"There is no room for the wires of net {net}.")
            been_first.add(net)
            order = [net, *(other for other in order if other != net)]
            self.trees, self.uses = {}, defaultdict(dict)

    def _put(self, net: str, tree: set[Edge]) -> None:
        self.trees[net] = tree
        for a, b in tree:
            self.uses[a].setdefault(net, set()).add(b)
            self.uses[b].setdefault(net, set()).add(a)

    def _take(self, net: str) -> None:
        for cell in {cell for edge in self.trees.pop(net) for cell in edge}:
            self.uses[cell].pop(net, None)

    def _tree(self, net: str) -> set[Edge] | None:
        """Grow the net from each of its pins in turn and keep the best. None if there is no room.

        Branches at the corners of a wire come second, so they are only taken where they are cheaper.
        """
        pins = self.pins[net]
        ways = (False, True) if len(pins) > 2 else (False,)
        found = [tree for at_corners in ways for start in pins[:5] if (tree := self._grow(net, start, at_corners)) is not None]
        return min(found, key=lambda tree: (self._price(net, tree), len(tree)), default=None)

    def _grow(self, net: str, start: Cell, at_corners: bool) -> set[Edge] | None:
        joined, tree = {start}, set()
        left = set(self.pins[net]) - joined
        while left:
            starts = {cell for cell in joined if cell not in self.exits or not tree}
            corners = _corners(tree) if at_corners else ()
            path = self._search(net, starts, joined, left, corners) if starts else None
            if path is None and starts != joined:  # No room: let two wires share a pin.
                path = self._search(net, joined, joined, left, corners)
            if path is None:
                return None
            tree |= {_edge(a, b) for a, b in zip(path, path[1:])}
            joined |= set(path)
            left -= joined
        return tree

    def _search(self, net: str, starts: set[Cell], joined: set[Cell], goals: set[Cell], corners: Collection[Cell] = ()) -> list[Cell] | None:
        """The cheapest way from a start to a goal. A wire that goes on from a corner makes it a junction, which saves a bend."""
        box = (min(x for x, _ in goals), min(y for _, y in goals), max(x for x, _ in goals), max(y for _, y in goals))

        def ahead(cell: Cell) -> float:
            return max(box[0] - cell[0], 0, cell[0] - box[2]) + max(box[1] - cell[1], 0, cell[1] - box[3])

        first = {cell: BEND if corners and cell not in corners else 0.0 for cell in starts}
        queue = [(first[cell] + ahead(cell), first[cell], cell, -1) for cell in sorted(starts)]
        heapq.heapify(queue)
        best = {(cell, -1): cost for cell, cost in first.items()}
        came: dict[tuple[Cell, int], tuple[Cell, int]] = {}
        while queue:
            _, cost, cell, way = heapq.heappop(queue)
            if cost > best.get((cell, way), 1e18):
                continue
            if cell in goals:
                path, state = [cell], (cell, way)
                while state in came:
                    state = came[state]
                    path.append(state[0])
                return path[::-1]
            for new_way, (dx, dy) in enumerate(_WAYS):
                if way >= 0 and (new_way + 2) % 4 == way:
                    continue
                target = (cell[0] + dx, cell[1] + dy)
                step = self._step(net, cell, target, way, new_way, goals)
                if step is None or target in joined:
                    continue
                total = cost + step
                state = (target, new_way)
                if total < best.get(state, 1e18):
                    best[state] = total
                    came[state] = (cell, way)
                    heapq.heappush(queue, (total + ahead(target), total, target, new_way))
        return None

    def _step(self, net: str, cell: Cell, target: Cell, way: int, new_way: int, goals: set[Cell]) -> float | None:
        if not (self.low[0] <= target[0] <= self.high[0] and self.low[1] <= target[1] <= self.high[1]):
            return None
        leave, enter = self.exits.get(cell), self.exits.get(target)
        dx, dy = _WAYS[new_way]
        if leave is not None and leave != (dx, dy) or enter is not None and (target not in goals or enter != (-dx, -dy)):
            return None
        if self.owner.get(target, net) != net or (target in self.blocked and target not in goals):
            return None
        turning = way >= 0 and way != new_way
        uses = self.uses
        if (turning or way < 0) and cell in uses and self._others(net, cell):
            return None  # Two nets may only cross in a straight line.
        cost = 1.0 + (BEND if turning else 0.0)
        for joined in self._others(net, target) if target in uses else ():
            if len(joined) != 2 or not _straight(joined) or (new_way % 2 == 0) == _flat(joined):
                return None
            if target in goals:
                return None
            cost += CROSSING
        for side in ((target[0] + dy, target[1] + dx), (target[0] - dy, target[1] - dx)):
            if side in uses and any(_flat(joined) == (new_way % 2 == 0) for joined in self._others(net, side) if _straight(joined)):
                cost += BESIDE
        return cost

    def _others(self, net: str, cell: Cell) -> list[set[Cell]]:
        return [joined for other, joined in self.uses.get(cell, {}).items() if other != net]

    def _price(self, net: str, tree: set[Edge]) -> float:
        near = _neighbours(tree)
        crossings = sum(len(self._others(net, cell)) for cell in near)
        return len(tree) + BEND * len(_corners(tree)) + CROSSING * crossings


def _neighbours(tree: Collection[Edge]) -> dict[Cell, set[Cell]]:
    near: dict[Cell, set[Cell]] = defaultdict(set)
    for a, b in tree:
        near[a].add(b)
        near[b].add(a)
    return near


def _corners(tree: Collection[Edge]) -> set[Cell]:
    return {cell for cell, cells in _neighbours(tree).items() if len(cells) == 2 and not _straight(cells)}


def _near_junctions(tree: set[Edge]) -> int:
    uses = Counter(cell for edge in tree for cell in edge)
    dots = [cell for cell, count in uses.items() if count > 2]
    return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) <= NEAR_CELLS for a, b in combinations(dots, 2))


def _short_steps(path: Sequence[Point]) -> int:
    inner = zip(path[1:-1], path[2:-1])
    return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) <= 2 * GRID for a, b in inner)


def _cell(point: Point) -> Cell:
    return round(point[0] / GRID), round(point[1] / GRID)


def _edge(a: Cell, b: Cell) -> Edge:
    return (a, b) if a < b else (b, a)


def _inside(box: Box) -> list[Cell]:
    keep = 2.0  # Wires may not touch an outline either.
    left, top = int(-(-(box[0] - keep) // GRID)), int(-(-(box[1] - keep) // GRID))
    right, bottom = int((box[2] + keep) // GRID), int((box[3] + keep) // GRID)
    return [(x, y) for x in range(left, right + 1) for y in range(top, bottom + 1)]


def _straight(cells: set[Cell]) -> bool:
    return len(cells) == 2 and (len({x for x, _ in cells}) == 1 or len({y for _, y in cells}) == 1)


def _flat(cells: set[Cell]) -> bool:
    return len({y for _, y in cells}) == 1


def _spread(cells: Sequence[Cell]) -> int:
    return max(x for x, _ in cells) - min(x for x, _ in cells) + max(y for _, y in cells) - min(y for _, y in cells)


def _paths(tree: set[Edge], pins: set[Cell]) -> list[list[Point]]:
    """Cut a tree of grid steps into wires that end at pins and junctions."""
    near = _neighbours(tree)
    stops = {cell for cell, cells in near.items() if len(cells) != 2 or cell in pins}
    paths, used = [], set()
    for start in sorted(stops):
        for following in sorted(near[start]):
            if _edge(start, following) in used:
                continue
            path = [start, following]
            used.add(_edge(start, following))
            while path[-1] not in stops:
                following = next(cell for cell in near[path[-1]] if cell != path[-2])
                used.add(_edge(path[-1], following))
                path.append(following)
            corners = [path[0], *(b for a, b, c in zip(path, path[1:], path[2:]) if not _straight({a, c})), path[-1]]
            paths.append([(x * GRID, y * GRID) for x, y in corners])
    return paths
