# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Measure circuits whose point is the shape of a wave, or a steady voltage."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from ..connection import Multisim
from ..netlist import Circuit
from ..simulate import OperatingPoint, SimulationError, Transient, distortion, edges, simulate, wave
from .draft import Draft

SHOWN, STEPS = 6, 400  # Periods to measure, and points in each.
FLAT = 1e-3  # Volt. Less than this is no wave.

Numbers = dict[str, float | None]


def net_of(circuit: Circuit, name: str) -> str:
    return next(node for node in circuit.nodes if node.lower() == name.lower())


def nudged(circuit: Circuit, volts: dict[str, float]) -> Circuit:
    """Start some nets away from balance."""
    if not volts:
        return circuit
    starts = " ".join(f"v({net_of(circuit, net)})={value:g}" for net, value in volts.items())
    return replace(circuit, settings=(*circuit.settings, f".ic {starts}"))


def wave_numbers(multisim: Multisim, circuit: Circuit, draft: Draft) -> Numbers:
    """Size, frequency and duty cycle of the output after it has settled, and the input levels where it switches."""
    total = (draft.settle + SHOWN) / draft.hertz
    result = simulate(multisim, nudged(circuit, draft.nudge), Transient(total, 1 / draft.hertz / STEPS))
    begin = draft.settle / draft.hertz
    first = next(i for i, moment in enumerate(result.points) if moment >= begin)
    time, out = result.points[first:], result[f"V({net_of(circuit, draft.output)})"][first:]
    seen = wave(time, out)
    found: Numbers = {"high_v": seen.highest, "low_v": seen.lowest, "swing_v": seen.peak_to_peak, "amplitude_v": seen.peak_to_peak / 2, "mean_v": seen.mean}
    if seen.peak_to_peak < FLAT:
        return found
    ups, downs = edges(time, out)
    if len(ups) > 1:
        found["frequency_hz"] = hertz = (len(ups) - 1) / (ups[-1] - ups[0])
        falls = [next((down for down in downs if down > up), None) for up in ups[:-1]]
        widths = [fall - up for up, fall in zip(ups, falls) if fall is not None]
        found["duty_percent"] = 100 * hertz * sum(widths) / len(widths) if widths else None
        found["thd_percent"] = distortion(time, out, hertz).thd
    if any(part.name == "Vin" for part in circuit.parts) and "in" in {node.lower() for node in circuit.nodes}:
        into = result[f"V({net_of(circuit, 'in')})"][first:]
        for name, moments in (("low_threshold_v", ups), ("high_threshold_v", downs)):
            levels = [_at(time, into, moment) for moment in moments]
            found[name] = sum(levels) / len(levels) if levels else None
    return found


def _at(time: Sequence[float], values: Sequence[float], moment: float) -> float:
    after = next(i for i, point in enumerate(time) if point >= moment)
    if after == 0:
        return values[0]
    part = (moment - time[after - 1]) / (time[after] - time[after - 1])
    return values[after - 1] + part * (values[after] - values[after - 1])


def regulated(multisim: Multisim, circuit: Circuit, draft: Draft) -> Numbers:
    """The output at the usual, lowest and highest input, and without a load."""
    source = next(part for part in circuit.parts if part.name.lower() == "vin")
    volts = float(draft.parts["Vin"].values["voltage"])
    key = f"V({net_of(circuit, draft.output)})"

    def output(value: float, loaded: bool = True) -> float:
        parts = tuple(replace(part, value=f"dc {value:g}") if part is source else part for part in circuit.parts if loaded or part.name.lower() != "rl")
        try:
            return simulate(multisim, replace(circuit, parts=parts), OperatingPoint())[key][0]
        except KeyError:
            raise SimulationError("The output of the circuit was not found in the simulation.") from None

    usual = output(volts)
    low, high = (output(volts * (1 + sign * draft.input_change)) for sign in (-1, 1))
    return {"output_v": usual, "line_change_percent": 100 * abs(high - low) / usual, "output_without_load_v": output(volts, loaded=False)}
