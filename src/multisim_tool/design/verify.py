# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Simulate a designed circuit, adjust it, and compare it with its targets."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..connection import Multisim
from ..draw.request import Wanted
from ..netlist import Circuit, read_number
from ..simulate import OperatingPoint, SimulationError, Transient, last_periods, simulate, wave
from ..study import Study, measure
from .draft import Check, Draft, Knob
from .sums import engineering, next_to, standard
from .waves import regulated, wave_numbers

PERIODS, STEPS = 30, 500  # Of a rectifier: long enough for the capacitor to settle.
ROUNDS = 6
CLOSE = 0.01
CLIPPED = 0.1
DISTORTED = 5.0  # Percent.
ACTIVE = {"active", "saturation"}

Numbers = dict[str, float | None]


@dataclass(frozen=True)
class Outcome:
    circuit: Circuit
    numbers: Numbers
    checks: tuple[dict[str, Any], ...]
    changed: Mapping[str, tuple[float, float]]  # Part -> calculated and final value.

    @property
    def passed(self) -> bool:
        return all(check["ok"] is not False for check in self.checks)


def with_part_values(circuit: Circuit, values: Mapping[str, float]) -> Circuit:
    lower = {name.lower(): value for name, value in values.items()}
    return replace(circuit, parts=tuple(
        replace(part, value=f"{lower[part.name.lower()]:.6g}") if part.kind in "RCL" and part.name.lower() in lower else part
        for part in circuit.parts))


def value_of(circuit: Circuit, name: str) -> float:
    return next(read_number(part.value.split()[0]) for part in circuit.parts if part.name.lower() == name.lower())


def numbers(multisim: Multisim, draft: Draft, circuit: Circuit, parts: Sequence[Wanted]) -> Numbers:
    """Everything a check may ask for."""
    if draft.kind == "rectifier":
        hertz = next(float(part.values["frequency"]) for part in draft.parts.values() if part.kind == "ac voltage")
        return rectified(multisim, circuit, hertz, draft.output)
    if draft.kind == "wave":
        return wave_numbers(multisim, circuit, draft)
    if draft.kind == "regulator":
        return regulated(multisim, circuit, draft)
    if draft.kind == "dc":
        summary = measure(multisim, circuit, parts).summary
        return {**{f"current:{name}": abs(its["a"]) for name, its in summary["currents"].items()},
                **{f"volts:{net}": volts for net, volts in summary["dc_volts"].items()}, "all_active": all_active(summary)}
    return signal_numbers(measure(multisim, circuit, parts, draft.output))


def signal_numbers(study: Study) -> Numbers:
    """The gain, band, resistances and distortion of a measured circuit."""
    found: Numbers = {"all_active": all_active(study.summary)}
    pairs = list(zip(study.roles.paths, study.summary["gain"].values()))
    if not pairs:
        raise SimulationError("The output of the circuit was not found in the simulation.")
    for path, its in pairs:
        found[f"gain:{path.source}"] = its["v_per_v"]
    first = pairs[0][1]
    low, high, moving = first["low_3db_hz"], first["high_3db_hz"], first.get("waveform_v_per_v")
    found |= {
        "gain": first["v_per_v"], "low_3db_hz": low, "high_3db_hz": high, "peak_at_hz": first["peak_at_hz"],
        "bandwidth_hz": high - low if low and high else None, "input_ohm": first["input_ohm"], "output_ohm": first["output_ohm"],
        "thd_percent": first.get("thd_percent"),
        "not_clipped": None if moving is None or not first["v_per_v"] else float(abs(moving / first["v_per_v"] - 1) < CLIPPED),
    }
    if len(pairs) > 1:  # All inputs move the output together, so compare its shape instead of its size.
        found["not_clipped"] = float((first.get("thd_percent") or 0) < DISTORTED)
    if low and high:
        found["peak_at_hz"] = math.sqrt(low * high)  # Finer than the steps of the sweep.
    return found


def all_active(summary: Mapping[str, Any]) -> float | None:
    regions = [its["region"] for its in summary["transistors"].values()]
    return float(all(region in ACTIVE for region in regions)) if regions else None


