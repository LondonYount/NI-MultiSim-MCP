# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Reason about a measured circuit: what is wrong, why, what to change, and what that costs."""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..design.sums import engineering as e
from ..design.sums import next_to, standard
from ..draw.request import GROUND, Wanted, is_open
from ..parts.logic import is_logic
from .digital import misfit
from .logic_words import logic_faults
from .network import NO_PATH, Network
from .stages import SHORT, VT, Stage, View

BASE = 0.7  # Volts from base to emitter.
WEAK_BIAS = 0.15  # Change of the current when beta doubles.
TOO_SMALL, TOO_LARGE = 1.1, 1.1  # Gain change when a capacitor becomes ten times larger or smaller.
UNBYPASSED = 3.0
LOADED = 1.5
LOST = 0.8
OPAMP_MARGIN = 1.5  # Volts between a real op-amp's output and its supply.
# Typical gain-bandwidth in Hz and slew rate in V/s.
OPAMP_SPEED = {"741": (1e6, 0.5e6), "UA741": (1e6, 0.5e6), "LM741": (1e6, 0.5e6), "TL071": (3e6, 13e6), "TL081": (3e6, 13e6),
               "TL061": (1e6, 3.5e6), "LF356": (5e6, 12e6), "LF351": (4e6, 13e6), "LM318": (15e6, 70e6), "OP07": (0.6e6, 0.3e6),
               "OP27": (8e6, 2.8e6)}
CAPACITORS = ("capacitor", "polarized capacitor")
BROKEN, LIMITS, WATCH = 0, 1, 2  # How serious a finding is.


@dataclass(frozen=True)
class Finding:
    level: int
    problem: str
    why: str
    fix: str
    touches: frozenset[str]
    cost: str = ""

    def shown(self) -> dict[str, str]:
        level = ("broken", "limits the circuit", "worth knowing")[self.level]
        found = {"level": level, "problem": self.problem, "why": self.why, "fix": self.fix}
        return {**found, "side_effect": self.cost} if self.cost else found


def _find(level: int, problem: str, why: str, fix: str, touches: str, cost: str = "") -> Finding:
    return Finding(level, problem, why, fix, frozenset(touches.split()), cost)


def findings(view: View) -> list[Finding]:
    found = [*_loose(view), *_supplies(view), *_sizes(view), *_opamps(view)]
    found += [_find(*fault) for fault in logic_faults(view)]
    for stage in view.stages:
        found += _bias(view, stage)
    healthy = not any(f.level == BROKEN for f in found)
    if view.path and healthy:
        found += [*_capacitors(view), *_gain(view), *_swing(view)]
    found += _rectifier(view)
    unique = {f.problem: f for f in found}
    return sorted(unique.values(), key=lambda f: f.level)


# Wiring

def wiring(parts: Sequence[Wanted]) -> list[Finding]:
    """What can be said when the circuit is too broken to simulate."""
    named = {part.name: part for part in parts}
    network = Network(parts, {}, 0.0)
    view = View(None, named, network, (), None, 0.0)
    found = [*_loose(view), *(_find(*fault) for fault in logic_faults(view))]
    loose = {net for part in parts for net in part.nets.values() if net != GROUND and len(view.at(net)) == 1}
    # Ideal transistors conduct, so join their pins before looking for a way to ground.
    joined = [Wanted(f"{p.name}#{n}", "resistor", {"1": a, "2": b}, values={"resistance": 1e3})
              for p in parts if len(p.nets) > 2 for n, (a, b) in enumerate(zip([*p.nets.values()], [*p.nets.values()][1:]))]
    # The pins of a logic part have a level of their own.
    joined += [Wanted(f"{p.name}#{pin}", "resistor", {"1": net, "2": GROUND}, values={"resistance": 1e3}) for p in parts if is_logic(p.kind) for pin, net in p.nets.items()]
    whole = Network([*parts, *joined], {}, 0.0)
    for net in sorted({net for part in parts for net in part.nets.values()} - {GROUND} - loose):
        if abs(whole.impedance(net)) >= NO_PATH:
            found.append(_find(BROKEN, f"Net {net} has no DC path to ground.", "Only capacitors or nothing at all lead away from it, so its voltage is not defined.",
                               f"Connect a resistor from {net} to ground, or join it to the rest of the circuit.", "gain bias output"))
    return found


