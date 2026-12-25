# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Values that were perhaps misread from a picture. They are only reported, never changed."""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping

from ..design.sums import SERIES, engineering
from ..netlist import Circuit, NetlistError, Part, read_number

LIMITS = {"R": (1.0, 22e6, "ohm"), "C": (1e-12, 0.1, "F"), "L": (1e-9, 10.0, "H")}
LOW_WITH_OP_AMP, OTHERS = 100.0, 3_000.0  # Ohm. An op-amp cannot drive small resistors.
MOST_WATTS = 5.0
MOST_AMPS = 5.0


def unlikely_values(circuit: Circuit, power: Mapping[str, Mapping[str, float]]) -> list[str]:
    """One line for each value that deserves a second look. `power` has the current and power of each part."""
    sizes = {part.name: size for part in circuit.parts if part.kind in LIMITS and (size := _size(part)) is not None}
    kinds = {part.name: part.kind for part in circuit.parts}
    ohms = [size for name, size in sizes.items() if kinds[name] == "R"]
    has_op_amp = any(part.kind == "X" for part in circuit.parts) and len(ohms) > 2 and statistics.median(ohms) >= OTHERS
    lines = []
    for name, size in sizes.items():
        least, most, unit = LIMITS[kinds[name]]
        text = f"{name} = {engineering(size, unit)}"
        watts = power.get(name, {}).get("w", 0.0)
        if not least <= size <= most:
            lines.append(f"{text} is outside the usual range. Perhaps the prefix was misread.")
        elif watts > MOST_WATTS:
            lines.append(f"{text} would take {watts:.3g} W. Perhaps the prefix was misread.")
        elif kinds[name] == "R" and has_op_amp and size < LOW_WITH_OP_AMP:
            lines.append(f"{text} is small next to an op-amp, and the other resistors are much larger.")
        elif kinds[name] == "R" and not is_usual(size):
            lines.append(f"{text} is not a standard value. Perhaps a digit was misread.")
    for part in circuit.parts:
        amps = abs(power.get(part.name, {}).get("a", 0.0))
        if part.kind == "V" and amps > MOST_AMPS:
            lines.append(f"{part.name} delivers {amps:.3g} A. Perhaps a value or a connection was misread.")
    return lines


def is_usual(size: float) -> bool:
    """Standard values of 1% and 5%, and the round numbers of textbooks such as 2k, 25k or 50k."""
    digits = size / 10 ** math.floor(math.log10(size) + 1e-9)
    if any(abs(digits - step) < 1e-6 for step in SERIES["E24"]):
        return True
    if abs(digits * 2 - round(digits * 2)) < 1e-6:  # 1, 1.5, 2, 2.5 ...
        return True
    return any(abs(digits - round(10 ** (i / 96), 2)) < 1e-6 for i in range(96))


def _size(part: Part) -> float | None:
    try:
        size = read_number(part.value.split()[0])
    except (NetlistError, ValueError, IndexError):
        return None
    return size if size > 0 else None
