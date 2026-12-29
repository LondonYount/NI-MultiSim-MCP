# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Blocks in Multisim's netlist that are plain parts in truth: function generators, current probes, resistor packs."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from string import ascii_uppercase

from ..netlist import Circuit, Part, Subcircuit, calculate, parameters, write_number

_GENERATOR = re.compile(r"vfgen_src_positive 3 2 (.+)\nvfgen_src_negative 2 1 (.+)", re.I)
_CURRENT_PROBE = re.compile(r"v1 2 1 dc 0\s*\nh1 0 3 v1 \S+", re.I)
_RESISTOR = re.compile(r"r\w*\s+(\S+)\s+(\S+)\s+([\d.]+(?:e[+-]?\d+)?[a-z]*)", re.I)
_BRACES = re.compile(r"\{([^{}]*)\}")
FEWEST_IN_A_PACK = 3  # Two resistors in a block can be a potentiometer.
CHANGING = set("BEFGH")  # Their expressions are worked out while the simulator runs.


def body(item: Subcircuit) -> str:
    return "\n".join(line.strip() for line in item.text.splitlines()[1:-1])


def unwrapped(circuit: Circuit, sheet_nets: Collection[str], part_names: Mapping[str, str]) -> tuple[Circuit, dict[str, str]]:
    """The circuit with plain parts instead of such blocks, and the names of new parts. Both names are in small letters first."""
    texts = {item.name.lower(): body(item) for item in circuit.subcircuits}
    parts, notes = _as_sources(circuit.parts, texts, part_names)
    parts, more = _without_current_probes(parts, texts, sheet_nets, part_names, circuit.settings)
    parts, packs, names = _single_resistors(parts, texts, circuit, part_names)
    before, after = ({part.value.lower() for part in its if part.kind == "X"} for its in (circuit.parts, parts))
    blocks = tuple(item for item in circuit.subcircuits if item.name.lower() not in before - after)
    return replace(circuit, parts=tuple(parts), subcircuits=blocks, replaced=(*circuit.replaced, *notes, *more, *packs)), names


def with_parameter_values(circuit: Circuit) -> Circuit:
    """`{r}` becomes the number behind it, so that a part can be measured, compared and drawn."""
    known = parameters(circuit.settings)
    used: set[str] = set()

    def number(found: re.Match[str]) -> str:
        value = calculate(found[1], known)
        if value is None:
            return found[0]
        used.update(name for name in re.findall(r"[a-z_]\w*", found[1].lower()) if name in known)
        return f"{value:.12g}"

    parts = tuple(part if part.kind in CHANGING else replace(
        part, value=_BRACES.sub(number, part.value), parameters={key: _BRACES.sub(number, value) for key, value in part.parameters.items()})
        for part in circuit.parts)
    if not used:
        return replace(circuit, parts=parts)
    values = ", ".join(f"{name} = {write_number(known[name])}" for name in sorted(used))
    return replace(circuit, parts=parts, replaced=(*circuit.replaced, f"The sheet uses circuit parameters. Their numbers are used here: {values}."))


def _shown(part: Part, names: Mapping[str, str]) -> str:
    """Multisim puts an `x` in front of a name, but not in front of an instrument's: `XCP1` uses the block `xxcp1_...`."""
    name = part.name if part.value.lower().startswith(f"x{part.name.lower()}") else part.name[1:]
    return names.get(name.lower(), name.upper())


def _as_sources(parts: Iterable[Part], texts: Mapping[str, str], names: Mapping[str, str]) -> tuple[list[Part], list[str]]:
    """A function generator is one source on each side of its common pin. Only the sides in use are kept."""
    found: list[Part] = []
    notes = []
    for part in parts:
        waves = _GENERATOR.fullmatch(texts.get(part.value.lower(), "")) if part.kind == "X" else None
        if waves is None:
            found.append(part)
            continue
        minus, common, plus = part.nodes
        sides = [side for side, pin in ((("", (plus, common), waves[1]), plus), (("N", (common, minus), waves[2]), minus)) if "_open_" not in pin.lower()]
        if "_open_" in common.lower():  # Both sides in one line, or nothing at all.
            sides = [(ending, tuple(f"{part.name}_common" if node == common else node for node in nodes), wave) for ending, nodes, wave in sides] if len(sides) == 2 else []
        found += [Part(f"V{part.name}{ending}", nodes, wave, {}) for ending, nodes, wave in sides]
        notes.append(f"The function generator {_shown(part, names)} is read as a voltage source with the same signal.")
    return found, notes