def _loose(view: View) -> Iterator[Finding]:
    for part in view.parts.values():
        if is_logic(part.kind):
            continue  # An unused output is no fault. The inputs have their own findings.
        if part.kind != "op-amp" and not part.kind.startswith("op-amp"):
            for pin, net in part.nets.items():
                if is_open(net) or (net != GROUND and len(view.at(net)) == 1 and list(part.nets.values()).count(net) == 1):
                    yield _find(BROKEN, f"Pin {pin} of {part.name} is not connected to anything.",
                                "A net with one pin cannot carry current, so this part does nothing.",
                                f"Connect pin {pin} of {part.name} to the net where it belongs.", "gain bias output")
        if len(part.nets) == 2 and len(set(part.nets.values())) == 1:
            yield _find(BROKEN, f"Both ends of {part.name} are on the same net.", "It is shorted, so it has no voltage and does nothing.",
                        f"Move one end of {part.name}.", "gain bias output")


def _supplies(view: View) -> Iterator[Finding]:
    opamps = [part for part in view.parts.values() if part.kind.startswith("op-amp")]
    for part in opamps:
        for pin in ("VS+", "VS-"):
            net = part.nets.get(pin)
            if net and (is_open(net) or len(view.at(net)) == 1):
                yield _find(BROKEN, f"The supply pin {pin} of {part.name} is not connected.",
                            "An op-amp takes its output current from its supplies. Without them its output is meaningless.",
                            f"Connect {pin} of {part.name} to the {'positive' if pin == 'VS+' else 'negative'} supply.", "gain bias output")
        plus, minus = view.dc(part.nets.get("VS+", GROUND)), view.dc(part.nets.get("VS-", GROUND))
        if plus < minus:
            yield _find(BROKEN, f"The supplies of {part.name} are swapped: VS+ is at {e(plus, 'V')}, VS- at {e(minus, 'V')}.",
                        "A real op-amp would be destroyed.", "Swap the two supply connections.", "gain bias output")
    if (view.stages or opamps) and not any(part.kind.startswith("dc ") and any(part.values.get(k) for k in ("voltage", "current"))
                                           for part in view.parts.values()):
        if any("VS+" in part.nets for part in opamps) or view.stages:
            yield _find(BROKEN, "There is no DC supply.", "Transistors and op-amps only control current that a supply delivers.",
                        "Add a DC voltage source for the supply.", "gain bias output")


def _sizes(view: View) -> Iterator[Finding]:
    for part in view.parts.values():
        ohms = float(part.values.get("resistance", 1000) or 0)
        if part.kind == "resistor" and 0 < ohms < 0.1:
            yield _find(LIMITS, f"{part.name} is only {e(ohms, 'ohm')}.", "That is close to a plain wire. In netlists M means milli; mega is written Meg.",
                        f"Check the unit of {part.name}.", "gain bias output")


# Bias

def _bias(view: View, s: Stage) -> Iterator[Finding]:
    if s.family == "bjt":
        yield from _bjt_bias(view, s)
    elif s.region == "triode":
        yield _find(BROKEN, f"{s.name} is in its triode region with {e(s.volts, 'V')} from drain to source.",
                    f"It needs at least {e(s.needs, 'V')} (its overdrive voltage) to amplify. The drain current of {e(s.amps, 'A')} drops too much voltage in the resistors around it.",
                    _less_drop(view, s), "gain bias thd swing")
    elif s.region == "off":
        yield _find(BROKEN, f"{s.name} is off: no drain current flows.", "The gate-source voltage is below the threshold.",
                    "Raise the gate voltage with the gate divider.", "gain bias output")


