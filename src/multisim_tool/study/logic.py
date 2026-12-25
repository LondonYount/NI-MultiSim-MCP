# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""What a logic circuit does: the truth table of its gates, or the states it steps through with its clock."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import product
from typing import Any

from ..connection import Multisim
from ..draw.request import GROUND, Wanted, is_open, logic_pins
from ..netlist import Circuit, Part
from ..parts.logic import CHIP, CLOCK, LOOKERS, is_logic, is_supply_name
from ..simulate import Result, SimulationError, Transient, simulate

MOST_INPUTS = 6  # 64 rows.
MOST_LATCH_INPUTS = 4  # 31 steps.
STEP = 10e-6  # Seconds for each row, long after the slowest gate.
POINTS = 20  # In each row or half clock period.
MOST_OUTPUTS = 12  # In one table.
MOST_LINES = 20
CYCLES = 34  # Enough to see a 4-bit counter come round twice.
SETTLED = 0.9  # Of a row or a clock period.
LOW, HIGH = 0.3, 0.7  # Of the supply. Between them a level is neither.
MEMORY = {"d flip-flop", "jk flip-flop", "t flip-flop", "sr flip-flop", "d latch"}
_SWITCHES = {"switch", "two-way switch"}
_MOVING = ("pulse ", "clock ", "ac ", "piecewise ", "triangle ")


@dataclass(frozen=True)
class LogicStudy:
    summary: Mapping[str, Any]
    circuit: Circuit | None = None
    analysis: Transient | None = None
    result: Result | None = None


@dataclass(frozen=True)
class _Drive:
    """What sets an input: a source, or a switch."""

    net: str
    names: tuple[str, ...]
    moving: bool


def has_logic(parts: Iterable[Wanted]) -> bool:
    return any(is_logic(part.kind) and part.kind != CLOCK for part in parts)


def study_logic(multisim: Multisim, circuit: Circuit, parts: Sequence[Wanted]) -> LogicStudy:
    """`parts` have the same net names as the circuit."""
    logic = [part for part in parts if is_logic(part.kind)]
    drives = _drives(parts, logic)
    outputs = _outputs(parts, logic)
    volts = high_level(circuit)
    if _remembers(circuit, logic):
        return _states(multisim, circuit, parts, logic, drives, outputs, volts)
    if not drives:
        return LogicStudy({"notes": ["No source or switch sets an input of the logic, so there is no truth table."]})
    if len(drives) > MOST_INPUTS:
        return LogicStudy({"inputs": [drive.net for drive in drives], "outputs": outputs, "notes": [
            f"There are {len(drives)} inputs. A truth table is made for at most {MOST_INPUTS}; use simulate_circuit with a transient for chosen inputs."]})
    return _truth_table(multisim, circuit, drives, outputs, volts)


# What there is


def _pins(logic: Sequence[Wanted], which: int) -> list[str]:
    return [part.nets[pin] for part in logic for pin in logic_pins(part)[which] if not is_open(part.nets[pin])]


def _drives(parts: Sequence[Wanted], logic: Sequence[Wanted]) -> list[_Drive]:
    taken = {net for net in _pins([part for part in logic if part.kind != CLOCK], 1)} | {GROUND}
    found = []
    for net in sorted(set(_pins(logic, 0)) - taken, key=_natural):
        sources = [part for part in parts if part.kind.endswith("voltage") and set(part.nets.values()) == {net, GROUND} or part.kind == CLOCK and net in part.nets.values()]
        switches = [part for part in parts if part.kind in _SWITCHES and net in part.nets.values()]
        moving = any(part.kind.startswith(_MOVING) or part.kind == CLOCK for part in sources)
        if sources and (moving or not is_supply_name(net)):
            found.append(_Drive(net, tuple(part.name for part in sources), moving))
        elif switches and not sources:
            found.append(_Drive(net, tuple(part.name for part in switches), False))
    return found


