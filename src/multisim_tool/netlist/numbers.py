# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""SPICE numbers: `4.7k`, `10u`, `1Meg`."""

from __future__ import annotations

import math
import re

SCALES = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "mil": 25.4e-6, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}
PREFIXES = {12: "T", 9: "G", 6: "Meg", 3: "k", 0: "", -3: "m", -6: "u", -9: "n", -12: "p", -15: "f"}

_NUMBER = re.compile(r"([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(t|g|meg|k|mil|m|u|n|p|f)?[a-zΩ°%]*", re.I)


def read_number(text: str) -> float:
    """`4.7kOhm` -> 4700.0. Letters after the scale are a unit and are ignored."""
    clean = text.strip().replace("µ", "u").replace("μ", "u")
    match = _NUMBER.fullmatch(clean)
    if match is None:
        raise ValueError(f"'{text}' is not a number.")
    value = float(match[1]) * SCALES.get((match[2] or "").lower(), 1.0)
    if not math.isfinite(value):
        raise ValueError(f"'{text}' is too large.")
    return value


def write_number(value: float, digits: int = 6) -> str:
    """4700 -> `4.7k`. Uses only prefixes SPICE understands."""
    if value == 0:
        return "0"
    if not math.isfinite(value):
        raise ValueError(f"{value} cannot be written as a SPICE number.")
    rounded = float(f"{value:.{digits}g}")
    power = min(max(math.floor(math.log10(abs(rounded)) / 3) * 3, -15), 12)
    return f"{rounded / 10**power:.{digits}g}{PREFIXES[power]}"
