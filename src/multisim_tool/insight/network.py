# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Small-signal circuit math: what a signal sees at any net, worked out without Multisim.

Supplies are ground for signals, transistors are their gm, op-amps a very large gain.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..draw.request import GROUND, Wanted, is_open

STIFF = 1e6  # Siemens of a voltage source.
LEAK = 1e-13  # Keeps loose nets solvable.
OPAMP_PULL = 1e9  # Ampere per volt into 1 kS: an open-loop gain of a million.
NO_PATH = 1e11  # Ohm. More than this means nothing is connected.
_SIZE = {"resistor": "resistance", "capacitor": "capacitance", "polarized capacitor": "capacitance", "inductor": "inductance"}


@dataclass(frozen=True)
class Device:
    """A transistor for small signals. `beta` is infinite for a MOSFET."""

    gm: float
    beta: float = math.inf
    go: float = 0.0  # Siemens between top and bottom. By hand it is left out.


class Network:
    def __init__(self, parts: Sequence[Wanted], devices: Mapping[str, Device], hertz: complex) -> None:
        """`hertz` may be complex, for s = 2j*pi*hertz. 0 leaves capacitors open and shorts coils."""
        self.parts = {part.name: part for part in parts}
        self.devices = devices
        self.hertz = hertz

    def impedance(self, net: str, without: Sequence[str] = (), other: str = GROUND) -> complex:
        """What hangs between two nets, with some parts taken out."""
        volts = self._solve({net: 1.0, other: -1.0}, without)
        return volts.get(net, 0) - volts.get(other, 0)

    def driven(self, source: str, scaled: Mapping[str, float] | None = None, without: Sequence[str] = (),
               pivots: list[complex] | None = None) -> dict[str, complex]:
        """Every net's signal when the source gives 1 V. `scaled` multiplies part values."""
        plus, minus = (self.parts[source].nets[pin] for pin in ("1", "2"))
        return self._solve({plus: STIFF, minus: -STIFF}, without, scaled, pivots=pivots)

    def solved(self, source: str) -> tuple[dict[str, complex], complex, float]:
        """Like `driven`, with the determinant of the network as a number of size 1 times e to a power."""
        pivots: list[complex] = []
        volts = self.driven(source, pivots=pivots)
        head = 1 + 0j
        for pivot in pivots:
            head *= pivot / abs(pivot)
        return volts, head, sum(math.log(abs(pivot)) for pivot in pivots)

    def fed_back(self, opamp: str) -> tuple[float, float]:
        """How much of an op-amp's output returns to its minus and plus input."""
        nets = self.parts[opamp].nets
        volts = self._solve({nets["OUT"]: STIFF}, (opamp,), stiff_net=nets["OUT"])
        return tuple((volts.get(nets[pin], 0) / (volts.get(nets["OUT"]) or 1)).real for pin in ("IN-", "IN+"))

    def _solve(self, pushed: Mapping[str, float], without: Sequence[str] = (), scaled: Mapping[str, float] | None = None,
               stiff_net: str = "", pivots: list[complex] | None = None) -> dict[str, complex]:
        nets = sorted({net for part in self.parts.values() for net in part.nets.values()} - {GROUND})
        place = {net: number for number, net in enumerate(nets)}
        size = len(nets)
        rows = [[0j] * (size + 1) for _ in nets]

        def join(a: str, b: str, siemens: complex) -> None:
            steer(a, b, a, b, siemens)

        def steer(a: str, b: str, plus: str, minus: str, siemens: complex) -> None:
            """A current from a to b, set by the voltage between plus and minus."""
            for net, sign in ((a, 1), (b, -1)):
                for control, its in ((plus, 1), (minus, -1)):
                    if net in place and control in place:
                        rows[place[net]][place[control]] += sign * its * siemens

        for net in nets:
            join(net, GROUND, LEAK)
        if stiff_net:
            join(stiff_net, GROUND, STIFF)
        for part in self.parts.values():
            if part.name not in without:
                self._add(part, join, steer, (scaled or {}).get(part.name, 1.0))
        for net, amps in pushed.items():
            if net in place:
                rows[place[net]][size] += amps
        return dict(zip(nets, _eliminate(rows, pivots)))

    def _add(self, part: Wanted, join, steer, scale: float) -> None:
        kind, nets = part.kind, part.nets
        if kind in _SIZE:
            value = float(part.values[_SIZE[kind]]) * scale
            turning = 2j * math.pi * self.hertz * value
            admittance = {"resistor": 1 / max(value, 1e-6) if kind == "resistor" else 0, "inductor": 1 / turning if turning else STIFF}.get(kind, turning)
            join(nets["1"], nets["2"], admittance)
        elif kind.endswith("voltage") and len(nets) == 2:
            join(*nets.values(), STIFF)
        elif kind == "op-amp" and {"IN+", "IN-", "OUT"} <= nets.keys():
            join(nets["OUT"], GROUND, 1e3)
            steer(nets["OUT"], GROUND, nets["IN-"], nets["IN+"], OPAMP_PULL)
        elif part.name in self.devices:
            top, control, bottom = terminals(part)
            device = self.devices[part.name]
            steer(top, bottom, control, bottom, device.gm)
            join(control, bottom, device.gm / device.beta)
            join(top, bottom, device.go)


def terminals(part: Wanted) -> tuple[str, str, str]:
    """Collector, base, emitter, or drain, gate, source."""
    nets = part.nets
    return (nets["C"], nets["B"], nets["E"]) if "B" in nets else (nets["D"], nets["G"], nets["S"])


def _eliminate(rows: list[list[complex]], pivots: list[complex] | None = None) -> list[complex]:
    """`pivots` receives the numbers whose product is the determinant."""
    size = len(rows)
    for column in range(size):
        best = max(range(column, size), key=lambda row: abs(rows[row][column]))
        rows[column], rows[best] = rows[best], rows[column]
        swapped = -1 if best != column else 1
        head = rows[column]
        if not head[column]:  # Loose parts that only touch each other.
            head[column] = LEAK
        if pivots is not None:
            pivots.append(swapped * head[column])
        for row in rows[column + 1:]:
            if row[column]:
                factor = row[column] / head[column]
                for at in range(column, size + 1):
                    row[at] -= factor * head[at]
    found = [0j] * size
    for row in range(size - 1, -1, -1):
        rest = sum(rows[row][at] * found[at] for at in range(row + 1, size))
        found[row] = (rows[row][size] - rest) / rows[row][row]
    return found


__all__ = ["Device", "Network", "NO_PATH", "is_open", "terminals"]
