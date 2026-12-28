# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Bring an existing circuit to a target, by changing the part a designer would reach for first."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from ..design.draft import Check, DesignError, gain_value, peak_of, quantity
from ..design.sums import engineering, next_to, standard
from ..design.verify import judge
from ..draw.request import Wanted, is_open
from ..netlist import Circuit, read_number
from ..simulate.logic import LOGIC
from .add import bypass_values
from .device import with_device_data
from .digital import digital_moves, misfit
from .explain import CAPACITORS, ceiling
from .stages import SHORT, Stage, View

# Target -> what is measured, the usual rule, the allowed error and the unit.
TARGETS = {
    "gain": ("gain", "about", 0.05, "V/V"), "low_cutoff": ("low_3db_hz", "about", 0.1, "Hz"),
    "high_cutoff": ("high_3db_hz", "about", 0.1, "Hz"), "center": ("peak_at_hz", "about", 0.05, "Hz"),
    "bandwidth": ("bandwidth_hz", "about", 0.1, "Hz"), "input_resistance": ("input_ohm", "at least", 0.05, "ohm"),
    "output_resistance": ("output_ohm", "at most", 0.05, "ohm"), "thd": ("thd_percent", "at most", 0.05, "%"),
    "ripple": ("ripple_v", "at most", 0.05, "V"), "output_dc": ("output_mean_v", "about", 0.05, "V"),
    "supply_power": ("supply_power_w", "at most", 0.05, "W"),
}
PREFIXED = {"current": "A", "voltage": "V"}  # current:Q1 or voltage:out.
_RULE = re.compile(r"\s*(>=|<=|>|<|at least|at most|about|=)?\s*(.+)", re.I | re.S)
_RULES = {">=": "at least", ">": "at least", "at least": "at least", "<=": "at most", "<": "at most", "at most": "at most",
          "about": "about", "=": "about"}
ROUNDS = 7
FEELS = 0.04  # A part that moves the result less than this, on log scales, is no help.
AIM = 0.03  # Go this far past a limit, so that rounding does not miss it.
MOST_GROUPS = 7
MOST_POWER = 5.0  # Times the supply power it had.
CLIPS = "the output would clip."
MOST_FACTOR = 300.0
MOST_LOST = 0.5  # Of the gain, for a target that has nothing to do with it.
_VALUE = {"resistor": ("resistance", "ohm"), "capacitor": ("capacitance", "F"), "polarized capacitor": ("capacitance", "F"), "inductor": ("inductance", "H")}

Numbers = Mapping[str, float | None]
Look = Callable[[Circuit], Numbers]


@dataclass(frozen=True)
class Move:
    """Parts that change together, and why these."""

    parts: tuple[str, ...]
    why: str
    cost: str = ""


@dataclass
class Tuned:
    circuit: Circuit
    numbers: Numbers
    checks: list[dict[str, Any]]
    changes: list[dict[str, str]] = field(default_factory=list)
    tried: list[str] = field(default_factory=list)
    clips: dict[str, str] = field(default_factory=dict)  # Target -> how to reach it with a smaller input.

    @property
    def is_met(self) -> bool:
        return all(check["ok"] is not False for check in self.checks)


def read_targets(targets: Mapping[str, Any]) -> list[Check]:
    checks = []
    for name, value in targets.items():
        key = str(name).strip().lower().replace(" ", "_")
        kind, _, item = str(name).strip().partition(":")
        if item and kind.strip().lower() in PREFIXED:
            what, rule, within, unit = f"{kind.strip().lower()}:{item.strip()}", "about", 0.05, PREFIXED[kind.strip().lower()]
        elif key in TARGETS:
            what, rule, within, unit = TARGETS[key]
        else:
            raise DesignError(f"Unknown target '{name}'. Use {', '.join(TARGETS)}, current:<part> or voltage:<net>.")
        asked, text = _RULE.fullmatch(str(value)).groups()
        size = abs(gain_value(text)) if key == "gain" else quantity(text, name)
        if not size and what.partition(":")[0] != "voltage":
            raise DesignError(f"{name} cannot be 0.")
        checks.append(Check(what, size, _RULES[asked.lower()] if asked else rule, within, unit))
    return checks


