# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""How a topic is written down: the idea, its equations, and what people get wrong."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Symbol:
    meaning: str
    unit: str = ""
    usual: float | None = None  # Used when nobody gives another value.


@dataclass(frozen=True)
class Equation:
    text: str  # Such as "fc = 1/(2*pi*R*C)".
    says: str = ""


@dataclass(frozen=True)
class Test:
    """A condition such as VCE > VCEsat, and what follows from it."""
    left: str
    right: str
    if_larger: str
    if_smaller: str


@dataclass(frozen=True)
class Topic:
    name: str
    words: str  # Other words people search for.
    idea: str
    equations: tuple[Equation, ...]
    symbols: Mapping[str, Symbol]
    tests: tuple[Test, ...] = ()
    leaves_out: str = ""
    mistakes: tuple[str, ...] = ()
    circuit: str = ""  # A circuit of design_circuit to try it with.
    see: tuple[str, ...] = field(default=())
