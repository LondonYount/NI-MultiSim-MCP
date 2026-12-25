# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Threshold and k of a real MOSFET, measured the way you would on a bench: gate and drain joined, at two currents."""

from __future__ import annotations

import math
from pathlib import Path

from ..connection import workspace
from ..draw import Wanted, draw
from ..draw.request import GROUND
from ..parts import Library
from ..simulate import OperatingPoint, SimulationError, export_netlist, simulate
from .verify import with_part_values

SUPPLY = 12.0
RESISTORS = (10e3, 2.5e3)  # Roughly 1 mA and 4 mA.


def square_law(first: tuple[float, float], second: tuple[float, float]) -> tuple[float, float]:
    """Threshold and k from two pairs of gate voltage and current: sqrt(2*I/k) = VGS - VT."""
    (v1, i1), (v2, i2) = first, second
    if not (0 < i1 < i2 and 0 < v1 < v2):
        raise SimulationError("The transistor does not turn on as a MOSFET should, so its threshold cannot be measured.")
    slope = (math.sqrt(i2) - math.sqrt(i1)) / (v2 - v1)
    return v1 - math.sqrt(i1) / slope, 2 * slope**2


def threshold_and_k(library: Library, kind: str, number: str) -> tuple[float, float]:
    is_n = kind == "nmos"
    parts = [
        Wanted("V1", "dc voltage", {"1": "VDD", "2": GROUND}, values={"voltage": SUPPLY}),
        Wanted("R1", "resistor", {"1": "VDD", "2": "gate"} if is_n else {"1": "gate", "2": GROUND}, values={"resistance": RESISTORS[0]}),
        Wanted("M1", kind, {"D": "gate", "G": "gate", "S": GROUND if is_n else "VDD"}, number)]
    with workspace() as folder:
        sheet = Path(folder, "bench.ms14")
        draw(library, parts, sheet, seeds=1)
        circuit = export_netlist(library.multisim, sheet)
    gate = next(net for net in circuit.nodes if net.lower() == "gate")
    points = []
    for ohms in RESISTORS:
        volts = simulate(library.multisim, with_part_values(circuit, {"R1": ohms}), OperatingPoint())[f"V({gate})"][0]
        across = SUPPLY - volts if is_n else volts
        points.append((SUPPLY - across, across / ohms))
    return square_law(*points)


__all__ = ["square_law", "threshold_and_k"]
