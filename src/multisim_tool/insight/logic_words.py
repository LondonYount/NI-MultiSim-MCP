# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""What the logic of a circuit does, in words, and what is wrong with it."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING

from ..design.sums import engineering as e
from ..design.sums import standard
from ..draw.request import GROUND, Wanted, is_open, logic_pins
from ..parts.logic import CHIP, CLOCK, LOOKERS, is_logic
from .digital import is_follower, is_weak, left_across

if TYPE_CHECKING:
    from .stages import Stage, View

MOST_TOLD = 12  # Parts, each in a sentence.
BEYOND = 1.0  # Volts outside the supply that are still no reason to warn.
BROKEN, LIMITS, WATCH = 0, 1, 2  # As in explain.py.
_WORDS = {"and gate": ("AND", False), "nand gate": ("AND", True), "or gate": ("OR", False), "nor gate": ("OR", True), "xor gate": ("XOR", False),
          "xnor gate": ("XOR", True), "buffer": ("", False), "inverter": ("", True)}
_SAME = {  # Chips that hold nothing but gates of one kind.
    "nand gate": "00 03 10 12 13 20 30 37 38 132 4011 4012 4023 4068 4093", "nor gate": "02 27 28 33 4001 4002 4025", "inverter": "04 05 06 14 16 4049 4069 40106",
    "buffer": "07 17 34 4050", "and gate": "08 09 11 15 21 4073 4081 4082", "or gate": "32 4071 4072 4075", "xor gate": "86 136 386 4030 4070", "xnor gate": "266 4077"}
_KIND_OF = {number: kind for kind, numbers in _SAME.items() for number in numbers.split()}
_FLIP_FLOPS = {
    "d flip-flop": "takes over the level of {D} at each active clock edge", "jk flip-flop": "is set by {J}, cleared by {K}, and toggles when both are high, at each active clock edge",
    "t flip-flop": "toggles at each active clock edge while {T} is high", "sr flip-flop": "is set by {S} and cleared by {R} at each active clock edge",
    "d latch": "follows {D} while its enable input is high, and holds the last level after that"}


def tell_logic(view: View) -> list[str]:
    if view.digital is None:
        return []
    logic = [part for part in view.parts.values() if is_logic(part.kind) and part.kind != CLOCK]
    told = [_part(part) for part in logic] if len(logic) <= MOST_TOLD else [_counted(logic)]
    its = view.study.summary.get("logic", {})
    if "states" in its:
        told.append(_sequence(view, its))
    elif "truth_table" in its:
        told.append("The logic keeps no state: its outputs depend only on the inputs at that moment, as the truth table shows.")
    elif "steps" in its or "changes" in its:
        told.append("The gates are joined in a loop or contain flip-flops, so the circuit keeps a state that also depends on what came before.")
    told += [_display(part) for part in view.parts.values() if part.kind == "hex display"]
    told += [f"{name} works as a comparator: its output jumps between its two limits, depending on which input is higher. That is what a logic input needs."
             for name in view.digital.comparators]
    return [*told, *(_switch(view, s) for s in view.digital.switches), *_lights(view), *_filtered(view)]


# Parts


def _part(part: Wanted) -> str:
    ins, outs = ([part.nets[pin] for pin in pins] for pins in logic_pins(part))
    kind = _kind(part)
    name = f"{part.name} ({part.number})" if part.number else part.name
    ins, outs = ["an open input" if is_open(net) else net for net in ins], [net for net in outs if not is_open(net)]
    if kind in _WORDS and len(outs) == 1:
        word, is_inverted = _WORDS[kind]
        text = f" {word} ".join(ins)
        text = f"NOT ({text})" if is_inverted and len(ins) > 1 else f"NOT {text}" if is_inverted else text
        return f"{name} is {'an' if kind[0] in 'aeiox' else 'a'} {kind}: {outs[0]} = {text}."
    if kind in _FLIP_FLOPS and outs and (does := _flip_flop(part, kind)):
        return f"{name} is a {kind[0].upper()}{kind[1:]}: {outs[0]} {does}."
    return f"{name} is a logic chip" + (f" that sets {', '.join(outs)}." if outs else ".")


def _kind(part: Wanted) -> str:
    """The kind of gate, also for a chip that holds only such gates."""
    if part.kind != CHIP:
        return part.kind
    base = re.match(r"(?:74[A-Z]*(\d+)|(4\d{3,4}))", part.number.upper())
    return _KIND_OF.get((base[1] or base[2]) if base else "", CHIP)


def _flip_flop(part: Wanted, kind: str) -> str:
    nets = {pin.upper(): net for pin, net in part.nets.items()}
    if kind == "d flip-flop" and nets.get("D") and nets["D"] == nets.get("~Q"):
        return "toggles at each active clock edge, because its D input gets the opposite of Q"
    try:
        return _FLIP_FLOPS[kind].format(**{pin: net for pin, net in nets.items() if pin.isalpha()})
    except KeyError:
        return ""  # Other pin names than usual.


