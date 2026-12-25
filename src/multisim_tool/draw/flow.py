# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Which way a signal runs through a circuit.

A transistor passes a signal from its base to its collector and emitter, but not
back; an op-amp from its inputs to its output; a resistor both ways. The shortest
way from the source gives every net a distance. Only an op-amp itself decides
its output, so the signal does not get there through the feedback parts. A part belongs left of another
part when it hands the signal on to it, so feedback never turns a drawing around.
"""

from __future__ import annotations

import heapq
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations

from ..parts.logic import CLOCK, is_logic
from .request import GROUND, Wanted, logic_pins

SIGNAL_SOURCES = ("ac ", "pulse ", "clock ", "triangle ", "piecewise ", "arbitrary ")
_CONTROL = {"B": ("C", "E"), "E": ("C",), "G": ("D", "S"), "S": ("D",), "D": (), "C": ()}


@dataclass(frozen=True)
class Flow:
    distance: Mapping[str, float]  # Of each net that the signal reaches.
    ins: tuple[tuple[str, ...], ...]  # For every part, the nets that bring it the signal,
    outs: tuple[tuple[str, ...], ...]  # and the nets to which it hands the signal on.
    before: tuple[tuple[int, int], ...]  # Pairs of parts: the first belongs left of the second.


def find_flow(parts: Sequence[Wanted], rails: Collection[str]) -> Flow:
    steps = [[(a, b) for a, b in _steps(part) if a not in rails and b not in rails and a != b] for part in parts]
    driven = {part.nets[pin] for part in parts if _is_amplifier(part) for pin in _output_pins(part)}
    steps = [own if _is_amplifier(part) else [(a, b) for a, b in own if b not in driven] for part, own in zip(parts, steps)]
    distance = _distances(_first_nets(parts, rails), steps)
    ins, outs = [], []
    for part, own in zip(parts, steps):
        forward = [(a, b) for a, b in own if distance.get(a, 1e9) < distance.get(b, -1.0)]
        ins.append(tuple(sorted({a for a, _ in forward})))
        outs.append(tuple(sorted({b for _, b in forward} - {a for a, _ in forward})))
    either_side = {b if parts[b].kind.endswith("capacitor") else a for a, b in find_parallel(parts, rails)}  # Bypass parts.
    before = tuple((a, b) for a, b in _order(parts, rails, ins, outs, distance) if b not in either_side)
    return Flow(distance, tuple(ins), tuple(outs), before)


def _is_amplifier(part: Wanted) -> bool:
    """Whether the part itself decides its output, as an op-amp or a gate does."""
    return is_logic(part.kind) or any("IN" in pin for pin in part.nets) and any("OUT" in pin for pin in part.nets)


def _output_pins(part: Wanted) -> tuple[str, ...]:
    return logic_pins(part)[1] if is_logic(part.kind) else tuple(pin for pin in part.nets if "OUT" in pin)


def find_feedback(parts: Sequence[Wanted]) -> list[tuple[int, int]]:
    """Two-pin parts from the output of an op-amp to one of its inputs, alone or two in a row, each with its op-amp."""
    links = [(index, set(part.nets.values())) for index, part in enumerate(parts) if len(part.nets) == 2]
    uses = Counter(net for part in parts for net in part.nets.values())
    found = []
    for amplifier, one in enumerate(parts):
        out, ins = one.nets.get("OUT"), {one.nets.get("IN+"), one.nets.get("IN-")} - {None, GROUND}
        if not one.kind.startswith("op-amp") or out is None:
            continue
        found += [(index, amplifier) for index, nets in links if out in nets and nets & ins - {out}]
        for (index, nets), (other, more) in combinations(links, 2):
            middle = {net for net in nets & more if uses[net] == 2 and net != out}
            ends = (nets | more) - middle
            if len(middle) == 1 and len(ends) == 2 and out in ends and ends <= {out} | ins:
                found += [(index, amplifier), (other, amplifier)]
    return found


def find_twins(parts: Sequence[Wanted]) -> list[tuple[int, int, int]]:
    """Two op-amps whose inputs one part joins, as at the front of an instrumentation amplifier, and that part."""
    found = []
    for index, part in enumerate(parts):
        if len(part.nets) != 2:
            continue
        ends = [[i for i, one in enumerate(parts) if one.kind.startswith("op-amp") and one.nets.get("IN-") == net] for net in part.nets.values()]
        if all(len(end) == 1 for end in ends) and ends[0] != ends[1]:
            found.append((min(ends[0][0], ends[1][0]), max(ends[0][0], ends[1][0]), index))
    return found


def find_parallel(parts: Sequence[Wanted], rails: Collection[str]) -> list[tuple[int, int]]:
    """Two-pin parts between the same wire and the same rail, such as an emitter resistor and its bypass capacitor."""
    ends = [frozenset(part.nets.values()) if len(part.nets) == 2 else frozenset() for part in parts]
    return [(a, b) for a, first in enumerate(ends) for b in range(a + 1, len(parts))
            if len(first) == 2 and first == ends[b] and len(first & set(rails)) == 1]


def find_shared(parts: Sequence[Wanted], rails: Collection[str]) -> list[tuple[int, int]]:
    """Two-pin parts in parallel in the path of the signal: both join the same two wires."""
    ends = [frozenset(part.nets.values()) if len(part.nets) == 2 else frozenset() for part in parts]
    return [(a, b) for a, b in combinations(range(len(parts)), 2) if len(ends[a]) == 2 and ends[a] == ends[b] and not ends[a] & set(rails)]


def find_inputs(parts: Sequence[Wanted], rails: Collection[str]) -> list[tuple[int, tuple[tuple[int, str, str], ...]]]:
    """Each op-amp with the parts that bring its signal: part, the pin of that part, and the input pin."""
    feedback, joints = {pair for pair in find_feedback(parts)}, {part for _, _, part in find_twins(parts)}
    found = []
    for amplifier, one in enumerate(parts):
        if one.kind.startswith("op-amp"):
            inputs = {net: pin for pin, net in one.nets.items() if pin in ("IN+", "IN-") and net not in rails and net != one.nets.get("OUT")}
            ways = tuple((index, pin, inputs[net]) for index, part in enumerate(parts) for pin, net in part.nets.items()
                         if len(part.nets) == 2 and net in inputs and not set(part.nets.values()) & set(rails)
                         and (index, amplifier) not in feedback and index not in joints)
            if ways:
                found.append((amplifier, ways))
    return found


def control_pins(part: Wanted) -> tuple[str, ...]:
    """The pins where a transistor, op-amp or logic part takes in its signal."""
    if is_logic(part.kind):
        return logic_pins(part)[0]
    return tuple(pin for pin in part.nets if pin in ("B", "G") or "IN" in pin)


def _steps(part: Wanted) -> list[tuple[str, str]]:
    nets = part.nets
    if is_logic(part.kind):
        ins, outs = logic_pins(part)
        return [(nets[a], nets[b]) for a in ins for b in outs]
    if {"B", "G"} & nets.keys():
        return [(nets[a], nets[b]) for a, targets in _CONTROL.items() if a in nets for b in targets if b in nets]
    if any("IN" in pin for pin in nets):
        return [(net, out) for pin, net in nets.items() if "IN" in pin for name, out in nets.items() if "OUT" in name]
    if part.kind.startswith(("voltage-controlled", "current-controlled")):
        return [(nets[a], nets[b]) for a in "12" for b in "34" if a in nets and b in nets]
    if part.kind.endswith(("voltage", "current")) or len(nets) > 3:
        return []
    names = list(nets.values())
    return [(a, b) for a in names for b in names]


def _first_nets(parts: Sequence[Wanted], rails: Collection[str]) -> list[str]:
    def nets(chosen: Sequence[Wanted]) -> list[str]:
        return sorted({net for part in chosen for net in part.nets.values() if net not in rails})

    signal = [part for part in parts if part.kind.startswith(SIGNAL_SOURCES) or part.kind == CLOCK]
    supplies = [part for part in parts if part.kind.endswith(("voltage", "current")) and len(part.nets) == 2]
    supplies = _control_supplies(parts, supplies, rails) or supplies
    inputs = {part.nets[pin] for part in parts if _is_amplifier(part) for pin in control_pins(part)} - set(rails)
    return nets(signal) or nets(supplies) or sorted(inputs)  # An oscillator has no source: start at its amplifier.


def _control_supplies(parts: Sequence[Wanted], supplies: Sequence[Wanted], rails: Collection[str]) -> list[Wanted]:
    """Of several test sources, those that drive a base or gate. The others feed the output side."""
    def reached(source: Wanted) -> set[str]:
        nets = {net for net in source.nets.values() if net not in rails}
        while more := {net for part in parts if len(part.nets) == 2 and part is not source and nets & set(part.nets.values())
                       for net in part.nets.values()} - nets - set(rails):
            nets |= more
        return nets

    controls = {part.nets[pin] for part in parts for pin in ("B", "G") if pin in part.nets}
    controls |= {part.nets[pin] for part in parts if is_logic(part.kind) for pin in logic_pins(part)[0]}
    return [source for source in supplies if reached(source) & controls]


def _distances(first: Sequence[str], steps: Sequence[Sequence[tuple[str, str]]]) -> dict[str, float]:
    following = defaultdict(set)
    for own in steps:
        for a, b in own:
            following[a].add(b)
    found: dict[str, float] = {}
    waiting = [(0.0, net) for net in first]
    while waiting:
        far, net = heapq.heappop(waiting)
        if net in found:
            continue
        found[net] = far
        for other in sorted(following[net]):
            heapq.heappush(waiting, (far + 1.0, other))
    return found


def _order(parts: Sequence[Wanted], rails: Collection[str], ins: Sequence[Sequence[str]], outs: Sequence[Sequence[str]],
           distance: Mapping[str, float]) -> tuple[tuple[int, int], ...]:
    giving, taking = defaultdict(set), defaultdict(set)
    for index, part in enumerate(parts):
        for net in outs[index]:
            giving[net].add(index)
        for net in ins[index]:
            taking[net].add(index)
        if part.kind.endswith(("voltage", "current")) and len(part.nets) == 2:
            for net in part.nets.values():
                if distance.get(net) == 0:
                    giving[net].add(index)
    for index, part in enumerate(parts):
        own = {net for net in part.nets.values() if net not in rails}
        if len(own) == 1 and not (net := own.copy().pop()) in ins[index] and giving[net] and not taking[net] and index not in giving[net]:
            taking[net].add(index)  # A load at the end of the signal.
    pairs = {(a, b) for net in giving for a in giving[net] for b in taking[net] if a != b}
    return tuple(sorted((a, b) for a, b in pairs if (b, a) not in pairs))