def _bjt_bias(view: View, s: Stage) -> Iterator[Finding]:
    base, emitter = view.dc(s.control), view.dc(s.bottom)
    if s.region == "reverse":
        yield _find(BROKEN, f"{s.name} runs backwards.", "Its collector junction conducts instead of its emitter junction. Collector and emitter are probably swapped.",
                    f"Swap the collector and emitter of {s.name}.", "gain bias output")
        return
    if s.region == "off":
        yield _find(BROKEN, f"{s.name} is off: its base-emitter voltage is only {e(abs(base - emitter), 'V')}.",
                    f"A bipolar transistor needs about {BASE:g} V there to conduct. The base sits at {e(base, 'V')}, and its bias network cannot turn it on.",
                    "Give the base a divider that puts it about 1.7 V away from the emitter's rail: 0.7 V for the junction and 1 V for the emitter resistor.",
                    "gain bias output")
        return
    if s.region == "saturated":
        yield _find(BROKEN, f"{s.name} is saturated: only {e(s.volts, 'V')} are left between collector and emitter.",
                    "The base asks for more collector current than the collector resistor can deliver, so the transistor is stuck fully on and no longer controls it.",
                    _less_drop(view, s), "gain bias thd swing")
        return
    if s.tail_dc >= NO_PATH or not s.base_amps:
        return
    drop = s.amps * s.tail_dc
    through_beta = s.base_dc * s.base_amps / s.amps
    shift = through_beta / 2 / (s.tail_dc + s.small + through_beta / 2)
    is_mirror = any("B" in o.nets and o.nets["B"] == s.control for o in view.parts.values() if o.name != s.name)
    if s.base_dc < NO_PATH and shift > WEAK_BIAS and not is_mirror and s.tail_dc < SHORT:
        yield _find(WATCH, f"The current of {s.name} is its base current times beta: twice the beta gives about {100 * shift:.0f}% more current.",
                    "Without an emitter resistor nothing corrects the current. Beta differs a lot between transistors of one type.",
                    "Bias the base with a divider and add an emitter resistor with about 1 V across it.", "bias", "About 1 V less output swing.")
    elif s.base_dc < NO_PATH and shift > WEAK_BIAS and not is_mirror:
        wanted = 0.1 * s.tail_dc * s.amps / s.base_amps
        yield _find(WATCH, f"The bias of {s.name} depends on its beta: twice the beta gives about {100 * shift:.0f}% more current.",
                    f"The base current flows through {e(s.base_dc, 'ohm')} of bias resistance, which moves the base voltage. Beta differs a lot between transistors of one type.",
                    f"Scale the bias resistors at the base down together until they are about {e(wanted, 'ohm')} in parallel.", "bias",
                    "A lower input resistance and more supply current.")
    if s.tail_dc > SHORT and drop < 0.5 and s.role != "bias":
        yield _find(WATCH, f"Only {e(drop, 'V')} across the emitter resistance of {s.name}.",
                    "The base-emitter voltage falls about 2 mV per degree. With so little voltage below it, the current changes noticeably with temperature.",
                    "Raise the base voltage and the emitter resistor so that about 1 V stays across it.", "bias", "About that much less output swing.")


def _less_drop(view: View, s: Stage) -> str:
    """The resistor at the output that would leave the transistor half of the voltage."""
    rail = next((r for r in view.at(s.top) if r.kind == "resistor" and any(view.is_rail(net) and net != s.top for net in r.nets.values())), None)
    if rail is None:
        return "Lower the current, or the resistance above it."
    end = next(net for net in rail.nets.values() if net != s.top)
    reaches = abs(view.dc(end) - view.dc(s.bottom))
    below = next((r for r in view.at(s.bottom) if r.kind == "resistor" and any(view.is_rail(net) for net in r.nets.values())), None)
    amps = s.amps
    if below is not None:  # Out of saturation, the emitter resistor sets the current.
        amps = max(amps, abs(view.dc(s.bottom) - view.dc(next(net for net in below.nets.values() if net != s.bottom))) / float(below.values["resistance"]))
    fits = standard(max(reaches / 2, 0.1) / amps)
    now = float(rail.values["resistance"])
    if fits < 0.95 * now:
        return (f"Lower {rail.name} from {e(now, 'ohm')} to about {e(fits, 'ohm')}, which leaves half of the voltage for {s.name}. "
                "Or lower the current by reducing the bias voltage.")
    return "Lower the current by reducing the bias voltage."