def _outputs(parts: Sequence[Wanted], logic: Sequence[Wanted]) -> list[str]:
    """Every result that leaves the logic, or has a name, or goes to something that shows it."""
    given = list(dict.fromkeys(_pins([part for part in logic if part.kind != CLOCK], 1)))
    used = set(_pins(logic, 0))
    seen = {net for part in parts if part.kind in LOOKERS for net in part.nets.values()}
    found = [net for net in given if net not in used or net in seen or not net.isdigit()]
    if len(found) > MOST_OUTPUTS:  # Then only the results, not what goes on inside.
        found = [net for net in found if net not in used or net in seen][:MOST_OUTPUTS] or found[:MOST_OUTPUTS]
    return sorted(found, key=_natural)


def _natural(name: str) -> list[tuple[int, int, str]]:
    return [(0, int(piece), "") if piece.isdigit() else (1, 0, piece.lower()) for piece in re.split(r"(\d+)", name) if piece]


def _remembers(circuit: Circuit, logic: Sequence[Wanted]) -> bool:
    """Flip-flops, chips with a clock, or gates in a ring such as a latch made of two NANDs."""
    blocks = {block.name.lower(): block.text for block in circuit.subcircuits}
    for part in logic:
        if part.kind in MEMORY:
            return True
        if part.kind == CHIP and (its := _listed(circuit, part.name)) and re.search(r"/clock\b|\bd_(d|jk|t|sr)?(ff|latch)\b", blocks.get(its.value.split()[0].lower(), ""), re.I):
            return True
    after: dict[str, set[str]] = {}
    for part in logic:
        ins, outs = logic_pins(part)
        for pin in ins:
            after.setdefault(part.nets[pin], set()).update(part.nets[out] for out in outs)
    return any(_comes_back(net, after) for net in after)


def _comes_back(start: str, after: Mapping[str, set[str]]) -> bool:
    seen, waiting = set(), [start]
    while waiting:
        for net in after.get(waiting.pop(), ()):
            if net == start:
                return True
            if net not in seen:
                seen.add(net)
                waiting.append(net)
    return False


def _listed(circuit: Circuit, name: str) -> Part | None:
    return next((part for part in circuit.parts if name.lower() in (part.name.lower(), part.name[1:].lower())), None)


def high_level(circuit: Circuit) -> float:
    levels = [float(level) for block in circuit.subcircuits for level in re.findall(r"\bout_high\s*=\s*([\d.]+)", block.text)]
    return max(levels, default=5.0)


def _bit(volts: float, high: float) -> str:
    return "0" if volts < LOW * high else "1" if volts > HIGH * high else "x"


def _at(result: Result, net: str, time: float, high: float) -> str:
    points = result.points
    low, top = 0, len(points) - 1
    while low < top:
        middle = (low + top + 1) // 2
        low, top = (middle, top) if points[middle] <= time else (low, middle - 1)
    return _bit(result[f"V({net})"][low], high)


# Gates


def _truth_table(multisim: Multisim, circuit: Circuit, drives: Sequence[_Drive], outputs: Sequence[str], volts: float) -> LogicStudy:
    """All combinations one after the other, like counting up in binary. The first input is the slowest."""
    rows = list(product("01", repeat=len(drives)))
    kept = _without_drives(circuit, drives)
    counting = []
    for place, drive in enumerate(drives):
        half = STEP * 2 ** (len(drives) - 1 - place)
        counting.append(Part(f"Vcount{place}", (drive.net, GROUND), f"dc 0 pulse(0 {volts:g} {half:g} 1n 1n {half:g} {2 * half:g})"))
    counted = replace(circuit, parts=(*kept, *counting))
    analysis = Transient(STEP * len(rows), STEP / POINTS)
    result = simulate(multisim, counted, analysis)
    names = [drive.net for drive in drives]
    table = [f"{' '.join(row)} | {' '.join(_at(result, net, (number + SETTLED) * STEP, volts) for net in outputs)}" for number, row in enumerate(rows)]
    return LogicStudy({"inputs": names, "outputs": list(outputs), "truth_table": [f"{' '.join(names)} | {' '.join(outputs)}", *table],
                       "notes": ["For the truth table the inputs counted through all combinations. The sources of the circuit itself were left out for that."]},
                      counted, analysis, result)


def _without_drives(circuit: Circuit, drives: Sequence[_Drive]) -> list[Part]:
    gone = {name.lower() for drive in drives for name in drive.names}
    return [part for part in circuit.parts if part.name.lower() not in gone and part.name[1:].lower() not in gone]