# Which parts to try

def moves(view: View, what: str, keep: Sequence[str]) -> list[Move]:
    """Best first. A designer's order: what changes the target and nothing else comes before what upsets the bias."""
    locked = {name.lower() for name in keep} | {name.lower() for name in _loads(view)}
    unknown = [name for name in keep if name.lower() not in {part.lower() for part in view.parts}]
    if unknown:
        raise DesignError(f"There is no part '{unknown[0]}' to keep. Parts: {', '.join(view.parts)}.")
    found: dict[tuple[str, ...], Move] = {}
    for move in [*(Move(*each) for each in digital_moves(view, what)), *_known_moves(view, what), *_any_part(view, what)]:
        if not locked & {name.lower() for name in move.parts}:
            found.setdefault(tuple(sorted(move.parts)), move)
    return list(found.values())


def _loads(view: View) -> set[str]:
    """What the circuit has to drive is given, not tuned."""
    if view.path is None:
        return set()
    if view.path.load:
        return {view.path.load}
    if not view.stages and not any(p.kind.startswith("op-amp") for p in view.parts.values()):
        return set()  # In a filter, the resistor at the output belongs to it.
    drives = {s.bottom for s in view.stages}
    return {p.name for p in view.parts.values() if p.kind == "resistor" and view.path.end in p.nets.values()
            and "0" in p.nets.values() and view.path.end not in drives}


def _known_moves(view: View, what: str) -> Iterator[Move]:
    kind, _, item = what.partition(":")
    amplifying = [s for s in reversed(view.stages) if s.role != "bias" and not s.is_follower]
    if what in ("gain", "thd_percent"):
        for s in amplifying:
            yield from _emitter_moves(view, s)
        yield from _feedback_moves(view)
        for s in view.stages:
            if s.role != "bias" and not s.is_follower:
                yield from _resistors_at(view, s.top, f"The gain of {s.name} is proportional to the resistance at its output.",
                                         f"The DC voltage of {s.name} moves too, which changes how far the output can swing.")
    elif what in ("low_3db_hz", "high_3db_hz"):
        yield from _capacitor_moves(view, what)
    elif what == "input_ohm":
        yield from _input_moves(view)
    elif what == "output_ohm":
        for s in view.stages:
            if not s.is_follower and s.role != "bias":
                yield from _resistors_at(view, s.top, f"The output resistance is mostly the resistor at the output of {s.name}.", "The gain changes with it.")
    elif what == "ripple_v":
        yield from (Move((p.name,), "Between two peaks only this capacitor feeds the load: ripple falls as 1/C.", "Higher current pulses in the diodes.")
                    for p in view.parts.values() if p.kind in CAPACITORS)
    elif what in ("peak_at_hz", "bandwidth_hz"):
        if what == "peak_at_hz":
            yield from _together(view)
        order = (*CAPACITORS, "inductor", "resistor") if what == "peak_at_hz" else ("resistor", "inductor", *CAPACITORS)
        why = "The center frequency depends on L and C only." if what == "peak_at_hz" else "The resistor sets how sharp the peak is and leaves its place alone."
        yield from (Move((p.name,), why) for wanted in order for p in view.parts.values() if p.kind == wanted)
    elif kind in ("current", "voltage", "supply_power_w"):
        yield from _bias_moves(view, kind, item)


def _together(view: View) -> Iterator[Move]:
    coils = [p.name for p in view.parts.values() if p.kind == "inductor"]
    caps = [p.name for p in view.parts.values() if p.kind in CAPACITORS]
    if len(coils) == len(caps) == 1:
        yield Move((coils[0], caps[0]), "Scaling L and C together moves the center and keeps sqrt(L/C), so the peak keeps its height and its relative width.",
                   "The bandwidth in Hz moves along with the center.")