# Signals

def _reach(view: View, name: str, factor: float) -> float:
    """How the gain changes when one part gets another size."""
    now = abs(view.signal.get(view.path.end, 0)) or 1e-30
    return abs(view.network.driven(view.path.source, {name: factor}).get(view.path.end, 0)) / now


def _capacitors(view: View) -> Iterator[Finding]:
    if not view.stages:
        return  # In a filter or op-amp circuit the capacitors are meant to shape the response.
    for part in view.parts.values():
        if part.kind not in CAPACITORS:
            continue
        ends, size = list(part.nets.values()), float(part.values["capacitance"])
        around = abs(view.network.impedance(ends[0], (part.name,), ends[1]))
        corner = 1 / (2 * math.pi * around * size) if around else math.inf
        if (more := _reach(view, part.name, 10)) > TOO_SMALL:
            enough = standard(10 / (2 * math.pi * around * view.hertz), "E6", True)
            yield _find(LIMITS, f"{part.name} = {e(size, 'F')} is too small for {e(view.hertz, 'Hz')}.",
                        f"It works against about {e(around, 'ohm')}, so it blocks signals below roughly {e(corner, 'Hz')}. A larger one would give {100 * (more - 1):.0f}% more gain here.",
                        f"Use about {e(enough, 'F')}.", "gain low_cutoff input_resistance", "The circuit takes longer to settle after power-on.")
        elif (less := _reach(view, part.name, 0.1)) > TOO_LARGE:
            enough = _below(0.1 / (2 * math.pi * around * view.hertz))
            yield _find(LIMITS, f"{part.name} = {e(size, 'F')} shorts part of the signal at {e(view.hertz, 'Hz')}.",
                        f"Together with about {e(around, 'ohm')} it cuts signals above roughly {e(corner, 'Hz')}. Without it the gain would be {less:.1f} times higher.",
                        f"Use at most {e(enough, 'F')}, or leave it out.", "gain high_cutoff", "Less filtering of high-frequency noise.")


def _below(value: float) -> float:
    near = standard(value, "E6")
    return near if near <= value else next_to(near, "E6")[0]


def _gain(view: View) -> Iterator[Finding]:
    for s in view.stages:
        if s.role in ("common emitter", "common source"):
            yield from _held_back(view, s)
        if s.role == "bias" or s.is_follower or any(o.bottom == s.top for o in view.stages):  # The last one is a cascode.
            continue
        alone = _own_load(view, s)
        if alone and alone > LOADED * s.load:
            yield _find(LIMITS, f"What follows {s.name} pulls its gain down {alone / s.load:.1f} times.",
                        f"Its own resistor is {e(alone, 'ohm')}, but with the next stage or load beside it signals see only {e(s.load, 'ohm')}. Gain is proportional to that.",
                        "Put a follower between this stage and the load, or use a larger load.", "gain output_resistance",
                        "One more transistor and its supply current.")
    first = next((s for s in view.stages if s.role in ("common emitter", "common source", "common collector", "common drain") and s.control != view.path.start and 0 < s.arriving < LOST), None)
    if first and first.arriving and not any(o.arriving >= LOST or o.control == view.path.start for o in view.stages if o.role != "bias"):
        yield _find(LIMITS, f"Only {100 * first.arriving:.0f}% of the input signal reaches {first.name}.",
                    "The resistance in series with the source and the input resistance of the stage form a voltage divider.",
                    "Raise the input resistance (larger bias resistors), or lower the resistance in series with the source.", "gain input_resistance")


def _own_load(view: View, s: Stage) -> float:
    """The resistor from the output to a rail."""
    found = [float(r.values["resistance"]) for r in view.at(s.top)
             if r.kind == "resistor" and any(net != s.top and view.is_rail(net) for net in r.nets.values()) and r.name != view.path.load]
    return max(found, default=0.0)


