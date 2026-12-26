# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Join chips digitally for the simulator, as Multisim does.

The netlist joins chips by ordinary nets. Such a net starts at 0 V and rises while the simulator looks for the start.
A counter takes that for a clock edge and runs one count ahead from then on. So a chip input reads the
output of the chip that drives its net directly. The net itself keeps its voltage, for the other parts on it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace

from ..netlist import Circuit, Part, Subcircuit

_READS = re.compile(r"^a2 \[([^\]]*)\] \[([^\]]*)\] reads$", re.M)
_DRIVES = re.compile(r"^a3 \[([^\]]*)\] \[([^\]]*)\] drives$", re.M)
_OTHER_DRIVER = re.compile(r"^x\d+ d\d+ (p\d+) ", re.M)  # Tri-state and open collector.
_LIMIT = re.compile(r"^\.model reads adc_bridge\(in_low=(\S+) in_high=([^\s)]+)(?: schmitt=true)?\)$", re.M)
_LEVELS = re.compile(r"^\.model drives dac_bridge\(out_low=(\S+) out_high=(\S+) out_undef=\S+\)$", re.M)


@dataclass(frozen=True)
class _Chip:
    """The block of a chip as `logic._block` writes it."""

    block: Subcircuit
    pins: tuple[str, ...]
    reads: Mapping[str, str]  # Pin to its digital side.
    drives: Mapping[str, str]
    lets_go: frozenset[str]
    limit: tuple[float, float]
    levels: tuple[float, float]

    def understands(self, driver: _Chip) -> bool:
        return driver.levels[0] < self.limit[0] and driver.levels[1] > self.limit[1]


def with_joined_chips(circuit: Circuit) -> Circuit:
    kinds = {block.name.lower(): chip for block in circuit.subcircuits if (chip := _chip(block))}
    chips = {part.name: chip for part in circuit.parts if part.kind == "X" and (chip := kinds.get(part.value.split()[0].lower())) and len(chip.pins) == len(part.nodes)}
    drivers: dict[str, list[_Chip | None]] = {}
    for part in circuit.parts:
        if part.name in chips:
            for pin, net in zip(chips[part.name].pins, part.nodes):
                if pin in chips[part.name].drives or pin in chips[part.name].lets_go:
                    drivers.setdefault(net.lower(), []).append(chips[part.name] if pin in chips[part.name].drives else None)
    alone = {net: its[0] for net, its in drivers.items() if len(its) == 1 and its[0] is not None}
    read = {net.lower() for part in circuit.parts if part.name in chips for pin, net in zip(chips[part.name].pins, part.nodes)
            if pin in chips[part.name].reads and (its := alone.get(net.lower())) and chips[part.name].understands(its)}
    wires = {net: f"joined_chips_{number}" for number, net in enumerate(sorted(read), 1)}
    if not wires:
        return circuit
    parts, blocks = [], list(circuit.subcircuits)
    for part in circuit.parts:
        made = _joined(part, chips[part.name], alone, wires) if part.name in chips else None
        parts.append(made[0] if made else part)
        blocks += [made[1]] if made else []
    return replace(circuit, parts=tuple(parts), subcircuits=tuple(blocks))


def _chip(block: Subcircuit) -> _Chip | None:
    text = block.text
    reads, drives, limit, levels = (pattern.search(text) for pattern in (_READS, _DRIVES, _LIMIT, _LEVELS))
    if not block.name.lower().startswith("logic_") or not (reads or drives):
        return None
    return _Chip(
        block, tuple(_first(text)[0].split()[2:]),
        dict(zip(reads[1].split(), reads[2].split())) if reads else {}, dict(zip(drives[2].split(), drives[1].split())) if drives else {},
        frozenset(_OTHER_DRIVER.findall(text)),
        (float(limit[1]), float(limit[2])) if limit else (0.0, 0.0), (float(levels[1]), float(levels[2])) if levels else (0.0, 0.0))


def _first(text: str) -> tuple[str, str]:
    """The first line of a block: name and pins, and the parameters of a clock."""
    pins, word, rest = text.split("\n", 1)[0].partition(" params:")
    return pins, (word + rest).strip()


def _joined(part: Part, chip: _Chip, alone: Mapping[str, _Chip], wires: Mapping[str, str]) -> tuple[Part, Subcircuit] | None:
    """The part with a digital pin more for each joined net, and a block of its own for that."""
    side: dict[str, str] = {}  # Digital net to the name it has inside.
    same: dict[str, str] = {}  # An input on the same net as another pin.
    direct = set()
    for pin, net in sorted(zip(chip.pins, part.nodes), key=lambda its: its[0] not in chip.drives):
        wire = wires.get(net.lower())
        if wire is None or not (pin in chip.drives or pin in chip.reads and chip.understands(alone[net.lower()])):
            continue
        inside = chip.drives.get(pin) or chip.reads[pin]
        if pin in chip.reads:
            direct.add(pin)
        if side.setdefault(wire, inside) != inside:
            same[inside] = side[wire]
    if not side:
        return None
    name = f"{chip.block.name}_{re.sub(r'[^A-Za-z0-9_]', '_', part.name)}"
    left = [(pin, inside) for pin, inside in chip.reads.items() if pin not in direct]
    lines = chip.block.text.split("\n")
    lines[0] = " ".join([".subckt", name, *chip.pins, *side.values(), _first(chip.block.text)[1]]).rstrip()
    for place, line in enumerate(lines):
        if line.startswith("a1 "):
            lines[place] = re.sub(r"\bd\d+\b", lambda found: same.get(found[0], found[0]), line)
        elif _READS.match(line):
            lines[place] = f"a2 [{' '.join(pin for pin, _ in left)}] [{' '.join(inside for _, inside in left)}] reads" if left else "* Every input is joined."
    value = " ".join([name, *part.value.split()[1:]])
    return replace(part, nodes=(*part.nodes, *side), value=value), Subcircuit(name, "\n".join(lines))
