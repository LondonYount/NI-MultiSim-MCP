# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""The analyses Multisim's simulator can run on a netlist."""

from __future__ import annotations

from dataclasses import dataclass

MOST_POINTS = 500_000


@dataclass(frozen=True)
class OperatingPoint:
    """All DC voltages, plus currents, power and small-signal values of parts."""

    plot = "DC Operating Point"

    @property
    def commands(self) -> list[str]:
        return ["op"]


@dataclass(frozen=True)
class DcSweep:
    source: str
    start: float
    stop: float
    step: float
    plot = "DC Transfer Characteristic"

    @property
    def commands(self) -> list[str]:
        if self.step == 0 or (self.stop - self.start) / self.step < 0:
            raise ValueError("The step must lead from start to stop.")
        _limit((self.stop - self.start) / self.step)
        return [f"dc {self.source} {self.start!r} {self.stop!r} {self.step!r}"]


@dataclass(frozen=True)
class AcSweep:
    start: float = 1.0
    stop: float = 1e8
    points: int = 50  # Per decade.
    plot = "AC Analysis"

    @property
    def commands(self) -> list[str]:
        return [f"ac {_decades(self.start, self.stop, self.points)}"]


@dataclass(frozen=True)
class Transient:
    duration: float
    step: float | None = None  # Longest step; also how fine the result is.
    start: float = 0.0
    plot = "Transient Analysis"

    @property
    def commands(self) -> list[str]:
        step = self.step or self.duration / 1000
        if not 0 <= self.start < self.duration or step <= 0:
            raise ValueError("A transient needs a positive step and a start before its end.")
        _limit(self.duration / step)
        return [f"tran {step!r} {self.duration!r} {self.start!r} {step!r}"]


@dataclass(frozen=True)
class Noise:
    """Noise density over frequency, in total and per part."""

    output: str
    source: str
    start: float = 1.0
    stop: float = 1e6
    points: int = 10
    plot = "Noise Spectral Density Curves - V/sqrt(Hz) or A/sqrt(Hz)"

    @property
    def commands(self) -> list[str]:
        sweep = _decades(self.start, self.stop, self.points)
        return ["op", f"noise v({_net(self.output)}) {self.source} {sweep} 1"]


@dataclass(frozen=True)
class TransferFunction:
    """DC gain, input resistance and output resistance. Capacitors are open."""

    output: str
    source: str
    plot = "Transfer Function"

    @property
    def commands(self) -> list[str]:
        return ["op", f"tf v({_net(self.output)}) {self.source}"]


@dataclass(frozen=True)
class Sensitivity:
    """How much a DC voltage moves when each part or model value changes."""

    output: str
    plot = "Sensitivity Analysis"

    @property
    def commands(self) -> list[str]:
        return [f"sens v({_net(self.output)})"]


Analysis = OperatingPoint | DcSweep | AcSweep | Transient | Noise | TransferFunction | Sensitivity


def _net(name: str) -> str:
    # With capitals the simulator finds a different, empty net and says nothing.
    return f"${name.lower()}"


def _decades(start: float, stop: float, points: int) -> str:
    if not 0 < start < stop or points < 1:
        raise ValueError("A frequency sweep needs 0 < start < stop and at least 1 point.")
    return f"dec {int(points)} {start!r} {stop!r}"


def _limit(points: float) -> None:
    if points > MOST_POINTS:
        raise ValueError(f"That is {points:.0f} points. The most allowed is {MOST_POINTS}.")