def _held_back(view: View, s: Stage) -> Iterator[Finding]:
    ends = view.at(s.bottom)
    if s.tail < UNBYPASSED * s.small or any(o.name != s.name and o.kind == view.parts[s.name].kind for o in ends):
        return
    resistor = next((r for r in ends if r.kind == "resistor" and any(view.is_rail(n) for n in r.nets.values())), None)
    if resistor is None or s.tail < 0.8 * s.tail_dc or s.load < SHORT:
        return
    most = s.load / s.small
    yield _find(LIMITS, f"{resistor.name} is not bypassed, so it holds the gain of {s.name} at {s.gain:.3g} V/V.",
                f"Signals lose voltage in {resistor.name}: gain = R/(r + {resistor.name}) = {e(s.load)}/({e(s.small)} + {e(s.tail)}). The bias alone would allow up to {most:.3g} V/V.",
                f"Put a small resistor in series with a capacitor beside {resistor.name}. Signals then see the small resistor and the bias stays as it is.",
                "gain", "More distortion and a lower input resistance: this resistor is also what makes the stage linear.")


# Output swing

def ceiling(view: View) -> tuple[float, str] | None:
    """The largest clean output peak, and what stops it."""
    if view.path is None:
        return None
    last = [s for s in view.stages if s.role != "bias" and _ends_here(view, s)]
    if last:
        off, low = last[-1].room
        s = last[-1]
        if off < low:
            return off, f"{s.name} turns off: its {e(s.amps, 'A')} cannot move the {e(s.tail if s.is_follower else s.load, 'ohm')} at the output any further"
        return low, f"{s.name} runs out of voltage: it has {e(s.volts, 'V')} and needs {e(s.needs, 'V')}"
    amp = next((p for p in view.parts.values() if p.kind.startswith("op-amp") and p.nets.get("OUT") == view.path.end), None)
    if amp and "VS+" in amp.nets and "VS-" in amp.nets:
        rest = view.dc(view.path.end)
        up, down = view.dc(amp.nets["VS+"]) - rest, rest - view.dc(amp.nets["VS-"])
        room = min(up, down) - OPAMP_MARGIN
        return max(room, 0.0), f"{amp.name} cannot go beyond its supplies, less about {OPAMP_MARGIN:g} V"
    return None


def _ends_here(view: View, s: Stage) -> bool:
    net = s.bottom if s.is_follower else s.top
    there, out = abs(view.signal.get(net, 0)), abs(view.signal.get(view.path.end, 0))
    return out > 0 and abs(there / out - 1) < 0.1


def _swing(view: View) -> Iterator[Finding]:
    its = view.measured
    moving, small = its.get("waveform_v_per_v"), its.get("v_per_v")
    limit = ceiling(view)
    wanted = view.amplitude * (small or 0)
    if moving is None or not small or not wanted:
        return
    bent = its.get("thd_percent") or 0
    if abs(moving / small - 1) <= 0.1 and bent < 5:
        return
    fast = _too_fast(view, wanted)
    if fast:
        yield fast
        return
    if limit and limit[0] < 1.1 * wanted:
        safe = 0.8 * limit[0] / small
        yield _find(LIMITS, f"The output clips: {e(view.amplitude, 'V')} times a gain of {small:.3g} asks for {e(wanted, 'V')} peak, but only about {e(limit[0], 'V')} is possible.",
                    f"{limit[1]}.", f"Keep the input below about {e(safe, 'V')} peak, lower the gain, or give that stage more current or supply voltage.",
                    "swing thd")  # The gain is that of small signals, so clipping never explains it.
    elif bent >= 5:
        yield _find(LIMITS, f"The output is distorted ({bent:.1f}% THD).",
                    "The signal between base and emitter is no longer small beside 26 mV, so the curve of the transistor bends the wave."
                    if any(s.family == "bjt" for s in view.stages) else "The input signal is not small beside the voltage the devices need.",
                    "Lower the input level, or leave more resistance unbypassed in the emitter or source.", "swing thd", "Unbypassed resistance lowers the gain.")


