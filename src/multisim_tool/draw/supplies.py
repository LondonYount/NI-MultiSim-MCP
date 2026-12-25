# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""One rail for each supply voltage.

Three batteries of 5 V that feed three op-amps are one supply to a reader. Ideal
sources with one end at ground can share a net without changing any voltage.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import count

from ..netlist import Circuit, Part
from .request import GROUND, Wanted, is_open, source_of

# VCC1 and VCC2, or VCCa and VCCb, are the same supply. VCC and VDD are kept apart on purpose.
_COUNTER = re.compile(r"[_-]?\d+$|_[A-Za-z]$|(?<=[A-Za-z]{2})[a-d]$")


@dataclass(frozen=True)
class Joined:
    """What became of the supplies that were joined."""

    nets: Mapping[str, str] = field(default_factory=dict)  # Old net to the net that stays.
    dropped: tuple[str, ...] = ()  # Names of the sources that are no longer needed.
    notes: tuple[str, ...] = ()

    def of_circuit(self, circuit: Circuit) -> Circuit:
        """The same change in a netlist, to compare the wiring of a drawing with it."""
        gone = {name.lower() for name in self.dropped}
        nets = {old.lower(): new for old, new in self.nets.items()}
        return replace(circuit, parts=tuple(
            replace(part, nodes=tuple(nets.get(net.lower(), net) for net in part.nodes))
            for part in circuit.parts if circuit.on_sheet(part.name).lower() not in gone))


def join_supplies(parts: Sequence[Wanted], rails: Mapping[str, float], ground: str, keep: Collection[str] = ()) -> tuple[list[Wanted], Joined]:
    """Use one source for all rails of the same voltage. Nets in `keep` stay as they are."""
    text = " ".join(str(part.values.get("expression", "")) for part in parts).lower()
    groups: dict[float, list[tuple[str, Wanted]]] = defaultdict(list)
    for part in parts:
        if part.kind != "dc voltage" or ground not in part.nets.values():
            continue
        net = next((net for net in part.nets.values() if net != ground), ground)
        if net not in rails or net == ground or net in keep or _is_named_in(text, net, part.name):
            continue
        groups[rails[net]].append((net, part))
    nets, dropped, notes = {}, [], []
    for level, members in groups.items():
        for same in _by_name(members):
            if len(same) < 2:
                continue
            stays, source = next((one for one in same if not one[0].isdigit()), same[0])
            others = [part.name for net, part in same if part is not source]
            nets |= {net: stays for net, part in same if net != stays}
            dropped += others
            notes.append(f"{source.name} now supplies the whole {f"{level:+g}" if level else "0"} V rail. {', '.join(others)} had the same voltage and "
                         f"{'was' if len(others) == 1 else 'were'} left out.")
    kept = [replace(part, nets={pin: nets.get(net, net) for pin, net in part.nets.items()}) for part in parts if part.name not in dropped]
    return kept, Joined(nets, tuple(dropped), tuple(notes))


def join_loose_supplies(circuit: Circuit) -> tuple[Circuit, tuple[str, ...]]:
    """Wire the open supply pins of op-amps to a battery that also hangs loose, if only one can be meant."""
    parts, notes = list(circuit.parts), []
    for sign, end in ((1, "vs+"), (-1, "vs-")):
        waiting = [i for i, part in enumerate(parts) if any(_is_open_end(net, end) for net in part.nodes)]
        loose = [i for i, part in enumerate(parts) if _loose_level(part) * sign > 0]
        if not waiting or len(loose) != 1:
            continue
        net = next(str(n) for n in count(1) if str(n) not in circuit.nodes and str(n) not in {node for part in parts for node in part.nodes})
        source = parts[loose[0]]
        parts[loose[0]] = replace(source, nodes=tuple(net if is_open(node.lower()) else node for node in source.nodes))
        for i in waiting:
            parts[i] = replace(parts[i], nodes=tuple(net if _is_open_end(node, end) else node for node in parts[i].nodes))
        names = ", ".join(circuit.on_sheet(parts[i].name) for i in waiting)
        notes.append(f"Corrected: {circuit.on_sheet(source.name)} and the {'positive' if sign > 0 else 'negative'} supply pin of {names} were both "
                     "unconnected in the original. They are joined here.")
    return replace(circuit, parts=tuple(parts)), tuple(notes)


def _is_open_end(net: str, end: str) -> bool:
    return is_open(net.lower()) and net.lower().endswith(end)


def _loose_level(part: Part) -> float:
    """The voltage at the open end of a battery whose other end is at ground. 0 for anything else."""
    if part.kind != "V" or len(part.nodes) != 2 or GROUND not in part.nodes or not any(is_open(node.lower()) for node in part.nodes):
        return 0.0
    kind, values = source_of(part)
    level = float(values.get("voltage", 0.0)) if kind == "dc voltage" else 0.0
    return level if part.nodes[1] == GROUND else -level


def _by_name(members: Sequence[tuple[str, Wanted]]) -> list[list[tuple[str, Wanted]]]:
    """Net numbers join anything. Names that differ in more than a counter do not join each other."""
    named: dict[str, list[tuple[str, Wanted]]] = defaultdict(list)
    for net, part in members:
        if not net.isdigit():
            named[_COUNTER.sub("", net).lower()].append((net, part))
    groups = list(named.values()) or [[]]
    groups[0] = [*groups[0], *(one for one in members if one[0].isdigit())]
    return groups


def _is_named_in(text: str, *names: str) -> bool:
    return any(re.search(rf"(?<![\w]){re.escape(name.lower())}(?![\w])", text) for name in names)
