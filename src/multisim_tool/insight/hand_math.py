# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""What the usual hand calculation neglects, how large it really is here, and what that does to the result."""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

from ..design.sums import engineering as e
from ..netlist import Circuit, NetlistError, read_number
from .network import Device, Network
from .stages import SHORT, Stage, View

VBE = 0.7  # The value everybody uses by hand.
SAFE, LARGE = 2.0, 10.0  # Percent.
NO_RESISTOR = 1e7  # Ohm: no resistor sets the current here.
LEFT = 3.0  # Percent that may stay unexplained without a word.


@dataclass(frozen=True)
class Neglected:
    what: str  # The simplification, as it is written by hand.
    really: str
    effect: str
    percent: float | None  # Change of the result when it is no longer neglected. None: not worked out.

    def shown(self) -> dict[str, str]:
        size = abs(self.percent or 0.0)
        verdict = "size of the effect not worked out" if self.percent is None else "safe to neglect here" if size < SAFE else "noticeable" if size < LARGE else "too large to neglect here"
        return {"by_hand": self.what, "really": self.really, "effect": self.effect, "verdict": verdict}


def hand_math(view: View) -> dict[str, Any] | None:
    """The simplifications of transistor and op-amp circuits. Nothing for circuits that have neither."""
    has_opamp = any(part.kind.startswith("op-amp") for part in view.parts.values())
    if not view.stages and not has_opamp:
        return None
    found = [*_base_current(view), *_junction(view), *_gate(view)]
    answer: dict[str, Any] = {}
    if any(s.is_estimate for s in view.stages):
        answer["not_compared"] = "The maker's model hides gm, so the gain by hand cannot be compared with Multisim here."
    elif view.path and view.signal and (measured := view.measured.get("v_per_v")):
        steps, by_hand, refined = _signal_steps(view)
        found += steps
        found += _capacitances(view, refined)
        rest = _rest(view, measured, refined)
        if has_opamp and abs(rest) < LEFT:
            found.append(Neglected("The op-amp is ideal: endless gain, no input current", "Its gain is finite and falls with frequency",
                                   _on_gain(rest), rest))
        elif abs(rest) >= LEFT:
            answer["not_explained"] = f"{_on_gain(rest)} The cause is not worked out here."
        answer = {"gain_by_hand": by_hand, "gain_with_these_effects": refined * (1 + _fall(view) / 100), "gain_in_multisim": measured, **answer}
    return {**answer, "neglected": [each.shown() for each in sorted(found, key=lambda each: -abs(each.percent or 0.0))]}


def _on_gain(percent: float) -> str:
    return f"It changes the gain by {percent:+.2g}%."


# The operating point

def _base_current(view: View) -> Iterator[Neglected]:
    sizes, effects, worst = [], [], 0.0
    for s in view.stages:
        if s.family != "bjt" or not s.base_amps or s.region == "off" or s.top == s.control:
            continue
        sizes.append(f"{s.name}: {e(s.base_amps, 'A')}, 1/{s.amps / s.base_amps:.0f} of its collector current")
        shift = s.base_amps * s.base_dc
        if not SHORT < s.tail_dc < NO_RESISTOR:
            if shift > VBE:
                effects.append(f"{s.name}: this current sets the bias, so it must not be neglected")
                worst = 100.0
            continue
        percent = 100 * shift / ((s.amps + s.base_amps) * s.tail_dc)
        effects.append(f"{s.name}: by hand its base sits {e(shift, 'V')} too far out and its current comes out {percent:.2g}% too high")
        worst = max(worst, percent)
    if sizes:
        yield Neglected("Base current = 0, so IC = IE", "; ".join(sizes), "; ".join(effects) + "." if effects else "No resistor turns it into a voltage error.", worst)


def _junction(view: View) -> Iterator[Neglected]:
    sizes, effects, worst = [], [], 0.0
    for s in view.stages:
        volts = abs(view.study.summary["transistors"].get(s.name, {}).get("vbe", 0.0))
        if s.family != "bjt" or not volts or s.region == "off":
            continue
        sizes.append(f"{s.name}: {volts:.3f} V")
        if SHORT < s.tail_dc < NO_RESISTOR:
            percent = 100 * (volts - VBE) / (s.amps * s.tail_dc)
            effects.append(f"{s.name}: by hand its current comes out {abs(percent):.2g}% too {'high' if percent > 0 else 'low'}")
            worst = max(worst, abs(percent))
    if sizes:
        yield Neglected(f"VBE = {VBE} V", "; ".join(sizes), "; ".join(effects) + "." if effects else "No emitter resistor turns it into a current error.", worst)


def _gate(view: View) -> Iterator[Neglected]:
    if any(s.family == "mos" for s in view.stages):
        yield Neglected("Gate current = 0", "The gate is insulated, so at DC this is true to within tiny leakage", "None. A base current is small, a gate current is really absent.", 0.0)
    for s in view.stages:
        body = abs(view.study.summary["transistors"].get(s.name, {}).get("vbs", 0.0))
        if s.family == "mos" and body > 0.05:
            yield Neglected(f"{s.name}: body and source at the same voltage", f"They are {e(body, 'V')} apart",
                            "The body effect shifts the threshold voltage, so the current differs from the one calculated with the data sheet value.", None)