def _too_fast(view: View, peak: float) -> Finding | None:
    for part, (_, slew) in _real_opamps(view):
        needed = 2 * math.pi * view.hertz * peak
        if part.nets.get("OUT") == view.path.end and needed > slew:
            return _find(LIMITS, f"{part.name} is too slow for this output: it would have to change by {e(needed / 1e6)} V/us.",
                         f"A {part.number} manages about {slew / 1e6:g} V/us (its slew rate), so the wave turns into a triangle. The need is 2*pi*f*Vpeak.",
                         f"Stay below {e(slew / (2 * math.pi * peak), 'Hz')} at this level, lower the output, or take a faster op-amp.", "swing thd gain")
    return None


# Op-amps

def _real_opamps(view: View) -> Iterator[tuple[Wanted, tuple[float, float]]]:
    for part in view.parts.values():
        if part.kind.startswith("op-amp") and part.number:
            speed = next((its for name, its in sorted(OPAMP_SPEED.items(), key=lambda i: -len(i[0])) if part.number.upper().startswith(name)), None)
            if speed:
                yield part, speed


def _opamps(view: View) -> Iterator[Finding]:
    resting = Network(list(view.parts.values()), view.network.devices, 0.0)
    for part in view.parts.values():
        if part.kind != "op-amp" and not part.kind.startswith("op-amp"):
            continue
        if not {"IN+", "IN-", "OUT"} <= part.nets.keys() or view.digital and part.name in view.digital.comparators:
            continue
        minus, plus = view.network.fed_back(part.name)
        minus_dc, plus_dc = resting.fed_back(part.name)
        if plus > minus + 1e-6 and plus_dc >= minus_dc:
            yield _find(BROKEN, f"{part.name} has positive feedback: its output returns to the plus input.",
                        "Any small difference is then amplified in the same direction, so the output runs to a supply and stays there.",
                        f"Swap the two inputs of {part.name}.", "gain bias output")
            continue
        if minus < 1e-6 and minus_dc < 1e-6:
            yield _find(BROKEN, f"{part.name} has no feedback.", "Its open-loop gain is around 100,000, so the smallest input sends the output to a supply. It works as a comparator.",
                        f"Connect the output of {part.name} to its minus input through a resistor.", "gain bias output")
            continue
        if minus_dc < 1e-6:
            yield _find(LIMITS, f"{part.name} has no feedback at DC.", "Only a capacitor closes the loop. The small input offset is then added up until the output reaches a supply.",
                        "Put a large resistor beside the feedback capacitor, about ten times the input resistor.", "bias output low_cutoff",
                        "Below 1/(2*pi*R*C) it is a plain amplifier and no integrator.")
        for pin in ("IN+", "IN-"):
            is_fed = pin == "IN-" and minus_dc > 0
            if not is_fed and minus_dc > 1e-6 and abs(resting.impedance(part.nets[pin], (part.name,))) >= NO_PATH:
                yield _find(BROKEN, f"Pin {pin} of {part.name} has no DC path.", "The input current, however small, has nowhere to flow and charges the net until the output is stuck.",
                            f"Connect a resistor from {pin} to ground.", "gain bias output")
    yield from _bandwidth(view)


def _bandwidth(view: View) -> Iterator[Finding]:
    small = view.measured.get("v_per_v")
    if not (view.path and small):
        return
    by_hand = abs(view.signal.get(view.path.end, 0))
    for part, (speed, _) in _real_opamps(view):
        minus, _ = view.network.fed_back(part.name)
        if minus <= 0 or part.nets["OUT"] != view.path.end:
            continue
        reach = speed * minus
        if small < 0.9 * by_hand and view.hertz > 0.3 * reach:
            yield _find(LIMITS, f"{part.name} runs out of gain at {e(view.hertz, 'Hz')}: {small:.3g} V/V instead of the {by_hand:.3g} V/V the resistors set.",
                        f"Its gain times bandwidth is fixed at about {e(speed, 'Hz')}. With a noise gain of {1 / minus:.3g} that leaves {e(reach, 'Hz')}.",
                        "Split the gain over two op-amps, or take a faster one.", "gain high_cutoff bandwidth", "One more op-amp.")