def _counted(logic: Sequence[Wanted]) -> str:
    kinds = Counter(part.number or part.kind for part in logic)
    return f"There are {len(logic)} logic parts: {', '.join(f'{count} x {name}' for name, count in kinds.most_common())}."


def _display(part: Wanted) -> str:
    return f"{part.name} shows one hexadecimal digit. Its bits from high to low are {', '.join(_shown(part))}."


def _shown(part: Wanted) -> list[str]:
    """Pin 1 is the lowest bit."""
    return [part.nets[pin] for pin in sorted(part.nets, reverse=True)]


# States


def _sequence(view: View, its) -> str:
    length = its.get("repeats_after")
    start = f"{its['clock']} clocks the circuit with {e(its['clock_hz'], 'Hz')}."
    if not length:
        return f"{start} Within the simulated time its states do not repeat."
    if length == 1:
        return f"{start} Its state does not change: check what its other inputs allow."
    order = _count_order(view, its)
    text = f"{start} Its states repeat after {length} clocks."
    if order:
        nets, way = order
        text += f" It counts {way}, where {nets[0]} is the lowest bit."
    return f"{text} {_frequencies(its)}"


def _cycle(its) -> list[list[int]]:
    """One full round of the states. A bit that is neither high nor low counts as low."""
    rows = [[int(bit == "1") for bit in row.split(": ")[1].split(" | ")[-1].split()] for row in its["states"][2:]]
    return rows[-its["repeats_after"]:]


def _frequencies(its) -> str:
    rows, found = _cycle(its), []
    for place, net in enumerate(its["outputs"]):
        rises = sum(1 for before, now in zip([rows[-1], *rows], rows) if now[place] and not before[place])
        if rises:
            found.append(f"{net} {e(its['clock_hz'] * rises / len(rows), 'Hz')}")
    return f"Average frequencies: {', '.join(found)}." if found else "No output moves."


def _count_order(view: View, its) -> tuple[list[str], str] | None:
    """The outputs from the lowest bit on, when they count."""
    opposite = {part.nets[pin] for part in view.parts.values() if is_logic(part.kind) for pin in logic_pins(part)[1] if pin.startswith("~")}
    places = [place for place, net in enumerate(its["outputs"]) if net not in opposite]
    rows = _cycle(its)
    for chosen in (places, *([place for place in places if place != left] for left in places)):  # One output may be a carry.
        for order in (chosen, chosen[::-1]):
            values = [sum(row[place] << bit for bit, place in enumerate(order)) for row in rows]
            top = max(values, default=0)
            if len(order) < 2 or top < 2 or min(values) or len(set(values)) != len(values):
                continue
            steps = {(now - before) % (top + 1) for before, now in zip([values[-1], *values], values)}
            if steps in ({1}, {top}):
                return [its["outputs"][place] for place in order], f"up from 0 to {top}" if steps == {1} else f"down from {top} to 0"
    return None


# Analog parts around the logic


def _switch(view: View, s: Stage) -> str:
    least, most = left_across(view, s)
    if is_follower(view, s):
        return f"{s.name} is driven by logic levels and carries {e(s.amps, 'A')} at rest. Its {'emitter' if s.family == 'bjt' else 'source'} follows the level in front of it."
    text = f"{s.name} works as a switch for logic levels, not as an amplifier."
    if most > 2 * least:
        text += f" {e(least, 'V')} are left across it when it is on, {e(most, 'V')} when it is off."
    return f"{text} At rest it carries {e(s.amps, 'A')} with {e(s.volts, 'V')} across it."


def _lights(view: View) -> Iterator[str]:
    for part in view.parts.values():
        ends = [net for net in part.nets.values() if not view.is_rail(net)] if part.kind == "led" else []
        resistor = next((r for net in ends if net in view.digital.nets for r in view.at(net) if r.kind == "resistor"), None)
        if resistor is not None:
            amps = abs(view.study.summary["currents"].get(resistor.name, {}).get("a", 0.0))
            yield f"{part.name} shows a level, and {resistor.name} sets its current: " + (f"{e(amps, 'A')} at rest." if amps > 1e-6 else "at rest it is dark.")


def _filtered(view: View) -> Iterator[str]:
    if not (its := view.digital.low_pass):
        return
    text = (f"{its.resistor} and {its.capacitor} smooth the output {its.start} of {view.digital.owners[its.start]}: R*C = {e(its.ohms, 'ohm')} x {e(its.farads, 'F')} "
            f"= {e(its.tau, 's')}, a low-pass with its corner at {e(its.hertz, 'Hz')}.")
    if wave := view.study.summary.get("waveforms", {}).get(its.out):
        text += f" With the present input {its.out} moves between {e(wave['lowest'], 'V')} and {e(wave['highest'], 'V')}."
    yield text


