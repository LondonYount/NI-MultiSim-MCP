# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Find out whether a circuit without a signal source runs by itself, and measure its wave."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..connection import Multisim
from ..draw.request import GROUND, Wanted
from ..netlist import Circuit
from ..simulate import Result, SimulationError, Transient, distortion, edges, last_periods, simulate, wave

NUDGE = 0.1  # Volt. A simulator has no noise to start from.
SPANS, FINE = 300, 30  # Time constants to simulate, and points in each.
GROWN, STEPS = 60, 200  # Periods until the wave has its full size, and points in each.
SHOWN = 6
SMALL = 0.02  # Volt. Less is no oscillation.
ACTIVE = {"555 timer", "comparator", "npn", "pnp", "nmos", "pmos", "n-jfet", "p-jfet"}
OUTPUTS = {"555 timer": ("OUT",), "npn": ("C",), "pnp": ("C",), "nmos": ("D",), "pmos": ("D",)}


@dataclass(frozen=True)
class Oscillation:
    summary: Mapping[str, Any]
    waves: Mapping[str, Mapping[str, float]]
    result: Result
    circuit: Circuit
    analysis: Transient


def oscillation(multisim: Multisim, circuit: Circuit, parts: Sequence[Wanted], supplies: Mapping[str, float]) -> Oscillation | None:
    """None when it settles, or when nothing in it could keep a wave going."""
    fixed = {GROUND, *supplies}
    if not any(_is_active(part) for part in parts) or not (start := _place_to_nudge(parts, fixed)):
        return None
    ready = replace(circuit, settings=(*circuit.settings, f".ic v({start})={NUDGE}"))
    outs = [net for net in _outputs(parts) if net not in fixed] or [start]
    for constant in _time_constants(parts, fixed):
        try:
            seen = simulate(multisim, ready, Transient(SPANS * constant, constant / FINE))
            if not (hertz := _frequency(seen, outs)):
                continue
            span = Transient((GROWN + SHOWN) / hertz, 1 / hertz / STEPS)
            result = simulate(multisim, ready, span)
        except SimulationError:
            continue
        if found := _described(result, outs, circuit, fixed, ready, span):
            return found
    return None


def _is_active(part: Wanted) -> bool:
    return part.kind in ACTIVE or part.kind.startswith("op-amp")


def _place_to_nudge(parts: Sequence[Wanted], fixed: set[str]) -> str:
    controls = {part.nets.get(pin) for part in parts if _is_active(part) for pin in ("IN+", "IN-", "THR", "TRI", "B", "G")}
    ends = [net for part in parts if part.kind == "capacitor" for net in part.nets.values() if net not in fixed]
    return next((net for net in ends if net in controls), ends[0] if ends else "")


def _outputs(parts: Sequence[Wanted]) -> list[str]:
    found = [part.nets.get(pin) for part in parts if _is_active(part)
             for pin in (("OUT",) if part.kind.startswith("op-amp") else OUTPUTS.get(part.kind, ("OUT",)))]
    return list(dict.fromkeys(net for net in found if net))


def _time_constants(parts: Sequence[Wanted], fixed: set[str]) -> list[float]:
    """R times C of every pair that shares a net: the shortest, the middle and the longest."""
    ohms = [(set(p.nets.values()) - fixed, float(p.values["resistance"])) for p in parts if p.kind == "resistor" and "resistance" in p.values]
    farads = [(set(p.nets.values()) - fixed, float(p.values["capacitance"])) for p in parts if p.kind == "capacitor" and "capacitance" in p.values]
    found = sorted({float(f"{r * c:.3g}") for nets, r in ohms for others, c in farads if nets & others and r * c > 0})
    return list(dict.fromkeys(found[i] for i in (0, len(found) // 2, -1))) if found else []


def _frequency(seen: Result, outs: Sequence[str]) -> float | None:
    """Of the last half, where at least three periods must fit."""
    half = next(i for i, moment in enumerate(seen.points) if moment >= seen.points[-1] / 2)
    for net in outs:
        trace = seen[f"V({net})"][half:]
        if max(trace) - min(trace) < SMALL:
            continue
        ups, _ = edges(seen.points[half:], trace)
        if len(ups) > 3:
            return (len(ups) - 1) / (ups[-1] - ups[0])
    return None


def _described(result: Result, outs: Sequence[str], circuit: Circuit, fixed: set[str], ready: Circuit, span: Transient) -> Oscillation | None:
    first = next(i for i, moment in enumerate(result.points) if moment >= span.duration * GROWN / (GROWN + SHOWN))
    time = result.points[first:]
    sizes = {net: wave(time, result[f"V({net})"][first:]) for net in circuit.nodes if net not in fixed and "_open_" not in net}
    out = next((net for net in outs if sizes[net].peak_to_peak >= SMALL), None)
    if out is None:
        return None
    ups, downs = edges(time, result[f"V({out})"][first:])
    if len(ups) < 3:
        return None
    hertz = (len(ups) - 1) / (ups[-1] - ups[0])
    high = [next(down for down in downs if down > up) - up for up in ups[:-1] if any(down > up for down in downs)]
    summary = {"net": out, "frequency_hz": hertz, "lowest_v": sizes[out].lowest, "highest_v": sizes[out].highest,
               "peak_to_peak_v": sizes[out].peak_to_peak, "duty_percent": 100 * hertz * sum(high) / len(high) if high else None,
               "thd_percent": distortion(*last_periods(result.points, result[f"V({out})"], hertz, 3), hertz).thd}
    waves = {net: {"lowest": its.lowest, "highest": its.highest, "peak_to_peak": its.peak_to_peak, "mean": its.mean, "rms": its.rms} for net, its in sizes.items()}
    return Oscillation(summary, waves, result, ready, span)