# Rectifiers

def _rectifier(view: View) -> Iterator[Finding]:
    diodes = [p for p in view.parts.values() if p.kind in ("diode", "bridge rectifier")]
    if not diodes or view.stages or view.path is None or any(p.kind.startswith("op-amp") for p in view.parts.values()):
        return
    wave = next((its for net, its in view.study.summary.get("waveforms", {}).items() if net in view.study.roles.outputs), None)
    smooth = next((p for p in view.parts.values() if p.kind in CAPACITORS), None)
    if wave and smooth and wave["mean"] and (ripple := wave["peak_to_peak"] / abs(wave["mean"])) > 0.15:
        size = float(smooth.values["capacitance"])
        yield _find(LIMITS, f"The output ripples by {e(wave['peak_to_peak'], 'V')}, {100 * ripple:.0f}% of its average.",
                    f"Between two peaks the load is fed from {smooth.name} alone, which loses I*t/C.",
                    f"For 5% use about {e(standard(size * ripple / 0.05, 'E6', True), 'F')}: ripple falls as 1/C.", "ripple", "Shorter, higher current pulses in the diodes.")


# The answer to "why does it miss my target?"

def answer(view: View, found: list[Finding], missed: list[dict[str, Any]], targets: Mapping[str, float]) -> list[dict[str, Any]]:
    """Every missed target with the findings that cause it."""
    shown = []
    for check in missed:
        what = check["check"]
        if reason := misfit(view, what):
            shown.append({**check, "because": [reason]})
            continue
        # Every finding about gain is something that holds it down, so none explains a gain that is too high.
        is_too_high = what == "gain" and targets.get(what, 0) < (view.measured or {}).get("v_per_v", 0)
        reasons = [f.problem for f in found if f.level == BROKEN or (what in f.touches and not is_too_high)]
        if not any(f.level == BROKEN for f in found) and (what == "gain" or not reasons):
            design = _by_design(view, what)
            reasons.append(design[0].upper() + design[1:] if reasons else f"Nothing is broken: {design}")
        shown.append({**check, "because": reasons})
    return shown


def _signal_way(view: View, net: str) -> str:
    """The resistor that carries most of the signal away from a net, directly or behind a capacitor."""
    behind = {n for p in view.at(net) if p.kind in CAPACITORS for n in p.nets.values() if n != net and not view.is_rail(n) and n != GROUND}
    ways = {p.name: float(p.values["resistance"]) for n in (net, *behind) for p in view.at(n) if p.kind == "resistor"}
    return min(ways, key=ways.__getitem__, default="the parts there")


def _by_design(view: View, what: str) -> str:
    if what == "gain" and not any(s.role != "bias" for s in view.stages):
        for part in view.parts.values():
            if part.kind.startswith("op-amp") and (loop := [
                    p.name for p in view.at(part.nets["IN-"]) if p.kind == "resistor"]):
                return f"{' and '.join(loop)} at the minus input of {part.name} set this gain. Their ratio decides it, not the op-amp."
    gains = [s for s in view.stages if s.role in ("common emitter", "common source", "common base", "common gate")]
    if what == "gain" and gains:
        s = max(gains, key=lambda s: s.gain)
        most = s.load / s.small
        if s.tail > 0.5 * s.small and s.role in ("common emitter", "common source"):
            return (f"the part values set this gain. Signals see {e(s.tail, 'ohm')} below {s.name} (mostly through {_signal_way(view, s.bottom)}), and that divides its "
                    f"{e(s.load, 'ohm')} load down to {s.gain:.3g} V/V. Without it, {s.name} could reach about {most:.3g} V/V at this bias.")
        return (f"the part values set this gain. {s.name} gives {s.gain:.3g} V/V and could reach about {most:.3g} V/V "
                f"at its present bias ({e(s.amps * s.load, 'V')} across its load / {e(s.amps * s.small, 'V')}).")
    if what == "gain":
        return "the part values set this gain."
    return "the part values give this result."


__all__ = ["BROKEN", "Finding", "VT", "answer", "ceiling", "findings", "wiring"]