def _emitter_moves(view: View, s: Stage) -> Iterator[Move]:
    """Resistors below the transistor: first those that carry no DC, then the one that sets the bias."""
    near, seen = [s.bottom], []
    for net in near:
        for part in view.at(net):
            if part.kind not in ("resistor", *CAPACITORS) or part.name in seen:
                continue
            seen.append(part.name)
            far = next((n for n in part.nets.values() if n != net), net)
            if far not in near and not view.is_rail(far):
                near.append(far)
    resistors = [name for name in seen if view.parts[name].kind == "resistor"]
    others = {o.bottom for o in view.stages if o.name != s.name}
    for name in resistors:
        if s.bottom in view.parts[name].nets.values():
            twin = next((n for n in resistors if n != name and others & set(view.parts[n].nets.values())
                         and view.parts[n].values == view.parts[name].values), None)
            if twin:
                yield Move((name, twin), f"{name} and {twin} are a matched pair, so they change together and the circuit stays balanced.",
                           "More gain means a smaller linear input range.")
    amps = {name: abs(view.study.summary["currents"].get(name, {}).get("a", 0.0)) for name in resistors}
    for name in sorted(resistors, key=lambda n: amps[n] > 0.01 * s.amps):
        if amps[name] <= 0.01 * s.amps:
            yield Move((name,), f"Only signals flow through {name}, so it sets the gain of {s.name} and leaves the bias alone.",
                       "More gain means more distortion and a lower input resistance; less gain the opposite.")
        elif s.tail > SHORT:
            yield Move((name,), f"{name} carries the bias and the signal of {s.name}, so it sets gain and current together.", f"The current of {s.name} changes.")


def _feedback_moves(view: View) -> Iterator[Move]:
    for amp in view.parts.values():
        if not amp.kind.startswith("op-amp") or not {"OUT", "IN-"} <= amp.nets.keys():
            continue
        back = [p.name for p in view.between("resistor", amp.nets["OUT"], amp.nets["IN-"])]
        into = [p.name for p in view.at(amp.nets["IN-"]) if p.kind == "resistor" and p.name not in back]
        cost = f"The bandwidth of {amp.name} shrinks as the gain grows."
        yield from (Move((name,), f"The gain of {amp.name} is set by {name} against the resistor at its minus input.", cost) for name in back)
        yield from (Move((name,), f"The gain of {amp.name} is set by its feedback resistor against {name}.", f"{cost} The input resistance may change.") for name in into)


def _resistors_at(view: View, net: str, why: str, cost: str) -> Iterator[Move]:
    yield from (Move((p.name,), why, cost) for p in view.at(net) if p.kind == "resistor")


def _capacitor_moves(view: View, what: str) -> Iterator[Move]:
    """The capacitor whose corner lies at the edge of the band sets that edge."""
    edge = view.measured.get(what)
    if not edge:
        return
    found = []
    for part in view.parts.values():
        if part.kind in CAPACITORS:
            first, second = part.nets.values()
            around = abs(view.network.impedance(first, (part.name,), second))
            corner = 1 / (2 * math.pi * around * float(part.values["capacitance"]))
            found.append((abs(math.log(corner / edge)), part.name, around, corner))
    for _, name, around, corner in sorted(found):
        yield Move((name,), f"{name} works against about {engineering(around, 'ohm')}, which puts its corner near {engineering(corner, 'Hz')}, close to this edge.",
                   "A larger capacitor takes longer to charge after power-on." if what == "low_3db_hz" else "")


