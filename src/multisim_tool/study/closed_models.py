# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""gm, output resistance and region of a MOSFET whose maker's model hides them.

Copies of the part are held at the voltages it has in the circuit, a little apart from each other. How the current
changes between them is gm and 1/ro.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from ..connection import Multisim
from ..draw.request import Wanted
from ..netlist import Circuit, Part
from ..simulate import OperatingPoint, Result, SimulationError, simulate

STEP = 2e-3  # Volt.
FAINT = 1e-7  # Ampere. Below this the part is off.
# Copy -> how far its gate and drain are moved.
COPIES = {"a": (STEP, 0.0), "b": (-STEP, 0.0), "c": (0.0, STEP), "d": (0.0, -STEP), "e": (0.0, 0.0)}


def closed_mosfets(multisim: Multisim, circuit: Circuit, parts: Sequence[Wanted], bias: Result) -> dict[str, dict[str, Any]]:
    """By the name on the sheet. Parts that cannot be measured are left out."""
    kinds = {part.name.lower(): part for part in parts if part.kind in ("nmos", "pmos")}
    found = {}
    for part in circuit.parts:
        wanted = kinds.get(part.name[1:].lower()) if part.kind == "X" else None
        if wanted is None or len(part.nodes) != 3:
            continue
        volts = [0.0 if net == "0" else bias[f"V({net})"][0] for net in part.nodes]
        try:
            found[wanted.name] = _measured(multisim, circuit, part, volts, -1 if wanted.kind == "pmos" else 1)
        except SimulationError:
            continue
    return found


def _measured(multisim: Multisim, circuit: Circuit, part: Part, volts: Sequence[float], sign: int) -> dict[str, Any]:
    drain, gate, source = volts
    bench: list[Part] = []
    for name, (at_gate, at_drain) in COPIES.items():
        nodes = (f"d{name}", f"g{name}", "0")
        bench += [replace(part, name=f"X{name}", nodes=nodes), Part(f"VG{name}", (nodes[1], "0"), f"dc {gate - source + at_gate!r}"),
                  Part(f"VD{name}", (nodes[0], "0"), f"dc {drain - source + at_drain!r}")]
    result = simulate(multisim, replace(circuit, parts=tuple(bench)), OperatingPoint())
    amps = {name: -result[f"I(VD{name})"][0] for name in COPIES}
    return figures(amps, sign * (gate - source), sign * (drain - source))


def figures(amps: Mapping[str, float], vgs: float, vds: float) -> dict[str, Any]:
    """In saturation 2*ID/gm is the overdrive. In the triode region it is larger than VDS, so one test tells both apart."""
    current = abs(amps["e"])
    gm = abs(amps["a"] - amps["b"]) / (2 * STEP)
    siemens = abs(amps["c"] - amps["d"]) / (2 * STEP)
    over = 2 * current / gm if gm else 0.0
    region = "off" if current < FAINT or not gm else "saturation" if vds >= over else "triode"
    return {"id": current, "vgs": vgs, "vds": vds, "vth": vgs - over if region == "saturation" else None, "gm": gm, "vbs": 0.0,
            "ro_ohm": 1 / siemens if siemens > 1e-11 else None, "region": region}