def _without_current_probes(
    parts: Sequence[Part], texts: Mapping[str, str], sheet_nets: Collection[str], names: Mapping[str, str],
    settings: Iterable[str] = (),
) -> tuple[list[Part], list[str]]:
    """A current probe is a wire, unless its output drives something."""
    kept = list(parts)
    gone = []
    for probe in [part for part in parts if part.kind == "X" and _CURRENT_PROBE.fullmatch(texts.get(part.value.lower(), ""))]:
        probe = next(part for part in kept if part.name == probe.name)  # An earlier probe may have joined its nets.
        one, two, output = probe.nodes
        others = [part for part in kept if part is not probe]
        if any(output in part.nodes or _names_net(part.value, output) for part in others):
            continue
        stays, goes = (two, one) if two == "0" or one != "0" and one.lower() not in sheet_nets else (one, two)
        if any(_names_net(text, goes) for text in (*(part.value for part in others), *settings)):
            continue  # A formula needs this net.
        kept = [replace(part, nodes=tuple(stays if node == goes else node for node in part.nodes)) for part in others]
        gone.append(_shown(probe, names))
    return kept, [f"The current probe {', '.join(gone)} is read as a wire. The currents of all parts are measured without it."] if gone else []


def _names_net(text: str, net: str) -> bool:
    return bool(re.search(rf"\bv\((?:[^()]*,)?\s*{re.escape(net)}\s*[,)]", text, re.I))


def _single_resistors(
    parts: Iterable[Part], texts: Mapping[str, str], circuit: Circuit, names: Mapping[str, str]
) -> tuple[list[Part], list[str], dict[str, str]]:
    pins = {item.name.lower(): item.text.splitlines()[0].split()[2:] for item in circuit.subcircuits}
    taken = {*names, *(part.name[1:].lower() for part in circuit.parts)}
    found: list[Part] = []
    notes: list[str] = []
    new: dict[str, str] = {}
    for part in parts:
        block = part.value.lower()
        rows = _pack(texts.get(block, ""), pins.get(block, ())) if part.kind == "X" else []
        name = _shown(part, names)
        singles = {f"{name}{letter}".lower(): f"{name}{letter}" for letter, _ in zip(ascii_uppercase, rows)}  # Multisim refuses `R1_1`.
        if not rows or len(singles) < len(rows) or singles.keys() & taken or len(part.nodes) != len(pins[block]):
            found.append(part)
            continue
        net_at = dict(zip(pins[block], part.nodes))
        wired, loose = [], []
        for single, (first, second, ohms) in zip(singles.values(), rows):
            if all("_open_" in net_at[pin].lower() for pin in (first, second)):
                loose.append(single)  # The simulator cannot work with a resistor that floats.
                continue
            wired.append(single)
            found.append(Part(f"R{single}", (net_at[first], net_at[second]), ohms, {}))
        new |= singles
        notes.append(_about_pack(name, wired, loose))
    return found, notes, new


def _about_pack(name: str, wired: Sequence[str], loose: Sequence[str]) -> str:
    if not wired:
        return f"The resistor pack {name} is left out, because nothing is wired to it."
    left_out = f" Left out, because nothing is wired to them: {', '.join(loose)}." if loose else ""
    return f"The resistor pack {name} is read as single resistors, {', '.join(wired)}.{left_out}"


def _pack(text: str, pins: Sequence[str]) -> list[tuple[str, str, str]]:
    """The resistors of a block that holds nothing else, each between two of its pins."""
    rows = [_RESISTOR.fullmatch(line) for line in text.splitlines()]
    if len(rows) < FEWEST_IN_A_PACK or not all(row and row[1] in pins and row[2] in pins for row in rows):
        return []
    return [(row[1], row[2], row[3]) for row in rows if row]