def _input_moves(view: View) -> Iterator[Move]:
    for amp in view.parts.values():
        if amp.kind.startswith("op-amp") and "IN-" in amp.nets:
            back = [p.name for p in view.between("resistor", amp.nets["OUT"], amp.nets["IN-"])]
            into = [p.name for p in view.between("resistor", view.path.start, amp.nets["IN-"])]
            if back and into:
                yield Move((into[0], back[0]), f"The input resistance is {into[0]}. Scaling {back[0]} by the same factor keeps the gain.", "Larger resistors add noise and offset.")
    for s in view.stages:
        if s.role in ("common emitter", "common source", "common collector", "common drain") and s.arriving > 0:
            pair = tuple(p.name for p in view.at(s.control) if p.kind == "resistor" and any(view.is_rail(n) for n in p.nets.values()))
            if pair:
                yield Move(pair, f"The bias resistors of {s.name} lie across the input. Scaling them together keeps the bias voltage.",
                           "Larger ones make the bias depend more on beta." if s.family == "bjt" else "")
            if s.role == "common emitter":
                yield from _emitter_moves(view, s)


def _bias_moves(view: View, kind: str, item: str) -> Iterator[Move]:
    if kind == "voltage":
        for s in view.stages:
            if s.top.lower() == item.lower():
                yield from _resistors_at(view, s.top, f"This voltage is the supply less the drop of {s.name}'s current in this resistor.", "The gain changes with it.")
    for s in view.stages:
        if kind == "supply_power_w" or item.lower() in (s.name.lower(), s.top.lower(), s.bottom.lower()):
            yield from _resistors_at(view, s.bottom, f"The bias puts a fixed voltage across this resistor, so it sets the current of {s.name}.", "Gain and swing move along.")


def _any_part(view: View, what: str) -> Iterator[Move]:
    """Without a rule for it: every part, those next to the output first."""
    if view.path is None and ":" not in what:
        return
    item = what.partition(":")[2].lower()
    end = view.path.end if view.path else what.partition(":")[2]
    order = sorted(view.parts.values(), key=lambda p: (end not in p.nets.values(), p.kind != "resistor", p.name))
    yield from (Move((p.name,), "Simulation shows that this part moves the target.") for p in order
                if p.kind in _VALUE and p.name.lower() != item and not any(is_open(n) for n in p.nets.values()))


# Turning them

def tune(circuit: Circuit, view: View, checks: Sequence[Check], look: Look, keep: Sequence[str] = ()) -> Tuned:
    """Meet one target after the other, without breaking those already met or the working order of the circuit."""
    before = look(circuit)
    for check in checks:
        if before.get(check.what) is None and check.what not in ("low_3db_hz", "high_3db_hz"):
            raise DesignError(f"{check.what} cannot be measured in this circuit.")
    state = Tuned(circuit, before, [judge(check, before) for check in checks])
    for _ in range(2):  # A later target may have moved an earlier one.
        for check in checks:
            if judge(check, state.numbers)["ok"] is not True:
                _meet(state, view, check, checks, before, look, keep)
        if state.is_met or not state.changes:
            break
    state.changes = _merged(circuit, state)
    return state


def _meet(state: Tuned, view: View, check: Check, checks: Sequence[Check], before: Numbers, look: Look, keep: Sequence[str]) -> None:
    done = [other for other in checks if other is not check and judge(other, state.numbers)["ok"]]
    felt = 0
    for move in moves(view, check.what, keep):
        if felt >= MOST_GROUPS:
            break
        result = _turn(state.circuit, state.numbers, move, check, look)
        names = " and ".join(move.parts)
        if result is None:
            continue
        felt += 1
        circuit, numbers = result
        harm = _harm(numbers, before, done) or _lost_gain(numbers, before, checks)
        is_there = judge(check, numbers)["ok"]
        if harm == CLIPS and is_there and check.what == "gain" and (advice := _smaller_input(view, check, state.circuit, circuit, move)):
            state.clips[check.what] = advice
            break  # Any other part would clip just the same.
        if harm or not is_there:
            state.tried.append(f"{names}: {harm or 'only reaches ' + judge(check, numbers)['got'] + '.'}")
            continue
        state.circuit, state.numbers = circuit, numbers
        for name in move.parts:
            state.changes.append({"part": name, "why": move.why, "side_effect": move.cost})
        break
    state.checks = [judge(each, state.numbers) for each in checks]


