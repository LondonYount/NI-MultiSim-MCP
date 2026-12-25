# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Decide where every part goes.

Parts start in signal order from left to right and in voltage order from top to
bottom. Small changes then shorten and straighten the connections. The same
circuit and seed always give the same result.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

from .block import STANDING, Block
from ..parts.logic import LOOKERS, is_logic
from .flow import control_pins, find_feedback, find_flow, find_inputs, find_parallel, find_shared, find_twins
from .request import Wanted
from .rows import Rows
from .shape import GRID, Point
from .wishes import PER_UNIT, UNMET, Wish, shortfall

BEND = 45.0  # A corner has to earn its place.
SHORT_STEP, STEP_NEAR_AMPLIFIER = 90.0, 30.0  # A sideways step of only a few units looks like a mistake. Feedback loops need more freedom.
NEAR_JUNCTION, NEAR = 30.0, 4 * GRID  # Two junctions almost in line look like a mistake. One dot serves both wires.
THROUGH_PART = (70.0, 45.0)  # Each suits other circuits, so the tries take turns.
CROSSING = 12.0  # Two wires that cross without a dot are easy to read, and save room.
OVERLAP = 30.0
FEW_WIRES = 4  # Of a gate or a flip-flop.
LANE = GRID / 2  # For each wire more, on each side.
BESIDE_BUS_WIRE = 27.0  # As far apart as the wires that go down to a bus.
AGAINST_THE_BUS = 100.0  # A part that reads a bus stands right of the one that drives it.
COVERED_GATE = 150.0  # Gates are small, and straight wires would pull them on top of each other.
SPACE = 2.0 * GRID  # Kept free around every part, so that a junction fits between two pins.
OWN_INSET = 14.0  # A part's own wire has to start at its edge.
FOREIGN_INSET, STRICT_INSET = 1.0, -1.0  # A strict search also keeps wires off the tips of other pins, where they would have to step aside.
SIZE = 0.35
BACKWARDS, BACKWARDS_STEP = 40.0, 0.4  # For a part left of the one that feeds it, and for every unit further.
AWAY = 40.0  # A transistor whose base or gate looks away from the signal.
AMPLIFIER_AWAY = 250.0  # Readers expect the output of an op-amp on the right.
UNEVEN_PAIR = 60.0
BESIDE_AMPLIFIER, PER_STEP_BESIDE = 150.0, 2.0  # Feedback belongs above or below its op-amp, not behind it,
UPRIGHT_FEEDBACK = 30.0  # and lies flat there.
STACKED = 60.0  # Parallel parts belong side by side. One under the other, a wire has to go around.
NOT_IN_LINE, PER_STEP_OUT = 60.0, 0.5  # Parallel parts in the path of the signal: one above the other, ends in line.
INPUT_ASIDE = 60.0  # The input resistor of an op-amp lies in line with its input.
PAIR_STEP = 20.0  # For any difference in height.
TIDY_ROUNDS = 4
LEAST_MOVES, MOVES_PER_PART = 4_000, 800
HARDER = 2  # Times as long and as hot for several op-amps that depend on each other.
IN_THE_WAY = 45.0  # A part between a pin and the bus under the circuit.
STRAIGHT_GAPS, CORNER_GAPS = (2, 3, 5), (1, 2, 3, 5)  # Usual distances between joined pins, in grid steps.
START_HEAT, END_HEAT = 60.0, 1.5
AGAIN_HEAT = 12.0  # Warm enough to move a few parts, too cold to start over.
STEP_X, STEP_Y = 12 * GRID, 9 * GRID

Spot = tuple[int, int]
_Segment = tuple[float, float, float, float]


@dataclass(frozen=True)
class Placed:
    block: Block
    x: float
    y: float


