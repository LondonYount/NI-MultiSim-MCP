# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Usual names for parts and nets that nobody named.

A name somebody gave, in words or in a picture, always stays. Only missing part names and
automatic net numbers get a name from here:

- the first letter follows the kind of part, and the rest its place: RC, RB1, CE, Cin, RL;
- the signal source is Vin, supplies are V1, V2, ... and transistors, chips and diodes are Q1, M1, U1, D1;
- nets worth finding get a name: in, out, and the supplies VCC and VEE, or VDD and VSS with only MOSFETs.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from itertools import count

from ..parts.logic import LOGIC
from .names import is_chosen
from .request import GROUND, Wanted

LETTERS = {
    **dict.fromkeys(LOGIC, "U"), "hex display": "U", "logic probe": "X",
    "potentiometer": "RP", "switch": "S", "two-way switch": "S", "transformer": "T", "bridge rectifier": "D", "555 timer": "U",
    "comparator": "U", "op-amp": "U", "op-amp with supplies": "U", "npn": "Q", "pnp": "Q", "scr": "Q", "igbt": "Q", "n-jfet": "J", "p-jfet": "J",
    "nmos": "M", "pmos": "M", "nmos with body": "M", "pmos with body": "M", "diode": "D", "zener": "D", "led": "D",
    "resistor": "R", "capacitor": "C", "polarized capacitor": "C", "inductor": "L",
    "voltage-controlled voltage": "E", "voltage-controlled current": "G", "current-controlled voltage": "H", "current-controlled current": "F",
}
FETS = {"nmos", "pmos", "nmos with body", "pmos with body", "n-jfet", "p-jfet"}
SIGNAL = re.compile(r"(ac|pulse|clock|triangle|piecewise) voltage")
CAPACITORS = {"capacitor", "polarized capacitor"}
DIVIDER = {"B", "G"}  # Two resistors usually hang on these pins.
TERMINALS = ("C", "D", "E", "S", "B", "G")


def name_parts(parts: Sequence[Wanted], outputs: Collection[str] = ()) -> list[Wanted]:
    """Fill in the missing names. The same circuit always gets the same names."""
    if all(part.name for part in parts):
        return list(parts)
    place = _Places(parts, outputs)
    words = [part.name or place.word(part) for part in parts]
    missing = Counter(word for part, word in zip(parts, words) if not part.name)
    taken = {part.name.lower() for part in parts if part.name}
    named = []
    for part, word in zip(parts, words):
        if not part.name:
            alone = len(word) > 1 and missing[word] == 1 and word[-1] not in "BG" and word.lower() not in taken
            word = word if alone else next(name for i in count(1) if (name := f"{word}{i}").lower() not in taken)
            taken.add(word.lower())
        named.append(replace(part, name=word))
    return named


class _Places:
    def __init__(self, parts: Sequence[Wanted], outputs: Collection[str]) -> None:
        self._pins: dict[str, set[str]] = defaultdict(set)
        for part in parts:
            if LETTERS.get(part.kind) in {"Q", "M", "J"}:
                for pin, net in part.nets.items():
                    self._pins[net].add(pin)
        self._inputs = {net for part in parts if SIGNAL.fullmatch(part.kind) for net in part.nets.values()} - {GROUND}
        self._outputs = set(outputs)
        self._steady = {GROUND} | {net for part in parts if part.kind == "dc voltage" and GROUND in part.nets.values() for net in part.nets.values()}

    def word(self, part: Wanted) -> str:
        if part.kind.endswith((" voltage", " current")) and part.kind not in LETTERS:
            return "Vin" if SIGNAL.fullmatch(part.kind) else "I" if part.kind.endswith("current") else "V"
        letter = LETTERS.get(part.kind, "X")
        ends = list(part.nets.values())
        if letter not in "RC" or len(ends) != 2:
            return letter
        live = [net for net in ends if net not in self._steady]
        if part.kind in CAPACITORS and len(live) == 2:
            return "Cin" if self._inputs & {*live} else "Cout" if self._outputs & {*live} else letter
        if len(live) != 1:
            return letter
        pin = next((pin for pin in TERMINALS if pin in self._pins[live[0]]), "")
        if letter == "R" and live[0] in self._outputs and GROUND in ends and pin not in {"E", "S"}:
            return "RL"
        return letter + pin


def net_names(parts: Sequence[Wanted], roles: object, buses: Mapping[str, Sequence[str]] | None = None) -> dict[str, str]:
    """Names for the inputs, outputs and supplies that only have a number."""
    formulas = " ".join(str(part.values.get("expression", "")) for part in parts).lower()
    fixed = {net for nets in (buses or {}).values() for net in nets} | set(re.findall(r"[\w.$+-]+", formulas))
    wanted = {*roles.inputs, *roles.outputs, *roles.supplies}
    kinds = {part.kind for part in parts}
    only_fets = bool(kinds & FETS) and not kinds & {"npn", "pnp"}
    taken = {net.lower() for part in parts for net in part.nets.values()}
    names = {}
    for net, name in roles.names.items():
        if net == GROUND or is_chosen(net) or net.lower() in fixed or name not in wanted:
            continue
        name = name.replace("VCC", "VDD").replace("VEE", "VSS") if only_fets else name
        if name.lower() not in taken:
            names[net] = name
            taken.add(name.lower())
    return _short_outputs(names, roles.outputs, taken | {part.name.lower() for part in parts} | {bus.lower() for bus in buses or {}})


def _short_outputs(names: Mapping[str, str], outputs: Sequence[str], taken: Collection[str]) -> dict[str, str]:
    """`out_Q1_collector` is too long for a sheet, so several outputs are numbered."""
    long = sorted((net for net, name in names.items() if name in outputs and name.startswith("out_")), key=lambda net: outputs.index(names[net]))
    free = (name for i in count(1) if (name := f"out{i}") not in taken)
    return {**names, **{net: next(free) for net in long}}


def with_net_names(parts: Sequence[Wanted], names: Mapping[str, str]) -> list[Wanted]:
    return [replace(part, nets={pin: names.get(net, net) for pin, net in part.nets.items()}) for part in parts]
