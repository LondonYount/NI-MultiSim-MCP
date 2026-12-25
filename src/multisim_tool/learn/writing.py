# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Short ways to write topics."""

from __future__ import annotations

from .topic import Equation, Symbol, Test

VT = "VT: thermal voltage at room temperature | V | 0.025"
VBE = "VBE: base-emitter voltage while conducting (emitter-base for a PNP) | V | 0.7"
BETA = "beta: current gain IC/IB | | 100"


def symbols(*lines: str) -> dict[str, Symbol]:
    """Lines such as "R: resistance | ohm | 1000". The last part is the usual value."""
    found = {}
    for line in lines:
        name, rest = line.split(":", 1)
        meaning, unit, usual = ([part.strip() for part in rest.split("|")] + ["", ""])[:3]
        found[name.strip()] = Symbol(meaning, unit, float(usual) if usual else None)
    return found


def equations(*lines: str) -> tuple[Equation, ...]:
    """Lines such as "V = I*R; Ohm's law"."""
    return tuple(Equation(*(part.strip() for part in line.split(";", 1))) for line in lines)


def test(left: str, right: str, if_larger: str, if_smaller: str) -> Test:
    return Test(left, right, if_larger, if_smaller)
