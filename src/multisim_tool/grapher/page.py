# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""What should stand on a Grapher page."""

from __future__ import annotations

from dataclasses import dataclass

from .run import Run

MOST_CURVES = 12


@dataclass(frozen=True)
class Curve:
    formula: str  # In the simulator's language, such as `db($out/$in)`.
    label: str


@dataclass(frozen=True)
class Page:
    title: str
    netlist: str
    commands: tuple[str, ...]  # For the simulator, in this order.
    curves: tuple[Curve, ...]
    left: str  # Text at the left axis.
    bottom: str = ""  # Empty: what the Grapher writes itself.
    cursors: tuple[float, ...] = ()  # At most two places on the bottom axis.
    runs: tuple[Run, ...] = ()  # What each run of a sweep must give, in the order of the commands.

    def __post_init__(self) -> None:
        if not self.curves:
            raise ValueError("The Grapher needs at least one curve.")
        if len(self.curves) > MOST_CURVES:
            raise ValueError(f"The Grapher page fits {MOST_CURVES} curves; these are {len(self.curves)}.")
        if len(self.cursors) > 2:
            raise ValueError("The Grapher has two cursors.")