# Faults: how serious, the problem, why, what to do, and which targets it touches


Fault = tuple[int, str, str, str, str]


def logic_faults(view: View) -> Iterator[Fault]:
    yield from _inputs(view)
    yield from _fights(view)
    if view.digital is None:
        return
    for s in view.digital.switches:
        if is_weak(view, s):
            yield _weak(view, s)
    yield from _reversed_displays(view)
    yield from _levels(view)


def _inputs(view: View) -> Iterator[Fault]:
    why = "The simulator counts it as low. The input of a real chip picks up noise, and TTL usually reads it as high."
    for part in view.parts.values():
        for pin in logic_pins(part)[0] if is_logic(part.kind) else ():
            net = part.nets[pin]
            if is_open(net) or net != GROUND and len(view.at(net)) == 1:
                yield WATCH, f"Input {pin} of {part.name} is not connected.", why, f"Join {pin} to the supply, to ground, or to the net where it belongs.", ""
            elif net != GROUND and all(_only_reads(other, net) for other in view.at(net)):
                yield WATCH, f"Nothing sets net {net}.", f"Only inputs are connected to it. {why}", f"Connect a source, a switch or an output to {net}.", ""


def _only_reads(part: Wanted, net: str) -> bool:
    return part.kind in LOOKERS or is_logic(part.kind) and all(part.nets[pin] != net for pin in logic_pins(part)[1])


def _levels(view: View) -> Iterator[Fault]:
    """Inputs of chips stand their own supply and ground, and little beyond."""
    moving = view.study.results.get("transient")
    for net in sorted(view.digital.readers - view.digital.owners.keys()):
        seen = [view.dc(net), *(moving.traces.get(f"V({net})", ()) if moving else ())]
        worst = next((volts for volts in (min(seen), max(seen)) if not -BEYOND <= volts <= view.digital.high + BEYOND), None)
        if worst is not None:
            yield (LIMITS, f"{net} goes to {e(worst, 'V')}, but it feeds a logic input that is made for 0 V to {view.digital.high:g} V.",
                   "The simulator only sees low or high. A real chip can be destroyed.", f"Limit {net} with a series resistor and clamp diodes, or drive the input from a transistor.", "")


def _fights(view: View) -> Iterator[Fault]:
    """Chips are left out: some have outputs that are made to share a net."""
    given = [(part.nets[pin], part.name) for part in view.parts.values() if is_logic(part.kind) and part.kind != CHIP for pin in logic_pins(part)[1]]
    for net in sorted({net for net, _ in given if not is_open(net)}):
        if len(names := [name for its, name in given if its == net]) > 1:
            yield (BROKEN, f"{' and '.join(names)} both drive net {net}.", "When one output is high and the other low, they work against each other and the level is not defined.",
                   "Join the two signals with an OR or AND gate, or give each its own net.", "gain bias output")


def _weak(view: View, s: Stage) -> Fault:
    least, _ = left_across(view, s)
    resistor = next((r for r in view.at(s.control) if r.kind == "resistor" and not any(view.is_rail(net) for net in r.nets.values())), None)
    problem = f"{s.name} does not turn on fully: {e(least, 'V')} are left across it."
    if s.family != "bjt":
        return LIMITS, problem, "The level at its gate is not far enough above its threshold voltage, so it gets hot instead of switching.", "Use a MOSFET with a lower threshold, made for logic levels.", "bias output"
    why = f"A switch needs about a tenth of its collector current at the base. Here the base gets {e(s.base_amps, 'A')} for {e(s.amps, 'A')}, so the transistor gets hot instead of switching."
    fix = "Give the base more current."
    if resistor is not None:
        load = next((r for r in view.at(s.top) if r.kind == "resistor" and any(view.is_rail(net) for net in r.nets.values())), None)
        rail = next((view.dc(net) for net in load.nets.values() if net != s.top), 0.0) if load else 0.0
        amps = abs(rail) / float(load.values["resistance"]) if load else 0.0
        size = f" to about {e(standard(10 * max(view.digital.high - 0.7, 0.1) / amps), 'ohm')}" if amps else ""
        fix = f"Lower {resistor.name}{size}."
    return LIMITS, problem, why, fix, "bias output"


def _reversed_displays(view: View) -> Iterator[Fault]:
    its = view.study.summary.get("logic", {})
    order = _count_order(view, its) if its.get("repeats_after", 0) > 2 and "states" in its else None
    for part in view.parts.values() if order else ():
        if part.kind == "hex display" and _shown(part) == order[0]:
            yield (LIMITS, f"The bits of {part.name} are the wrong way round.", f"Its pin 1 is the lowest bit, but it gets {part.nets['1']}, the highest bit of the count. So it shows 8 for 1.",
                   f"Connect {', '.join(f'pin {pin} to {net}' for pin, net in zip(sorted(part.nets), order[0]))}.", "")


__all__ = ["logic_faults", "tell_logic"]