def levels(parts: Sequence[Wanted], rails: Mapping[str, float]) -> dict[str, int]:
    """How many parts a signal passes before it reaches each part."""
    by_net = defaultdict(list)
    for part in parts:
        for net in part.nets.values():
            if net not in rails:
                by_net[net].append(part)
    first = [p for p in parts if p.kind in ("ac voltage", "pulse voltage", "ac current", "pulse current", "clock voltage")]
    first = first or [p for p in parts if p.kind.endswith(("voltage", "current"))] or list(parts[:1])
    found = {part.name: 0 for part in first}
    waiting = list(first)
    while waiting:
        part = waiting.pop(0)
        for net in part.nets.values():
            for other in by_net.get(net, ()):
                if other.name not in found:
                    found[other.name] = found[part.name] + 1
                    waiting.append(other)
    deepest = max(found.values(), default=0)
    return {part.name: found.get(part.name, deepest // 2) for part in parts}


def _fed_by_bus(parts: Sequence[Wanted], on_bus: Collection[str]) -> list[tuple[int, int, float]]:
    """Which part drives which one over a bus, and the room their wires need between them. No wire between them says so. Parts that drive each other are left out."""
    drivers = {(net, index) for index, part in enumerate(parts) for pin, net in part.nets.items() if net in on_bus and pin in part.outputs}
    pairs = {(driver, index) for net, driver in drivers for index, part in enumerate(parts)
             if index != driver and any(its == net and pin not in part.outputs for pin, its in part.nets.items())}
    wires = [sum(net in on_bus for net in part.nets.values()) for part in parts]
    return sorted((a, b, BESIDE_BUS_WIRE * (wires[a] + 1)) for a, b in pairs if (b, a) not in pairs)


def arrange(parts: Sequence[Wanted], options: Sequence[Sequence[Block]], rails: Mapping[str, float],
            volts: Mapping[str, float], seed: int = 0, moves: int = 0, on_bus: Collection[str] = (),
            wishes: Sequence[Wish] = (), start: Sequence[Placed] = (), in_rows: bool = False) -> list[Placed]:
    """With `start`, an earlier result is only changed a little, to meet the wishes.

    `in_rows` keeps the parts on a supply on one level, and those on ground on another.
    """
    return arrange_and_judge(parts, options, rails, volts, seed, moves, on_bus, wishes, start, in_rows)[0]


def arrange_and_judge(parts: Sequence[Wanted], options: Sequence[Sequence[Block]], rails: Mapping[str, float],
                      volts: Mapping[str, float], seed: int = 0, moves: int = 0, on_bus: Collection[str] = (),
                      wishes: Sequence[Wish] = (), start: Sequence[Placed] = (), in_rows: bool = False, strict: bool = False) -> tuple[list[Placed], float]:
    """The layout, and how far it is from the usual way to draw such a circuit, whatever its wires cost."""
    if not parts:
        return [], 0.0
    search = _Search(parts, options, rails, volts, seed, on_bus, wishes, start, in_rows, strict)
    times = HARDER if search.twins else 1
    placed = search.run(moves or times * max(LEAST_MOVES, MOVES_PER_PART * len(parts)), AGAIN_HEAT if start else times * START_HEAT)
    return placed, search.oddity()


class _Search:
    def __init__(self, parts, options, rails, volts, seed, on_bus=(), wishes=(), start=(), in_rows=False, strict=False) -> None:
        self.random = random.Random(seed)
        self.step = STEP_NEAR_AMPLIFIER if any(part.kind.startswith("op-amp") for part in parts) else SHORT_STEP
        self.amplifiers = {index for index, part in enumerate(parts) if part.kind.startswith("op-amp")}
        self.corners = bool(self.amplifiers)
        self.has_logic = any(is_logic(part.kind) for part in parts)
        self.names = {index for index, part in enumerate(parts) if part.kind == "connector"} if self.has_logic else set()
        self.foreign_inset = STRICT_INSET if strict or self.amplifiers else FOREIGN_INSET
        self.through = THROUGH_PART[seed % len(THROUGH_PART)]
        self.rows = Rows(parts, options, rails, {name for wish in wishes for name in (wish.part, wish.other)}) if in_rows else Rows()
        options = self.rows.options or options
        self.parts, self.options = parts, options
        self.count = len(parts)
        order = levels(parts, rails)
        # The wires of a chip need room to run up and down beside it.
        self.lanes = [LANE * max(0, len(set(part.nets.values()) - rails.keys()) - FEW_WIRES) if is_logic(part.kind) or part.kind in LOOKERS else 0.0 for part in parts]
        self.nets: dict[str, list[tuple[int, str]]] = defaultdict(list)
        for index, part in enumerate(parts):
            for pin, net in part.nets.items():
                if net not in rails:
                    self.nets[net].append((index, pin))
        self.nets = {net: pins for net, pins in self.nets.items() if len(pins) > 1 and net not in on_bus}
        self.drops = [(index, pin) for index, part in enumerate(parts) for pin, net in part.nets.items() if net in on_bus]
        self.fed = _fed_by_bus(parts, on_bus)
        self.of_part = [[net for net, pins in self.nets.items() if any(i == index for i, _ in pins)] for index in range(self.count)]
        self.follows = find_flow(parts, rails).before
        self.pairs = find_pairs(parts, rails)
        self.feedback = find_feedback(parts)
        self.parallel = find_parallel(parts, rails)
        self.shared = find_shared(parts, rails)
        self.twins = find_twins(parts)
        self.inputs = find_inputs(parts, rails)
        self.upright = {part for _, _, part in self.twins}
        paired = {index for pair in self.pairs for index in pair}
        self.controls = [() if index in paired else control_pins(part) for index, part in enumerate(parts)]
        self.choice = [min(range(len(o)), key=lambda i: o[i].cost) for o in options]
        self.spot: list[Spot] = [(_snap(p.x), _snap(p.y)) for p in start] if start else self._start(order, volts)
        if start:
            self.choice = [next((i for i, block in enumerate(o) if block.shape == p.block.shape), usual) for o, p, usual in zip(options, start, self.choice)]
        self.spot = self.rows.straighten(self.spot, self.choice)
        place_of = {part.name: index for index, part in enumerate(parts)}
        self.wishes = [(place_of[wish.part], place_of[wish.other or wish.part], wish.place) for wish in wishes]
        self.members = {net: {index for index, _ in pins} for net, pins in self.nets.items()}
        self.boxes = [self._box(index) for index in range(self.count)]
        self.wires: dict[str, tuple[float, list[_Segment], _Segment]] = {net: self._wire(net) for net in self.nets}

    def _start(self, order: Mapping[str, int], volts: Mapping[str, float]) -> list[Spot]:
        heights = [sum(volts.get(n, 0.0) for n in p.nets.values()) / max(len(p.nets), 1) for p in self.parts]
        rank = {h: i for i, h in enumerate(sorted({round(h, 2) for h in heights}, reverse=True))}
        columns: dict[int, list[int]] = defaultdict(list)
        for index, part in enumerate(self.parts):
            columns[order[part.name]].append(index)
        spots: list[Spot] = [(0, 0)] * self.count
        for column, members in columns.items():
            for row, index in enumerate(sorted(members, key=lambda i: rank[round(heights[i], 2)])):
                spots[index] = (column * STEP_X, (row - (len(members) - 1) // 2) * STEP_Y)
        return self._along_the_bus(spots) if self.drops else spots

    def _along_the_bus(self, spots: Sequence[Spot]) -> list[Spot]:
        """Groups that only the bus joins start side by side, so that each can reach down to it."""
        group = list(range(self.count))
        for pins in self.nets.values():
            old = {group[index] for index, _ in pins}
            group = [min(old) if g in old else g for g in group]
        found, x = list(spots), 0
        for one in sorted(set(group), key=lambda g: (min(spots[i][0] for i in range(self.count) if group[i] == g), g)):
            members = [i for i in range(self.count) if group[i] == one]
            left, low = min(spots[i][0] for i in members), max(spots[i][1] for i in members)
            for i in members:
                found[i] = (x + spots[i][0] - left, spots[i][1] - low)
            x += max(spots[i][0] for i in members) - left + STEP_X
        return found

    # What a layout costs

    def _block(self, index: int) -> Block:
        return self.options[index][self.choice[index]]

    def _pin(self, index: int, pin: str) -> tuple[Point, Point]:
        x, y = self.spot[index]
        shape = self._block(index).shape
        px, py = shape.pins[pin]
        return (x + px, y + py), shape.ways[pin]

    def _wire(self, net: str) -> tuple[float, list[_Segment], _Segment]:
        """What the net costs, its pieces, and the box around them."""
        ends = [self._pin(index, pin) for index, pin in self.nets[net]]
        cost, segments = self._grown(ends, 0, None)
        if len(ends) > 2 and (line := _longest_line(ends)):  # Wires may also branch off a straight one.
            other = self._grown(ends, *line)
            if other[0] < cost:
                cost, segments = other
        lefts, tops, rights, bottoms = zip(*segments)
        return cost, segments, (min(lefts), min(tops), max(rights), max(bottoms))

    def _grown(self, ends: Sequence[tuple[Point, Point]], first: int, second: int | None) -> tuple[float, list[_Segment]]:
        """Join the pins one by one, each to the nearest pin or straight onto a wire."""
        cost, segments = 0.0, []
        reached, waiting = [first], set(range(len(ends))) - {first}
        dots: list[Point] = []
        while waiting:
            if second is not None and len(reached) == 1:
                (price, path), a, b = _join(ends[first], ends[second], self.step, self.corners), first, second
            else:
                (price, path), a, b = min(((_join(ends[a], ends[b], self.step, self.corners), a, b) for a in reached for b in waiting), key=lambda f: f[0][0])
                for c in waiting:
                    for onto in (_straight_onto(ends[c], segments), _corner_onto(ends[c], segments) if self.corners else None):
                        if onto and onto[0] < price:
                            (price, path), a, b = onto, c, c
                if a == b:
                    pin, line = _start_of(ends[a][0], path)
                    dot = line[2:] if line[:2] == pin else line[:2]
                    cost += NEAR_JUNCTION * any(0 < abs(dot[0] - x) + abs(dot[1] - y) <= NEAR for x, y in dots)
                    dots.append(dot)
            cost += price
            segments += path
            if len(ends) > 2:  # A wire cannot branch at a pin, so it would need a detour there.
                cost += (BEND + self.step) * sum(
                    s[0] <= x <= s[2] and s[1] <= y <= s[3]
                    for i, ((x, y), _) in enumerate(ends) if i not in (a, b) for s in path)
            reached.append(b)
            waiting.discard(b)
        return cost, segments

    def _local(self, moved: set[int], nets: set[str]) -> float:
        """Every cost that the moved parts and their nets take part in."""
        cost = 0.0
        boxes = self.boxes
        for index in moved:
            cost += self._block(index).cost + self._looks_away(index)
            left, top, right, bottom = boxes[index]
            aside = SPACE + self.lanes[index]
            left, top, right, bottom = left - aside, top - SPACE, right + aside, bottom + SPACE
            for other, box in enumerate(boxes):
                if box[0] < right + self.lanes[other] and box[2] > left - self.lanes[other] and box[1] < bottom and box[3] > top and other != index:
                    if other not in moved or other > index:
                        cost += self._too_close(index, other)
        for net, (price, segments, (first_x, first_y, last_x, last_y)) in self.wires.items():
            touched = net in nets
            own = self.members[net]
            if touched:
                cost += price
            for index in range(self.count) if touched else moved:
                left, top, right, bottom = boxes[index]
                inset = OWN_INSET if index in own else self.foreign_inset
                left, top, right, bottom = left + inset, top + inset, right - inset, bottom - inset
                if first_x >= right or last_x <= left or first_y >= bottom or last_y <= top:
                    continue  # Most parts are nowhere near the net.
                for s in segments:
                    if s[0] < right and s[2] > left and s[1] < bottom and s[3] > top:
                        cost += self.through
                if len(self.amplifiers) > 1 and index in own and index in self.amplifiers:
                    cost += self.through * self._through_name(index, segments)
        done = set()
        for net in nets:
            done.add(net)
            _, mine, (left, top, right, bottom) = self.wires[net]
            for other, (_, segments, area) in self.wires.items():
                if left > area[2] or right < area[0] or top > area[3] or bottom < area[1] or other in done:
                    continue
                for a0, a1, a2, a3 in mine:
                    for b in segments:
                        if a0 <= b[2] and a2 >= b[0] and a1 <= b[3] and a3 >= b[1]:
                            cost += CROSSING
        for a, b in self.follows:
            if a in moved or b in moved:
                back = (boxes[a][0] + boxes[a][2] - boxes[b][0] - boxes[b][2]) / 2
                if back > 0:
                    cost += BACKWARDS + BACKWARDS_STEP * min(back, 200.0)
        for a, b in self.pairs:
            if a in moved or b in moved:
                cost += self._unevenness(a, b)
        for part, amplifier in self.feedback:
            if part in moved or amplifier in moved:
                beside = self._beside(part, amplifier)
                cost += BESIDE_AMPLIFIER + PER_STEP_BESIDE * beside if beside else 0.0
                cost += UPRIGHT_FEEDBACK * self._block(part).shape.upright
        for a, b, part in self.twins:
            if a in moved or b in moved or part in moved:
                cost += self._not_facing(a, b, part)
        for a, b in self.parallel:
            if (a in moved or b in moved) and boxes[a][0] < boxes[b][2] and boxes[a][2] > boxes[b][0]:
                cost += STACKED
        for a, b in self.shared:
            if a in moved or b in moved:
                cost += self._out_of_line(a, b)
        for amplifier, ways in self.inputs:
            if amplifier in moved or any(way[0] in moved for way in ways):
                cost += self._input_aside(amplifier, ways)
        for a, b, place in self.wishes:
            if a in moved or b in moved:
                missing = shortfall(place, self._block(a).shape, self.spot[a], self._block(b).shape, self.spot[b])
                cost += UNMET + PER_UNIT * missing if missing else 0.0
        for index, pin in self.drops:
            cost += self._in_the_way(index, pin, moved)
        cost += self._against_the_bus()
        lefts, tops, rights, bottoms = zip(*boxes)
        return cost + SIZE * (max(rights) - min(lefts) + 1.3 * (max(bottoms) - min(tops)))

    def _against_the_bus(self) -> float:
        short = (self.boxes[driver][2] + room - self.boxes[reader][0] for driver, reader, room in self.fed)
        return sum(AGAINST_THE_BUS + its for its in short if its > 0)

    def _too_close(self, index: int, other: int) -> float:
        """Names at the outputs of a chip stand as close as its pins do. All other parts keep some space."""
        covered = COVERED_GATE if self.has_logic and _touch(self.boxes[index], self.boxes[other]) else 0.0
        if index in self.names and other in self.names:
            return covered
        a, b, lanes = self.boxes[index], self.boxes[other], self.lanes[index] + self.lanes[other]
        crowded = _overlap((a[0] - lanes, a[1], a[2] + lanes, a[3]), b) if lanes else _overlap(a, b)
        return crowded + covered

    def _through_name(self, index: int, segments: Sequence[_Segment]) -> int:
        """How many pieces of an op-amp's own wire run through its name. The name can move, so the wire need not go around."""
        if (text := self._block(index).shape.text) is None:
            return 0
        x, y = self.spot[index]
        left, top, right, bottom = text[0] + x, text[1] + y, text[2] + x, text[3] + y
        return sum(s[0] < right and s[2] > left and s[1] < bottom and s[3] > top for s in segments)

    def _beside(self, part: int, amplifier: int) -> float:
        """How far the middle of the part lies left or right of the op-amp, without its name."""
        (left, _, right, _), body = self._block(part).shape.body, self._block(amplifier).shape.body
        middle = self.spot[part][0] + (left + right) / 2 - self.spot[amplifier][0]
        return max(body[0] - middle, middle - body[2], 0.0)

    def oddity(self) -> float:
        cost = sum(self._block(index).cost + self._looks_away(index) for index in range(self.count))
        cost += self._against_the_bus() + sum(self._not_facing(*twin) for twin in self.twins)
        cost += sum(self._out_of_line(a, b) for a, b in self.shared)
        cost += sum(self._input_aside(*its) for its in self.inputs)
        return cost + sum(self._unevenness(a, b) for a, b in self.pairs)

    def _ends(self, index: int, choice: int) -> dict[str, Point]:
        """Where each wire meets a part, counted from its spot."""
        return {net: self.options[index][choice].shape.pins[pin] for pin, net in self.parts[index].nets.items()}

    def _out_of_line(self, a: int, b: int) -> float:
        first, second = self._ends(a, self.choice[a]), self._ends(b, self.choice[b])
        axis = 1 if self._block(a).shape.upright else 0
        apart = max(abs(self.spot[a][axis] + first[net][axis] - self.spot[b][axis] - second[net][axis]) for net in first)
        return NOT_IN_LINE + PER_STEP_OUT * min(apart, 200.0) if apart else 0.0

    def _input_aside(self, amplifier: int, ways: Sequence[tuple[int, str, str]]) -> float:
        """The signal runs straight into an op-amp: at least one input resistor lies in line with its pin."""
        least = math.inf
        for part, pin, target in ways:
            here, there = self._pin(part, pin), self._pin(amplifier, target)
            if _bends(here, there) == 0:
                return 0.0
            least = min(least, abs(here[0][1] - there[0][1]))
        return INPUT_ASIDE + PER_STEP_OUT * min(least, 200.0)

    def _not_facing(self, a: int, b: int, part: int) -> float:
        """Twin op-amps stand one above the other, with their joined inputs and the part between them."""
        aside = abs(self.spot[a][0] - self.spot[b][0]) + abs(self.spot[part][0] - self.spot[a][0]) / 3
        (_, high), _ = self._pin(a, "IN-")
        (_, low), _ = self._pin(b, "IN-")
        (_, first), _ = self._pin(a, "IN+")
        (_, second), _ = self._pin(b, "IN+")
        facing = first < high < low < second or second < low < high < first
        return min(aside, 300.0) + (0.0 if facing else 2 * UNEVEN_PAIR) - STANDING * self._block(part).shape.upright

    def _in_the_way(self, index: int, pin: str, moved: set[int]) -> float:
        (x, y), (_, down) = self._pin(index, pin)
        cost = BEND * (1 - down) if index in moved else 0.0
        for other in range(self.count) if index in moved else moved:
            left, _, right, bottom = self.boxes[other]
            if left < x < right and bottom > y and (other != index or down <= 0):
                cost += IN_THE_WAY
        return cost

    def _looks_away(self, index: int) -> float:
        ways = self._block(index).shape.ways
        price = AMPLIFIER_AWAY if len(self.controls[index]) > 1 else AWAY
        return price * any(ways[pin][0] > 0 for pin in self.controls[index])

    def _unevenness(self, a: int, b: int) -> float:
        apart = abs(self.spot[a][1] - self.spot[b][1])
        level = min(PAIR_STEP + apart / 3, UNEVEN_PAIR) if apart else 0.0
        mirrored = self._block(a).shape.turn[0] != self._block(b).shape.turn[0]
        return level + (0 if mirrored else UNEVEN_PAIR / 2)

    def _box(self, index: int) -> _Segment:
        x, y = self.spot[index]
        box = self._block(index).box
        return (box[0] + x, box[1] + y, box[2] + x, box[3] + y)

    # Trying changes

    def run(self, moves: int, warmest: float = START_HEAT) -> list[Placed]:
        total = best = self._local(set(range(self.count)), set(self.nets))
        best_state = (list(self.spot), list(self.choice))
        for step in range(moves):
            heat = warmest * (END_HEAT / warmest) ** (step / moves)
            total += self._try(self._propose(), heat)
            if total < best - 1e-6:
                best, best_state = total, (list(self.spot), list(self.choice))
        self.spot, self.choice = best_state
        self.boxes = [self._box(index) for index in range(self.count)]
        self.wires = {net: self._wire(net) for net in self.nets}
        self._tidy()
        return [Placed(self._block(i), *self.spot[i]) for i in range(self.count)]

    def _try(self, change: dict[int, tuple[Spot, int]], heat: float) -> float:
        """Make a change and keep it if it helps, or by chance while hot."""
        if not change:
            return 0.0
        change = self.rows.keep(change, self.spot, self.choice)
        moved = set(change)
        nets = {net for index in moved for net in self.of_part[index]}
        before = self._local(moved, nets)
        old = {i: (self.spot[i], self.choice[i]) for i in moved}
        old_wires = {net: self.wires[net] for net in nets}
        self._apply(change)
        for net in nets:
            self.wires[net] = self._wire(net)
        gain = self._local(moved, nets) - before
        if gain < -1e-6 or heat > 0 and self.random.random() < math.exp(-max(gain, 0.0) / heat):
            return gain
        self._apply(old)
        self.wires.update(old_wires)
        return 0.0

    def _apply(self, change: Mapping[int, tuple[Spot, int]]) -> None:
        for index, (spot, choice) in change.items():
            self.spot[index], self.choice[index] = spot, choice
            self.boxes[index] = self._box(index)

    def _tidy(self) -> None:
        """Small steps of single parts and straight groups, as long as they help."""
        steps = [(d * GRID, 0) for d in (-3, -2, -1, 1, 2, 3)] + [(0, d * GRID) for d in (-3, -2, -1, 1, 2, 3)]
        waiting = set(range(self.count))
        for _ in range(TIDY_ROUNDS):
            before = [(self.spot[i], self.choice[i]) for i in range(self.count)]
            for index in sorted(waiting):
                for choice in range(len(self.options[index])):
                    if choice != self.choice[index]:
                        self._try({index: (self.spot[index], choice)}, 0.0)
                for dx, dy in steps:
                    if dy and (row := self.rows.of(index)):
                        self._try(self._shift(row, 0, dy), 0.0)
                    groups = ({index}, self._straight_group(index), self._beyond(index, 0), self._beyond(index, 1))
                    for group in {frozenset(group) for group in groups if len(group) < self.count}:
                        self._try(self._shift(group, dx, dy), 0.0)
                self._usual_spots(index)
            # Only parts near a change can still find a better place.
            changed = {i for i in range(self.count) if before[i] != (self.spot[i], self.choice[i])}
            waiting = changed | {other for i in changed for net in self.of_part[i] for other in self.members[net]}
            if not changed:
                break

    def _usual_spots(self, index: int) -> None:
        """Try the part straight in front of every pin it is joined to, and round one corner from it."""
        tried = set()
        for net in self.of_part[index]:
            for pin in [pin for i, pin in self.nets[net] if i == index]:
                for other, target in [end for end in self.nets[net] if end[0] != index]:
                    for spot in self._spots_near(index, pin, *self._pin(other, target)):
                        if spot not in tried and self._is_free(index, *spot):
                            tried.add(spot)
                            self._try({index: spot}, 0.0)

    def _is_free(self, index: int, spot: Spot, choice: int) -> bool:
        box = self.options[index][choice].box
        left, top, right, bottom = box[0] + spot[0], box[1] + spot[1], box[2] + spot[0], box[3] + spot[1]
        return not any(b[0] < right and b[2] > left and b[1] < bottom and b[3] > top for i, b in enumerate(self.boxes) if i != index)

    def _spots_near(self, index: int, pin: str, goal: Point, way: Point) -> list[tuple[Spot, int]]:
        found = []
        for choice, block in enumerate(self.options[index]):
            (px, py), (vx, vy) = block.shape.pins[pin], block.shape.ways[pin]
            if (vx, vy) == (-way[0], -way[1]):
                gaps = [(gap, 0) for gap in STRAIGHT_GAPS]
            elif vx * way[0] + vy * way[1] == 0:
                gaps = [(ahead, aside) for ahead in CORNER_GAPS for aside in CORNER_GAPS]
            else:
                continue
            for ahead, aside in gaps:
                x = goal[0] + (way[0] * ahead - vx * aside) * GRID - px
                y = goal[1] + (way[1] * ahead - vy * aside) * GRID - py
                found.append(((_snap(x), _snap(y)), choice))
        return found

    def _beyond(self, index: int, axis: int) -> set[int]:
        return {i for i in range(self.count) if self.spot[i][axis] >= self.spot[index][axis]}

    def _move_a_column(self) -> dict[int, tuple[Spot, int]]:
        """Take a column of parts out of the rows, close the gap, and open one at another place."""
        first, goal = self.random.randrange(self.count), self.random.randrange(self.count)
        x, new = self.spot[first][0], self.spot[goal][0]
        column = {i for i in range(self.count) if abs(self.spot[i][0] - x) <= 3 * GRID}
        if goal in column:
            return {}
        wide = _snap(max(self.boxes[i][2] for i in column) - min(self.boxes[i][0] for i in column)) + GRID
        between = {i for i in range(self.count) if i not in column and min(x, new) <= self.spot[i][0] <= max(x, new)}
        side = 1 if new > x else -1
        return {**self._shift(column, new - x, 0), **self._shift(between, -side * wide, 0)}

    def _at_its_amplifier(self) -> dict[int, tuple[Spot, int]]:
        """Lay a feedback part flat right below or above its op-amp."""
        part, amplifier = self.random.choice(self.feedback)
        flat = [i for i, block in enumerate(self.options[part]) if not block.shape.upright]
        choice = self.random.choice(flat or [self.choice[part]])
        _, top, _, bottom = self.boxes[amplifier]
        box, gap = self.options[part][choice].box, self.random.randrange(1, 5) * GRID
        body = self._block(amplifier).shape.body
        x = self.spot[amplifier][0] + (body[0] + body[2] - box[0] - box[2]) / 2 + self.random.randrange(-3, 4) * GRID
        y = bottom + gap - box[1] if self.random.random() < 0.7 else top - gap - box[3]
        return {part: ((_snap(x), _snap(y)), choice)}

    def _in_parallel(self) -> dict[int, tuple[Spot, int]]:
        """Lay one of two parallel parts right above or below the other, with its ends in line."""
        a, b = self.random.sample(self.random.choice(self.shared), 2)
        first = self._ends(a, self.choice[a])
        if self._block(a).shape.upright:
            return {}
        for choice in self.random.sample(range(len(self.options[b])), len(self.options[b])):
            second = self._ends(b, choice)
            shifts = {first[net][0] - second[net][0] for net in first}
            if len(shifts) == 1 and not self.options[b][choice].shape.upright:
                box, gap = self.options[b][choice].box, self.random.randrange(1, 4) * GRID
                _, top, _, bottom = self.boxes[a]
                y = bottom + gap - box[1] if self.random.random() < 0.7 else top - gap - box[3]
                return {b: ((_snap(self.spot[a][0] + shifts.pop()), _snap(y)), choice)}
        return {}

    def _propose(self) -> dict[int, tuple[Spot, int]]:
        dice = self.random.random()
        if dice < 0.32 and self.nets:
            return self._line_up()
        if dice < 0.40 and self.nets:
            return self._round_a_corner()
        if self.feedback and self.random.random() < 0.08:
            return self._at_its_amplifier()
        if self.shared and self.random.random() < 0.08:
            return self._in_parallel()
        if dice < 0.43 and self.pairs:
            return self._level_a_pair()
        if dice < 0.45 and self.rows.members:
            return self._move_a_column()
        if dice < 0.46 and self.rows.members:
            return self._shift(set(self.random.choice(self.rows.members)), 0, self.random.choice((-3, -2, -1, 1, 2, 3)) * GRID)
        index = self.random.randrange(self.count)
        x, y = self.spot[index]
        if dice < 0.62:
            step = self.random.choice((1, 1, 2, 3, 5, 8)) * self.random.choice((-1, 1)) * GRID
            group = self._straight_group(index) if self.random.random() < 0.5 else {index}
            return self._shift(group, *((step, 0) if self.random.random() < 0.5 else (0, step)))
        if dice < 0.78:
            choice = self.random.randrange(len(self.options[index]))
            old, new = self._block(index).box, self.options[index][choice].box
            dx, dy = (_snap((old[i] + old[i + 2] - new[i] - new[i + 2]) / 2) for i in (0, 1))
            return {index: ((x + dx, y + dy), choice)}
        other = self.random.randrange(self.count)
        if dice < 0.90:
            if other == index:
                return {}
            return {index: (self.spot[other], self.choice[index]), other: ((x, y), self.choice[other])}
        # Open or close a gap: move everything on one side.
        axis, step = self.random.randrange(2), self.random.choice((-3, -2, -1, 1, 2, 3)) * GRID
        side = self._beyond(index, axis)
        return self._shift(side, *((step, 0) if axis == 0 else (0, step))) if len(side) < self.count else {}

    def _shift(self, group: set[int], dx: int, dy: int) -> dict[int, tuple[Spot, int]]:
        return {i: ((self.spot[i][0] + dx, self.spot[i][1] + dy), self.choice[i]) for i in group}

    def _line_up(self) -> dict[int, tuple[Spot, int]]:
        """Put one pin of a net straight in front of another."""
        pins = self.nets[self.random.choice(list(self.nets))]
        if len(pins) > 2 and self.random.random() < 0.5:
            return self._branch(pins)
        (index, pin), (other, target) = self.random.sample(pins, 2)
        if index == other:
            return {}
        (tx, ty), (wx, wy) = self._pin(other, target)
        facing = [i for i, b in enumerate(self.options[index]) if b.shape.ways[pin] == (-wx, -wy)]
        keep = self._block(index).shape.ways[pin] == (-wx, -wy)
        if facing and not keep:
            choice, group = self.random.choice(facing), {index}
        else:
            choice = self.choice[index]
            group = self._straight_group(index, other) if self.random.random() < 0.5 else {index}
        px, py = self.options[index][choice].shape.pins[pin]
        gap = self.random.choice((2, 2, 3, 4, 6, 8, 12)) * GRID
        dx, dy = tx + wx * gap - px - self.spot[index][0], ty + wy * gap - py - self.spot[index][1]
        change = self._shift(group, _snap(dx), _snap(dy))
        change[index] = (change[index][0], choice)
        return change

    def _level_a_pair(self) -> dict[int, tuple[Spot, int]]:
        a, b = self.random.sample(self.random.choice(self.pairs), 2)
        rise = self.spot[a][1] - self.spot[b][1]
        group = self._straight_group(b, a) if self.random.random() < 0.6 else {b}
        change = self._shift(group - {a}, 0, rise)
        if self.random.random() < 0.5:
            facing = self._block(a).shape.turn
            mirrored = [i for i, o in enumerate(self.options[b]) if o.shape.turn == (-facing[0], facing[1], facing[2], facing[3])]
            if mirrored:
                change[b] = (change[b][0], self.random.choice(mirrored))
        return change

    def _round_a_corner(self) -> dict[int, tuple[Spot, int]]:
        """Join two pins of a net by a wire with one bend, such as a load that hangs from the end of a line."""
        (index, pin), (other, target) = self.random.sample(self.nets[self.random.choice(list(self.nets))], 2)
        if index == other:
            return {}
        (tx, ty), (wx, wy) = self._pin(other, target)
        ways = [i for i, b in enumerate(self.options[index]) if b.shape.ways[pin][0] * wx + b.shape.ways[pin][1] * wy == 0]
        if not ways:
            return {}
        choice = self.random.choice(ways)
        shape = self.options[index][choice].shape
        (px, py), (vx, vy) = shape.pins[pin], shape.ways[pin]
        ahead, aside = (self.random.choice((1, 2, 3, 4, 6, 8, 12)) * GRID for _ in range(2))
        return {index: ((_snap(tx + wx * ahead - vx * aside - px), _snap(ty + wy * ahead - vy * aside - py)), choice)}

    def _branch(self, pins: Sequence[tuple[int, str]]) -> dict[int, tuple[Spot, int]]:
        """Aim a third pin at the middle of the wire between two others."""
        (index, pin), (first, a), (second, b) = self.random.sample(pins, 3)
        (ax, ay), way = self._pin(first, a)
        (bx, by), other_way = self._pin(second, b)
        if index in (first, second) or _bends(((ax, ay), way), ((bx, by), other_way)) != 0:
            return {}
        middle = (_snap((ax + bx) / 2), _snap((ay + by) / 2))
        upright = ax == bx
        ways = [i for i, o in enumerate(self.options[index]) if (o.shape.ways[pin][0] != 0) == upright]
        if not ways:
            return {}
        choice = self.choice[index] if self.choice[index] in ways else self.random.choice(ways)
        shape = self.options[index][choice].shape
        (px, py), (wx, wy) = shape.pins[pin], shape.ways[pin]
        gap = self.random.choice((3, 4, 5, 6, 8, 10)) * GRID
        dx, dy = middle[0] - wx * gap - px - self.spot[index][0], middle[1] - wy * gap - py - self.spot[index][1]
        same = choice == self.choice[index] and self.random.random() < 0.5
        change = self._shift(self._straight_group(index, first) - {first, second} if same else {index}, _snap(dx), _snap(dy))
        change[index] = (change[index][0], choice)
        return change

    def _straight_group(self, start: int, without: int = -1) -> set[int]:
        """The part and everything joined to it by straight wires."""
        found, waiting = {start}, [start]
        while waiting:
            index = waiting.pop()
            for net in self.of_part[index]:
                pins = self.nets[net]
                for i, pin in pins:
                    if i != index:
                        continue
                    here = self._pin(i, pin)
                    for j, other in pins:
                        if j not in found and j != without and _bends(here, self._pin(j, other)) == 0:
                            found.add(j)
                            waiting.append(j)
        return found


def _snap(value: float) -> int:
    return round(value / GRID) * GRID


def _longest_line(ends: Sequence[tuple[Point, Point]]) -> tuple[int, int] | None:
    """Two pins of a net that face each other, as far apart as possible."""
    facing = [(abs(ends[a][0][0] - ends[b][0][0]) + abs(ends[a][0][1] - ends[b][0][1]), a, b)
              for a in range(len(ends)) for b in range(a + 1, len(ends)) if _bends(ends[a], ends[b]) == 0]
    return max(facing)[1:] if facing else None


def _straight_onto(end: tuple[Point, Point], segments: Sequence[_Segment]) -> tuple[float, tuple[_Segment, ...]] | None:
    """The way from a pin straight ahead to the middle of a wire."""
    (x, y), (wx, wy) = end
    best = None
    for left, top, right, bottom in segments:
        if wx and left == right and top < y < bottom and (left - x) * wx > 0:
            far, spot = abs(left - x), (left, y)
        elif wy and top == bottom and left < x < right and (top - y) * wy > 0:
            far, spot = abs(top - y), (x, top)
        else:
            continue
        if best is None or far < best[0]:
            best = far, (_ordered(x, y, *spot),)
    return best


def _corner_onto(end: tuple[Point, Point], segments: Sequence[_Segment]) -> tuple[float, tuple[_Segment, ...]] | None:
    """The way from a pin round one corner to the middle of a wire, as from a feedback part up to the input."""
    (x, y), (wx, wy) = end
    best = None
    for left, top, right, bottom in segments:
        if wx and top == bottom and top != y:
            turn = min(x - GRID, right - GRID) if wx < 0 else max(x + GRID, left + GRID)
            if not left < turn < right:
                continue
            corner, spot = (turn, y), (turn, top)
        elif wy and left == right and left != x:
            turn = min(y - GRID, bottom - GRID) if wy < 0 else max(y + GRID, top + GRID)
            if not top < turn < bottom:
                continue
            corner, spot = (x, turn), (left, turn)
        else:
            continue
        cost = BEND + abs(x - spot[0]) + abs(y - spot[1])
        if best is None or cost < best[0]:
            best = cost, (_ordered(x, y, *corner), _ordered(*corner, *spot))
    return best


def _start_of(pin: Point, path: Sequence[_Segment]) -> tuple[Point, _Segment]:
    """Where the last piece of a path starts, and that piece."""
    if len(path) == 1:
        return pin, path[0]
    ends = [(path[0][:2]), (path[0][2:])]
    return next(end for end in ends if end != pin), path[-1]


def find_pairs(parts: Sequence[Wanted], rails: Mapping[str, float]) -> list[tuple[int, int]]:
    """Transistors that work side by side: current mirrors and differential pairs."""
    found = []
    for a, first in enumerate(parts):
        for b in range(a + 1, len(parts)):
            second = parts[b]
            if first.kind != second.kind or len(first.nets) < 3 or is_logic(first.kind):
                continue
            shared = [pin for pin, net in first.nets.items() if second.nets.get(pin) == net]
            emitters = [pin for pin in shared if pin in "ES" and first.nets[pin] not in rails]
            bases = [pin for pin in shared if pin in "BG" and first.nets[pin] not in rails]
            if emitters or bases:
                found.append((a, b))
    return found


def _bends(first: tuple[Point, Point], second: tuple[Point, Point]) -> int:
    (ax, ay), (aw, av) = first
    (bx, by), (bw, bv) = second
    dx, dy = bx - ax, by - ay
    leaves, arrives = aw * dx + av * dy > 0, bw * dx + bv * dy < 0
    if (dx == 0 or dy == 0) and leaves and arrives:
        return 0
    if leaves and arrives:
        return 1 if aw * bw + av * bv == 0 else 2
    return 2 if leaves or arrives else 3


@lru_cache(maxsize=200_000)
def _join(first: tuple[Point, Point], second: tuple[Point, Point], step: float, loops: bool = False) -> tuple[float, tuple[_Segment, ...]]:
    (ax, ay), (aw, _) = first
    (bx, by), _ = second
    dx, dy = abs(bx - ax), abs(by - ay)
    bends = _bends(first, second)
    cost = dx + dy + BEND * bends
    if bends > 1 and min(dx, dy) <= 2 * GRID:
        cost += step
    if loops and first[1] == second[1] and (dy if aw else dx):  # Both leave the same way, so the wire turns twice beyond them.
        if aw:
            turn = max(ax, bx) + GRID if aw > 0 else min(ax, bx) - GRID
            return cost, (_ordered(ax, ay, turn, ay), _ordered(turn, ay, turn, by), _ordered(turn, by, bx, by))
        turn = max(ay, by) + GRID if first[1][1] > 0 else min(ay, by) - GRID
        return cost, (_ordered(ax, ay, ax, turn), _ordered(ax, turn, bx, turn), _ordered(bx, turn, bx, by))
    if dx == 0 or dy == 0:
        return cost, (_ordered(ax, ay, bx, by),)
    corner = (bx, ay) if aw else (ax, by)
    return cost, (_ordered(ax, ay, *corner), _ordered(*corner, bx, by))


def _ordered(x1: float, y1: float, x2: float, y2: float) -> _Segment:
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def _touch(a: _Segment, b: _Segment) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _overlap(a: _Segment, b: _Segment) -> float:
    wide = min(a[2], b[2]) - max(a[0], b[0]) + SPACE
    high = min(a[3], b[3]) - max(a[1], b[1]) + SPACE
    if wide <= 0 or high <= 0:
        return 0.0
    return OVERLAP + 3 * min(wide, high)
