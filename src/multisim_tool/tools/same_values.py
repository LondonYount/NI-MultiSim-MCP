# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Compare the values that were asked for with what Multisim simulates."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace

from ..draw import Wanted, sheet_parts
from ..netlist import Circuit
from ..parts.kinds import OPAMP_MODELS
from ..parts.values import DEFAULTS

CLOSE = 1e-4


def wrong_values(parts: Sequence[Wanted], made: Circuit) -> list[str]:
    """Every value that differs, in words."""
    drawn = {part.name.lower(): part for part in sheet_parts(made)}
    found = []
    for part in map(_as_simulated, parts):
        its = drawn.get(part.name.lower())
        if its is None:
            found.append(f"{part.name} is missing.")
            continue
        is_known = part.kind != "op-amp" or its.number in OPAMP_MODELS.values()
        if part.number and its.number and is_known and not _same_number(part.number, its.number):
            found.append(f"{part.name} is a {its.number} instead of a {part.number}.")
        for name, value in part.values.items():
            now = its.values.get(name, 0.0 if name in ("ac", "ac_phase") else None)
            if isinstance(value, float) and isinstance(now, float) and abs(now - value) > CLOSE * abs(value):
                found.append(f"{part.name}: {name} is {now:g} instead of {value:g}.")
    return found


def unread_values(parts: Sequence[Wanted], made: Circuit) -> list[str]:
    """Values that the netlist does not show in a form we can compare."""
    drawn = {part.name.lower(): part for part in sheet_parts(made)}
    return [f"{part.name}: {name}" for part in map(_as_simulated, parts) for name in part.values
            if name not in drawn[part.name.lower()].values and part.values[name]]


def _as_simulated(part: Wanted) -> Wanted:
    """Multisim simulates clock and triangle sources as pulses."""
    if not part.values or not part.kind.startswith(("clock ", "triangle ")):
        return part
    its = {name: float(value) for name, value in {**DEFAULTS[part.kind], **part.values}.items()}
    pulse = _of_triangle(its) if part.kind.startswith("triangle ") else _of_clock(its, part.kind.split()[1])
    return replace(part, values=pulse)


def _of_clock(its: Mapping[str, float], unit: str) -> dict[str, float]:
    period = 1 / its["frequency"]
    return {"low": 0.0, "high": its[unit], "rise": its["rise"], "fall": its["fall"], "width": its["duty"] / 100 * period, "period": period}


def _of_triangle(its: Mapping[str, float]) -> dict[str, float]:
    return {"low": its["offset"], "high": its["offset"] + its["amplitude"], "delay": its["delay"],
            "rise": its["period"] - its["fall"], "fall": its["fall"], "period": its["period"]}


def _same_number(first: str, second: str) -> bool:
    one, two = (re.sub(r"\W", "", text).upper() for text in (first, second))
    if second in OPAMP_MODELS.values():  # Packages of the same type share a model.
        one, two = (re.match(r"[A-Z]*\d*", text)[0] for text in (one, two))
    return one.startswith(two) or two.startswith(one)
