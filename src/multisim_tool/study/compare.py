# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Are two circuits the same? Compares wiring, values and simulated voltages."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from types import MappingProxyType

from ..connection import Multisim
from ..netlist import Circuit, Part, read_number
from ..simulate import AcSweep, OperatingPoint, Result, SimulationError, simulate
from .complete import lost_texts

Pin = tuple[str, int]
DC_LIMIT, AC_LIMIT = 2e-3, 1e-2
SMALLEST = 1e-3  # Volt. Smaller differences do not count.
_AC_SIZE = re.compile(r"(?:^|\s)ac(?:\s+([-+]?[\d.]\S*))?(?=\s|$)", re.I)  # `ac` without a number means a size of 1.
_ZERO = re.compile(r"[-+]?0*\.?0*(e[-+]?\d+)?[a-z]*", re.I)


class NoStateToCompare(SimulationError):
    """The first circuit has logic and no DC solution, such as a latch that only holds. Only its wiring and values are the same."""


def compares_ac(circuit: Circuit) -> bool:
    """Whether a source has an AC size. Without one every AC result is 0, and that proves nothing."""
    sizes = [found[1] for part in circuit.parts if part.kind in "VI" and (found := _AC_SIZE.search(part.value))]
    return any(size is None or not _ZERO.fullmatch(size) for size in sizes)


def differences(multisim: Multisim, first: Circuit, second: Circuit, with_ac: bool = True,
                renamed: Mapping[str, str] = MappingProxyType({}), wiring: Circuit | None = None) -> list[str]:
    """What differs, in plain words. Net names do not matter. Empty means the same.

    `renamed` gives the lower-case names that parts of the first circuit have in the second.
    `wiring` is the first circuit with equal supplies joined; the voltages are still those of the first itself.
    """
    found = wiring_differences(wiring or first, second, renamed) + value_differences(first, second, renamed)
    if found:
        return found  # The voltages would only repeat it.
    others = _pins(second)
    pins = {pin: net for pin, net in _pins(first, renamed).items() if pin in others}
    try:
        one = simulate(multisim, first, OperatingPoint())
    except SimulationError as error:
        if any(block.name.lower().startswith("logic_") for block in first.subcircuits):
            raise NoStateToCompare(str(error)) from error
        raise
    two = simulate(multisim, second, OperatingPoint())
    found += _voltages("DC", pins, others, one, two, DC_LIMIT)
    if with_ac and compares_ac(first):
        sweep = AcSweep(10, 1e7, 1)
        one, two = (simulate(multisim, circuit, sweep) for circuit in (first, second))
        found += _voltages("AC", pins, others, one, two, AC_LIMIT)
    return found


def wiring_differences(first: Circuit, second: Circuit, renamed: Mapping[str, str] = MappingProxyType({})) -> list[str]:
    shown = {_name(part): part.name.removeprefix("X") if part.kind == "X" else part.name for part in (*second.parts, *first.parts)}
    shown |= {renamed[name]: text for name, text in shown.items() if name in renamed}
    pins, others = _pins(first, renamed), _pins(second)
    if missing := {name for name, _ in pins} ^ {name for name, _ in others}:
        return [f"Only one of the two has {shown[name]}." for name in sorted(missing)]
    if pins.keys() != others.keys():
        names = sorted({name for name, _ in pins.keys() ^ others.keys()})
        return [f"{shown[name]} has a different number of pins." for name in names]
    groups, theirs = _groups(pins), _groups(others)
    return [f"These pins are joined in only one of the two: {', '.join(f'{shown[name]}.{number + 1}' for name, number in sorted(group))}."
            for group in sorted(groups ^ theirs, key=sorted)]


def value_differences(first: Circuit, second: Circuit, renamed: Mapping[str, str] = MappingProxyType({})) -> list[str]:
    others = {_name(part): part for part in second.parts}
    found = []
    for part in first.parts:
        if part.kind in "RCL" and (other := others.get(renamed.get(_name(part), _name(part)))):
            mine, its = read_number(part.value.split()[0]), read_number(other.value.split()[0])
            if abs(mine - its) > 1e-4 * abs(mine):
                found.append(f"{part.name} is {part.value} in one and {other.value} in the other.")
    return found


def left_behind(first: Circuit, second: Circuit, renamed: Mapping[str, str] = MappingProxyType({})) -> list[str]:
    """What equal voltages do not show, such as an initial condition or a temperature coefficient."""
    others = _pins(second)
    nets = {net.lower(): others[pin].lower() for pin, net in _pins(first, renamed).items() if pin in others}
    return lost_texts(first, second, nets, renamed)


def _name(part: Part) -> str:
    return (part.name[1:] if part.kind == "X" else part.name).lower()


def _pins(circuit: Circuit, renamed: Mapping[str, str] = MappingProxyType({})) -> dict[Pin, str]:
    return {(renamed.get(_name(part), _name(part)), number): net for part in circuit.parts for number, net in enumerate(part.nodes)}


def _groups(pins: Mapping[Pin, str]) -> set[frozenset[Pin]]:
    nets: dict[str, set[Pin]] = {}
    for pin, net in pins.items():
        nets.setdefault(net, set()).add(pin)
    return {frozenset(group) for net, group in nets.items() if "_open_" not in net}


def _voltages(
    what: str, pins: Mapping[Pin, str], others: Mapping[Pin, str], one: Result, two: Result, limit: float
) -> list[str]:
    found = []
    for net, other in dict.fromkeys((net, others[pin]) for pin, net in pins.items()):
        if "0" in (net, other) or "_open_" in net:
            continue
        gap, pair = _largest_gap(one[f"V({net})"], two[f"V({other})"], limit)
        if gap:
            found.append(f"{what} at net {net}: {abs(pair[0]):.5g} V in one, {abs(pair[1]):.5g} V in the other.")
    return found


def _largest_gap(first: Iterable[complex], second: Iterable[complex], limit: float) -> tuple[float, tuple[complex, complex]]:
    pairs = [(abs(a - b), (a, b)) for a, b in zip(first, second) if abs(a - b) > max(limit * abs(a), SMALLEST * limit * 10)]
    return max(pairs, key=lambda item: item[0], default=(0.0, (0j, 0j)))