def _smaller_input(view: View, check: Check, old: Circuit, new: Circuit, move: Move) -> str:
    steps = ", ".join(f"{name} from {engineering(value_of(old, name), 'ohm')} to {engineering(value_of(new, name), 'ohm')}" for name in move.parts)
    limit = ceiling(view)
    level = float(f"{0.7 * limit[0] / check.target:.1g}") if limit else 0.0
    if level >= view.amplitude:
        return ""  # The input is small enough. This part upsets the bias.
    text = (f"Changing {steps} gives this gain, but with an input of {engineering(view.amplitude, 'V')} peak the output would have to reach "
            f"{engineering(view.amplitude * check.target, 'V')} and clips.")
    if limit is None:
        return f"{text} Lower the input level first."
    return f"{text} Lower the input first: call this again with values {{'{view.path.source}': '{engineering(level)}'}} and the same target."


def _harm(numbers: Numbers, before: Numbers, done: Sequence[Check]) -> str:
    if numbers.get("all_active") == 0.0 and before.get("all_active") != 0.0:
        return "a transistor would leave its active region."
    if numbers.get("fully_on") == 0.0 and before.get("fully_on") == 1.0:
        return "a transistor that works as a switch would no longer turn on fully."
    if numbers.get("not_clipped") == 0.0 and before.get("not_clipped") == 1.0:
        return CLIPS
    if (numbers.get("supply_power_w") or 0) > MOST_POWER * max(before.get("supply_power_w") or 0, 1e-6):
        return f"the supplies would have to deliver {engineering(numbers['supply_power_w'], 'W')}."
    lost = next((check for check in done if judge(check, numbers)["ok"] is False), None)
    return f"it would spoil {lost.what}." if lost else ""


def _lost_gain(numbers: Numbers, before: Numbers, checks: Sequence[Check]) -> str:
    """Nobody wants a target at the price of the amplifier. Only gain and distortion are met by giving up gain."""
    if any(check.what in ("gain", "thd_percent") for check in checks):
        return ""
    was, now = before.get("gain"), numbers.get("gain")
    return f"the gain would drop from {was:.3g} to {now:.3g} V/V." if was and now and abs(now) < MOST_LOST * abs(was) else ""


def _off(check: Check, numbers: Numbers) -> float:
    """Distance to the target on a log scale. Positive is too high."""
    value = numbers.get(check.what)
    if value is None or value * check.target <= 0:
        return math.inf
    aim = {"about": 0.0, "at least": AIM, "at most": -AIM}[check.rule]
    return math.log(value / check.target) - aim