# Latches


def _latch(multisim: Multisim, circuit: Circuit, drives: Sequence[_Drive], outputs: Sequence[str], volts: float) -> LogicStudy:
    """One input changes at a time, through all combinations and back, so that each hold follows both a set and a reset."""
    there = [tuple(f"{number ^ number >> 1:0{len(drives)}b}") for number in range(2 ** len(drives))]
    walk = [*there, *reversed(there[:-1])]
    try:
        return _walked(multisim, circuit, drives, outputs, volts, walk)
    except SimulationError:  # All inputs low may be the hold, which has no state at the start.
        return _walked(multisim, circuit, drives, outputs, volts, [tuple("10"[int(bit)] for bit in row) for row in walk])


def _walked(multisim: Multisim, circuit: Circuit, drives: Sequence[_Drive], outputs: Sequence[str], volts: float,
            walk: Sequence[tuple[str, ...]]) -> LogicStudy:
    sources = []
    for place, drive in enumerate(drives):
        levels = [int(row[place]) * volts for row in walk]
        corners = [f"0 {levels[0]:g}"]
        for number, (old, new) in enumerate(zip(levels, levels[1:]), 1):
            if old != new:
                corners += [f"{number * STEP:g} {old:g}", f"{number * STEP + 1e-9:.10g} {new:g}"]
        corners.append(f"{len(walk) * STEP:g} {levels[-1]:g}")
        sources.append(Part(f"Vstep{place}", (drive.net, GROUND), f"dc {levels[0]:g} pwl({' '.join(corners)})"))
    stepped = replace(circuit, parts=(*_without_drives(circuit, drives), *sources))
    analysis = Transient(STEP * len(walk), STEP / POINTS)
    result = simulate(multisim, stepped, analysis)
    names = [drive.net for drive in drives]
    lines = [f"{number}: {' '.join(row)} | {' '.join(_at(result, net, (number - 1 + SETTLED) * STEP, volts) for net in outputs)}" for number, row in enumerate(walk, 1)]
    return LogicStudy({"inputs": names, "outputs": list(outputs), "steps": [f"step: {' '.join(names)} | {' '.join(outputs)}", *lines],
                       "notes": ["This circuit holds a state and has no clock, so its inputs were changed one at a time. Where the same inputs give different "
                                 "outputs, it holds the earlier state. The sources of the circuit itself were left out for that."]},
                      stepped, analysis, result)


# Flip-flops and counters


def _states(multisim: Multisim, circuit: Circuit, parts: Sequence[Wanted], logic: Sequence[Wanted], drives: Sequence[_Drive],
            outputs: Sequence[str], volts: float) -> LogicStudy:
    clock = _clock(parts, logic, drives)
    if clock is None and 0 < len(drives) <= MOST_LATCH_INPUTS:
        return _latch(multisim, circuit, drives, outputs, volts)
    if clock is None and any(drive.moving for drive in drives):
        return _changes(multisim, circuit, parts, drives, outputs, volts)
    if clock is None:
        return LogicStudy({"inputs": [drive.net for drive in drives], "outputs": list(outputs), "notes": [
            "This circuit holds a state, but nothing clocks it. Put a pulse or clock source at the clock input to see the states."]})
    net, period = clock
    analysis = Transient(CYCLES * period, period / (2 * POINTS))
    result = simulate(multisim, circuit, analysis)
    edges = _rising(result, net, volts)
    inputs = [drive.net for drive in drives if drive.net != net]
    shown = [out for out in outputs if out != net]
    rows = []
    for number, edge in enumerate(edges):
        later = edges[number + 1] if number + 1 < len(edges) else edge + period
        if later > result.points[-1] + period / 100:
            break  # The last period is not complete.
        end = later - (1 - SETTLED) * 0.1 * period
        rows.append((tuple(_at(result, one, edge - 0.01 * period, volts) for one in inputs), tuple(_at(result, one, end, volts) for one in shown)))
    first = tuple(_at(result, one, max(edges[0] - 0.01 * period, 0.0), volts) for one in shown) if edges else ()
    summary: dict[str, Any] = {"clock": net, "clock_hz": 1 / period, "inputs": inputs, "outputs": shown}
    header = " | ".join(filter(None, [" ".join(inputs), " ".join(shown)]))
    summary["states"] = [f"clock: {header}", f"start: {' | '.join(filter(None, [' '.join('-' for _ in inputs), ' '.join(first)]))}"]
    cycle = _cycle([first, *(state for _, state in rows)])
    enough = cycle[0] + cycle[1] if cycle and not any(drive.moving for drive in drives if drive.net != net) else len(rows)
    summary["states"] += [f"{number}: {' | '.join(filter(None, [' '.join(ins), ' '.join(state)]))}" for number, (ins, state) in enumerate(rows[:enough], 1)]
    if cycle:
        summary["repeats_after"] = cycle[1]
    if enough > MOST_LINES and not cycle:
        summary["states"] = summary["states"][:2 + MOST_LINES]
    summary["notes"] = ["Each line is the state after one more rising edge of the clock, just before the next one. Inputs are read at the edge."]
    return LogicStudy(summary, circuit, analysis, result)