# The signal

def _signal_steps(view: View) -> tuple[list[Neglected], float, float]:
    """Put the neglected effects back one after the other and watch the gain."""
    transistors = view.study.summary["transistors"]
    devices = dict(view.network.devices)
    devices = {name: Device(its.gm) for name, its in devices.items()}
    by_hand = gain = _gain(view, devices)
    found = []

    def put_back(what: str, sizes: list[str], new: Mapping[str, Device]) -> None:
        nonlocal gain, devices
        if not sizes:
            return
        now = _gain(view, new)
        percent = 100 * (now / gain - 1) if gain else 0.0
        found.append(Neglected(what, "; ".join(sizes), _on_gain(percent), percent))
        gain, devices = now, dict(new)

    with_base = {name: replace(its, beta=view.network.devices[name].beta) for name, its in devices.items()}
    put_back("No signal current into the base (beta is endless)",
             [f"{name}: r_pi = beta/gm = {e(its.beta / its.gm, 'ohm')}" for name, its in with_base.items() if math.isfinite(its.beta)], with_base)
    leaks = {name: 1 / transistors[name]["ro_ohm"] for name in devices if transistors.get(name, {}).get("ro_ohm")}
    put_back("Endless output resistance ro (no Early effect, no channel-length modulation)",
             [f"{name}: ro = {e(1 / leak, 'ohm')} beside {e(_works(_stage(view, name)), 'ohm')} at its output" for name, leak in leaks.items()],
             {name: replace(its, go=leaks.get(name, 0.0)) for name, its in devices.items()})
    inner = {name: ohms for name in devices if (ohms := inner_resistance(view.study.circuit, name, devices[name].beta)) > 0}
    put_back("No resistance inside the transistor",
             [f"{name}: {e(ohms, 'ohm')} in series with its {'emitter' if _stage(view, name).family == 'bjt' else 'source'}, beside {e(1 / devices[name].gm, 'ohm')} of 1/gm"
              for name, ohms in inner.items()],
             {name: _held_back(its, inner.get(name, 0.0)) for name, its in devices.items()})
    return found, by_hand, gain


def _stage(view: View, name: str) -> Stage:
    return next(s for s in view.stages if s.name == name)


def _works(stage: Stage) -> float:
    return stage.tail if stage.is_follower else stage.load


def _held_back(device: Device, ohms: float) -> Device:
    """The same transistor seen from outside its own series resistance."""
    less = 1 + device.gm * ohms
    return replace(device, gm=device.gm / less, go=device.go / less)


def _gain(view: View, devices: Mapping[str, Device], hertz: float = 0.0) -> float:
    network = Network(list(view.parts.values()), devices, hertz or view.hertz)
    return abs(network.driven(view.path.source).get(view.path.end, 0))


def inner_resistance(circuit: Circuit, name: str, beta: float = math.inf) -> float:
    """Ohm in series with emitter or source, from the model. The base resistance counts by its share 1/beta."""
    part = next((p for p in circuit.parts if p.name.lower() == name.lower()), None)
    model = next((m for m in circuit.models if part and part.value and m.name.lower() == part.value.split()[0].lower()), None)
    if model is None or part.kind not in "QM":
        return 0.0
    if part.kind == "Q":
        return _number(model.text, "re") + _number(model.text, "rb") / beta
    squares = {key.lower(): value for key, value in part.parameters.items()}.get("nrs", "0")
    return _number(model.text, "rs") or _number(model.text, "rsh") * read_number(squares)


def _number(text: str, key: str) -> float:
    match = re.search(rf"(?<!\w){key}\s*=\s*([^\s)]+)", text, re.I)
    try:
        return read_number(match[1]) if match else 0.0
    except (NetlistError, ValueError):
        return 0.0


# What is left

def _capacitances(view: View, refined: float) -> Iterator[Neglected]:
    fall = _fall(view)
    if fall < -0.5:
        yield Neglected("No capacitance inside the transistors and op-amps", "They have some, and signals leak through it more and more as the frequency rises",
                        f"At {e(view.hertz, 'Hz')} it costs {abs(fall):.2g}% of the gain, and more above that.", fall)


def _fall(view: View) -> float:
    """Percent of gain already lost at this frequency compared with lower ones, beyond what the drawn capacitors do."""
    sweep = view.study.results.get("ac")
    trace = sweep.traces.get(f"V({view.study.roles.paths[0].end})") if sweep else None
    if not trace:
        return 0.0
    at = min(range(len(sweep.points)), key=lambda i: abs(math.log(sweep.points[i] / view.hertz)))
    best = max(range(at + 1), key=lambda i: abs(trace[i]))
    here, there = _gain(view, view.network.devices), _gain(view, view.network.devices, sweep.points[best])
    if not (abs(trace[best]) and here and there):
        return 0.0
    return min(0.0, 100 * (abs(trace[at] / trace[best]) / (here / there) - 1))


def _rest(view: View, measured: float, refined: float) -> float:
    expected = refined * (1 + _fall(view) / 100)
    return 100 * (measured / expected - 1) if expected else 0.0


__all__ = ["hand_math", "inner_resistance"]