def _turn(circuit: Circuit, start: Numbers, move: Move, check: Check, look: Look) -> tuple[Circuit, Numbers] | None:
    """Scale the parts of a move until the target fits. None if they have no influence."""
    sizes = {name: value_of(circuit, name) for name in move.parts}
    tried: dict[tuple[float, ...], tuple[Circuit, Numbers]] = {tuple(sizes.values()): (circuit, start)}

    def test(values: Sequence[float]) -> float:
        key = tuple(values)
        if key not in tried:
            changed = with_values(circuit, dict(zip(sizes, key)))
            tried[key] = (changed, look(changed))
        return _off(check, tried[key][1])

    def tried_at(values: Sequence[float]) -> Numbers:
        test(values)
        return tried[tuple(values)][1]

    def scaled(log: float) -> list[float]:
        return [size * math.exp(log) for size in sizes.values()]

    first = test(list(sizes.values()))
    points = [(0.0, first)]
    step = 0.2
    second = test(scaled(step))
    if not math.isfinite(second) or (math.isfinite(first) and abs(second - first) < FEELS * step):
        return None
    points.append((step, second))
    for _ in range(ROUNDS):
        (x0, y0), (x1, y1) = points[-2:]
        if not (math.isfinite(y0) and math.isfinite(y1)) or y1 == y0 or abs(y1) < 0.004:
            break
        x2 = x1 - max(min(y1 * (x1 - x0) / (y1 - y0), 1.6), -1.6)
        x2 = max(min(x2, math.log(MOST_FACTOR)), -math.log(MOST_FACTOR))
        if any(abs(x2 - x) < 1e-6 for x, _ in points):
            break
        points.append((x2, test(scaled(x2))))
    best = math.exp(min(points, key=lambda point: abs(point[1]))[0])
    exact = [size * best for size in sizes.values()]
    options = [[_usual(circuit, name, value) for name, value in zip(sizes, exact)]]
    if len(sizes) == 2 and not judge(check, tried_at(options[0]))["ok"]:
        near = [(value, *next_to(value, _series(circuit, name))) for name, value in zip(sizes, options[0])]
        is_pair = sizes[move.parts[0]] == sizes[move.parts[1]]
        options += [list(both) for both in zip(*near)] if is_pair else [[a, b] for a in near[0] for b in near[1]]
    if len(sizes) == 1:
        options += [[value] for value in next_to(options[0][0], _series(circuit, move.parts[0]))]
    for option in options:
        if judge(check, tried_at(option))["ok"] and len(sizes) == 2:
            break
    options = [option for option in options if tuple(option) in tried]
    kept = [tuple(option) for option in options]
    good = [key for key in kept if judge(check, tried[key][1])["ok"]]
    chosen = min(good or kept, key=lambda key: abs(_off(check, tried[key][1])))
    return tried[chosen]


def _series(circuit: Circuit, name: str) -> str:
    return "E24" if circuit.part(name).kind == "R" else "E12"


def _usual(circuit: Circuit, name: str, value: float) -> float:
    return standard(value, _series(circuit, name))


def value_of(circuit: Circuit, name: str) -> float:
    return read_number(circuit.part(name).value.split()[0])


def with_values(circuit: Circuit, values: Mapping[str, float]) -> Circuit:
    lower = {name.lower(): value for name, value in values.items()}
    return replace(circuit, parts=tuple(
        replace(part, value=" ".join([f"{lower[part.name.lower()]:.6g}", *part.value.split()[1:]])) if part.name.lower() in lower else part
        for part in circuit.parts))


def with_settings(circuit: Circuit, settings: Mapping[str, Any]) -> Circuit:
    """Set values by hand: R, C and L, the level of a DC source, the peak of a sine source, the high level of a pulse or clock, or data of a transistor."""
    for name, value in settings.items():
        if any(_is_gate(circuit, each) for each in re.split(r"[,\s]+", name)):
            raise DesignError(f"{name} is a logic part. It has no value or data to set.")
        if isinstance(value, Mapping):  # Such as {"M1": {"W": "20u"}}, or {"M1, M2": {...}} for a pair.
            for each in filter(None, re.split(r"[,\s]+", name)):
                circuit = with_device_data(circuit, each, value)
            continue
        try:
            part = circuit.part(name)
        except KeyError as error:
            raise DesignError(f"{error.args[0]} Parts: {', '.join(p.name for p in circuit.parts)}.") from None
        size = (peak_of if part.kind == "V" and "sin" in part.value.lower() else quantity)(value, name)
        if part.kind in "RCL":
            if size <= 0:
                raise DesignError(f"{name} must be above zero.")
            circuit = with_values(circuit, {name: size})
        elif part.kind == "V":
            if "sin" in part.value.lower():
                text = re.sub(r"(sin\s*\(\s*\S+\s+)\S+", lambda m: f"{m[1]}{size:.6g}", part.value, count=1, flags=re.I)
            elif re.search(r"\bpulse\s*\(", part.value, re.I):
                text = re.sub(r"(pulse\s*\(\s*\S+\s+)\S+", lambda m: f"{m[1]}{size:.6g}", part.value, count=1, flags=re.I)
            else:
                text = re.sub(r"^(dc\s+)?[-+]?[\d.]\S*", f"dc {size:.6g}", part.value, count=1, flags=re.I)
            circuit = replace(circuit, parts=tuple(replace(p, value=text) if p is part else p for p in circuit.parts))
        else:
            raise DesignError(f"The value of {name} cannot be set this way. For a transistor or diode say which data, such as {{'{name}': {{'beta': 200}}}} or {{'{name}': {{'W': '20u'}}}}.")
    return circuit