def _changes(multisim: Multisim, circuit: Circuit, parts: Sequence[Wanted], drives: Sequence[_Drive], outputs: Sequence[str], volts: float) -> LogicStudy:
    """Pulses that set and reset a latch: what everything is after each change."""
    periods = [period for part in parts if any(part.name in drive.names for drive in drives) if (period := _period(part))]
    if not periods:
        return LogicStudy({"inputs": [drive.net for drive in drives], "outputs": list(outputs), "notes": ["No source at the logic repeats. Use simulate_circuit with a transient."]})
    analysis = Transient(2 * max(periods), min(periods) / (10 * POINTS))
    result = simulate(multisim, circuit, analysis)
    nets = [*(drive.net for drive in drives), *outputs]
    traces = [result[f"V({net})"] for net in nets]
    lines, last = [], ()
    for number, time in enumerate(result.points):
        now = tuple(_bit(trace[number], volts) for trace in traces)
        if "x" not in now and now != last:
            lines.append(f"{time * 1e3:.4g} ms: {' '.join(now[:len(drives)])} | {' '.join(now[len(drives):])}")
            last = now
    names = f"{' '.join(nets[:len(drives)])} | {' '.join(outputs)}"
    return LogicStudy({"inputs": nets[:len(drives)], "outputs": list(outputs), "changes": [f"time: {names}", *lines[:2 * MOST_LINES]],
                       "notes": ["This circuit holds a state and has no clock. Each line shows the levels after an input or an output changed."]}, circuit, analysis, result)


def _clock(parts: Sequence[Wanted], logic: Sequence[Wanted], drives: Sequence[_Drive]) -> tuple[str, float] | None:
    """The net that clocks the flip-flops and its period."""
    pins = {part.nets[pin] for part in logic for pin in logic_pins(part)[0] if re.fullmatch(r"~?\d?(CLK|CLOCK|CP|CK|EN|IN[AB]|UP|DOWN|G|C)\d?", pin, re.I)}
    periods = {drive.net: period for drive in drives if drive.moving
               if (period := next((_period(part) for part in parts if part.name in drive.names), 0.0))}
    named = {net: period for net, period in periods.items() if net in pins}
    return min(named.items(), key=lambda one: (one[1], one[0]), default=None)


def _period(part: Wanted) -> float:
    if period := float(part.values.get("period", 0.0) or 0.0):
        return period
    hertz = float(part.values.get("frequency", 0.0) or 0.0)
    return 1 / hertz if hertz else 0.0


def _rising(result: Result, net: str, high: float) -> list[float]:
    trace = result[f"V({net})"]
    return [result.points[i] for i in range(1, len(trace)) if trace[i - 1] < high / 2 <= trace[i]]


def _cycle(states: Sequence[tuple[str, ...]]) -> tuple[int, int] | None:
    """Where the states begin to repeat, and after how many clocks. Seen twice to be sure."""
    for start in range(len(states) // 3):
        for length in range(1, (len(states) - start) // 2 + 1):
            if all(states[i] == states[i + length] for i in range(start, len(states) - length)):
                return start, length
    return None