def rectified(multisim: Multisim, circuit: Circuit, hertz: float, output: str) -> Numbers:
    result = simulate(multisim, circuit, Transient(PERIODS / hertz, 1 / hertz / STEPS))
    net = next(name for name in circuit.nodes if name.lower() == output.lower())
    last = wave(*last_periods(result.points, result[f"V({net})"], hertz, 2))
    return {"output_mean_v": last.mean, "ripple_v": last.peak_to_peak, "ripple_percent": 100 * last.peak_to_peak / last.mean}


# Checks

def judge(check: Check, found: Numbers) -> dict[str, Any]:
    value = found.get(check.what)
    if value is None and check.what == "all_active":
        return {"check": check.what, "got": "hidden by the maker's model", "ok": None}
    if value is None and check.what == "low_3db_hz" and check.rule == "at most":
        return {"check": check.what, "target": _wanted(check), "got": "below 1 Hz", "ok": True}
    if value is None:
        return {"check": check.what, "target": _wanted(check), "got": "not measured", "ok": False}
    slack = 1e-9 * abs(check.target)
    ok = {"about": abs(value - check.target) <= check.within * abs(check.target) + slack,
          "near": abs(value - check.target) <= check.within,
          "at least": value >= check.target - slack, "at most": value <= check.target + slack}[check.rule]
    if check.what in ("all_active", "not_clipped"):
        return {"check": check.what, "ok": ok}
    return {"check": check.what, "target": _wanted(check), "got": engineering(value, check.unit), "ok": ok}


def _wanted(check: Check) -> str:
    if check.what in ("all_active", "not_clipped"):
        return "yes"
    text = engineering(check.target, check.unit)
    if check.rule == "near":
        return f"{text} +/-{engineering(check.within, check.unit)}"
    return f"{text} +/-{check.within * 100:g}%" if check.rule == "about" else f"{check.rule} {text}"


# Adjusting

def adjust(circuit: Circuit, draft: Draft, look: Callable[[Circuit], Numbers]) -> Outcome:
    """Turn each knob until its target is met, then settle on standard values."""
    found = look(circuit)
    before = circuit
    for knob in draft.knobs:
        check = next(check for check in draft.checks if check.what == knob.what)
        circuit, found = _turn(circuit, knob, check, found, look)
    checks = tuple(judge(check, found) for check in draft.checks)
    names = {name for knob in draft.knobs for name in knob.part.split("+")}
    pairs = {name: (value_of(before, name), value_of(circuit, name)) for name in sorted(names)}
    return Outcome(circuit, found, checks, {name: pair for name, pair in pairs.items() if pair[0] != pair[1]})


def _turn(circuit: Circuit, knob: Knob, check: Check, found: Numbers, look: Callable[[Circuit], Numbers]) -> tuple[Circuit, Numbers]:
    names = knob.part.split("+")  # Parts that always change together.
    size = value_of(circuit, names[0])

    def off(numbers_: Numbers) -> float:
        value = numbers_.get(knob.what)
        return math.log(value / check.target) if value and value > 0 else math.inf

    if abs(off(found)) <= CLOSE:
        return circuit, found
    tried = {size: found}
    points = [(math.log(size), off(found))]
    if not math.isfinite(points[0][1]):
        return circuit, found

    def test(value: float) -> Numbers:
        if value not in tried:
            tried[value] = look(with_part_values(circuit, dict.fromkeys(names, value)))
        return tried[value]

    guess = points[0][0] + (0.1 if points[0][1] > 0 else -0.1)
    for _ in range(ROUNDS):
        miss = off(test(math.exp(guess)))
        if not math.isfinite(miss):
            break
        points.append((guess, miss))
        if abs(miss) <= CLOSE / 4:
            break
        (x0, y0), (x1, y1) = points[-2:]
        if y1 == y0:
            break
        guess = x1 - max(min(y1 * (x1 - x0) / (y1 - y0), 1.5), -1.5)  # At most a factor 4.5 per step.
    best = math.exp(min(points, key=lambda point: abs(point[1]))[0])
    near = {standard(best), *next_to(best)}
    final = min((*near, size), key=lambda value: abs(off(test(value))))
    return with_part_values(circuit, dict.fromkeys(names, final)), tried[final]
