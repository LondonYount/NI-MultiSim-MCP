# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Circuits with nets that nothing ties to ground, such as the pin of a part without a wire.

Multisim stops at them with "singular matrix". NI's manual gives the remedy RSHUNT: a very large resistor from
every net to ground, usually 1e12 ohms and none by default. It is only used here after that error, and always told.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace

from ..connection import Multisim
from ..netlist import Circuit
from .analyses import Analysis, OperatingPoint
from .result import Result
from .run import SimulationError, safe_names, simulate

USUAL_OHMS = 1e12  # NI: lower values can be comparable to real parts and spoil the result.
OTHER_OHMS = 1e11  # To find voltages that only exist because of the added resistors.
SAME = 0.01  # Such a voltage changes by a factor of ten between the two.
SMALL_VOLTS = 1e-3
MOST_NAMES = 6
_NAMED = re.compile(r"check nodes? (.+?)\. ensure", re.I)


def simulate_loose(
    multisim: Multisim, circuit: Circuit, analysis: Analysis, temperature: float | None = None,
) -> tuple[Result, Circuit, list[str]]:
    """The result, the circuit it belongs to, and what the user must know about it."""
    try:
        return simulate(multisim, circuit, analysis, temperature), circuit, []
    except SimulationError as error:
        if "singular matrix" not in str(error).lower():
            raise
        first = error
    helped = tied(circuit)
    try:
        result = simulate(multisim, helped, analysis, temperature)
    except SimulationError:
        raise first from None  # The first message names the real cause.
    names = loose_nets(str(first), safe_names(circuit))
    notes = [f"Nothing ties {_listed(names) or 'a net'} to ground, and Multisim refuses such a circuit. For this result a resistor of 1 TΩ "
             "was added from every net to ground (NI's option RSHUNT). Check whether a wire is missing."]
    if isinstance(analysis, OperatingPoint) and (vague := _vague(multisim, circuit, result, temperature)):
        notes.append(f"The voltage at {_listed(vague)} has no meaning: it only comes from the added resistors.")
    return result, helped, notes


def tied(circuit: Circuit, ohms: float = USUAL_OHMS) -> Circuit:
    return replace(circuit, settings=(*circuit.settings, f".options rshunt={ohms:g}"))


def loose_nets(said: str, safe: Mapping[str, str]) -> list[str]:
    """The nets that the simulator names, spelled as in the circuit."""
    ours = {plain: name for name, plain in safe.items()}
    names = (name.strip() for found in _NAMED.findall(said) for name in found.split(" and "))
    return list(dict.fromkeys(ours.get(name.lower(), name) for name in names))


def _vague(multisim: Multisim, circuit: Circuit, result: Result, temperature: float | None) -> list[str]:
    try:
        other = simulate(multisim, tied(circuit, OTHER_OHMS), OperatingPoint(), temperature)
    except SimulationError:
        return []
    found = []
    for net in circuit.nodes:
        key = f"V({net})"
        if key in result.traces and key in other.traces:
            one, two = result.traces[key][0], other.traces[key][0]
            if abs(one - two) > SAME * max(abs(one), abs(two), SMALL_VOLTS):
                found.append(net)
    return found


def _listed(names: list[str]) -> str:
    more = len(names) - MOST_NAMES
    return ", ".join(names[:MOST_NAMES]) + (f" and {more} more" if more > 0 else "")