def _is_gate(circuit: Circuit, name: str) -> bool:
    return any(part.kind == "X" and name.lower() in (part.name.lower(), part.name[1:].lower()) and part.value.lower().startswith(LOGIC) for part in circuit.parts)


def _merged(original: Circuit, state: Tuned) -> list[dict[str, str]]:
    """One line per part, from its first to its final value."""
    found = {}
    for change in state.changes:
        name = change["part"]
        old, new = value_of(original, name), value_of(state.circuit, name)
        unit = {"R": "ohm", "C": "F", "L": "H"}[original.part(name).kind]
        if old != new:
            found[name] = {k: v for k, v in {**change, "from": engineering(old, unit), "to": engineering(new, unit)}.items() if v}
    return list(found.values())


def suggestion(view: View, check: Check) -> str:
    """What would help when no change of values does."""
    if reason := misfit(view, check.what):
        return reason
    if check.what == "gain":
        carrying = [s for s in view.stages if s.role != "bias"]
        if carrying and all(s.is_follower for s in carrying) and check.target > 1:
            return "A follower has a gain just below 1, whatever its parts are. Put a gain stage in front of it: a common emitter or common source."
        if found := bypass_values(view, check):
            s, _, ohms, farads = found
            return (f"Add a resistor of about {engineering(ohms, 'ohm')} in series with a capacitor of about {engineering(farads, 'F')} "
                    f"from the {'emitter' if s.family == 'bjt' else 'source'} of {s.name} to ground. The gain rises for signals and the bias stays as it is.")
        for s in view.stages:
            if s.role not in ("common emitter", "common source"):
                continue
            most = view.measured.get("v_per_v", 0) * s.load / s.small / max(s.gain, 1e-9)
            if check.target >= most:
                return (f"{s.name} can give about {most:.3g} V/V in total at this bias, even with no resistance left below it. "
                        "More needs a second gain stage, a higher supply, or a lighter load.")
        if any(p.kind.startswith("op-amp") for p in view.parts.values()):
            return "Check that the output stays within the supplies at this gain, and that gain times frequency stays below the op-amp's gain-bandwidth. Otherwise split the gain over two op-amps."
    if check.what in ("low_3db_hz", "high_3db_hz") and not any(p.kind in CAPACITORS for p in view.parts.values()):
        return "There is no capacitor to set this edge. Add one: in series for a low cutoff, across the output or feedback resistor for a high one."
    if check.what.startswith("current:"):
        part = next((p for p in view.parts.values() if p.name.lower() == check.what[8:].lower() and p.kind == "resistor"), None)
        supply = max(view.study.roles.supplies.values(), default=0) - min([0, *view.study.roles.supplies.values()])
        supply = max(supply, view.digital.high) if view.digital else supply
        if part and (needs := check.target * float(part.values["resistance"])) > 0.95 * supply:
            return (f"{engineering(check.target, 'A')} through {part.name} needs {engineering(needs, 'V')}, but the supply gives {engineering(supply, 'V')}. "
                    f"Use a smaller {part.name} or a higher supply.")
    if check.what == "output_ohm":
        return "Add a follower at the output. Its output resistance is close to 1/gm."
    return "The other targets or fixed parts leave no room. Loosen one of them."


def is_worse(numbers: Numbers, before: Numbers) -> bool:
    """Whether a changed circuit clips or has lost a transistor that worked before."""
    return bool(_harm(numbers, before, ()))
