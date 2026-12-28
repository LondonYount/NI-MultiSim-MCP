# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Measure a circuit without being told how.

Bias, currents, power, gain, bandwidth, input and output resistance, waveforms
and distortion: whatever makes sense for the sources in the circuit.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from ..connection import Multisim
from ..draw.request import GROUND, Wanted, is_open, logic_pins
from ..netlist import Circuit, Part
from ..parts.logic import CLOCK, is_logic
from ..simulate import (
    AcSweep, Gain, OperatingPoint, Result, SimulationError, Transient, distortion, gain, last_periods, simulate, simulate_loose, wave)
from ..simulate.analyses import Analysis
from ..simulate.measure import FAR_ABOVE
from .closed_models import closed_mosfets
from .logic import has_logic, study_logic
from .oscillation import oscillation
from .roles import SignalPath, Roles, find_roles, renamed, source_frequencies

SWEEP = AcSweep(1.0, 1e9, 20)
SLOW_SWEEP = AcSweep(1e-5, 1e9, 20)  # For gains that still rise at 1 Hz, such as an integrator.
NARROW = 2.0  # A band this narrow gets a finer sweep.
PERIODS, MOST_PERIODS = 5, 60
STEPS = 1000  # In the shortest period.
MOST_STEPS = 100_000
GATE_CURRENT = (("74LS", 8e-3), ("74HC", 25e-3), ("4", 1e-3))  # What an output of each family can deliver at 5 V.
ANY_GATE_CURRENT = 25e-3
CLIPPED = 0.1  # How far the waveform's gain may lie from the small-signal gain.
UNSETTLED = 0.02
SATURATED = 0.5  # Volts across the base-collector junction, which is about VCE = 0.2 V as in hand calculations.
TURNED_ON = 0.4
NOTHING = 1e-9  # Ampere.
TRANSISTORS = {"npn", "pnp", "nmos", "pmos"}


@dataclass(frozen=True)
class Study:
    circuit: Circuit  # With nets named by role.
    roles: Roles
    summary: Mapping[str, Any]
    results: Mapping[str, Result] = field(default_factory=dict)  # "dc", "ac", "transient".
    runs: Mapping[str, tuple[Circuit, Analysis]] = field(default_factory=dict)  # How "ac" and "transient" were made.
    helped: tuple[str, ...] = ()  # What was added because nets had no path to ground.


def measure(multisim: Multisim, circuit: Circuit, parts: Sequence[Wanted], output: str = "", loose: bool = False) -> Study:
    """`parts` are the parts of the circuit with the net at each named pin.

    `output` names the output net when it is known. Otherwise it is worked out.
    With `loose`, nets without a path to ground do not stop it; `helped` and the notes tell what was added.
    """
    roles = _ending_at(find_roles(parts), output)
    circuit = renamed(circuit, roles.names)
    notes = [*circuit.warnings, *roles.notes]
    try:
        bias, circuit, helped = simulate_loose(multisim, circuit, OperatingPoint()) if loose else (simulate(multisim, circuit, OperatingPoint()), circuit, [])
    except SimulationError:
        if not has_logic(parts) or roles.has_amplifier:
            raise
        return _without_bias(multisim, circuit, parts, roles, notes)
    notes += helped
    closed = closed_mosfets(multisim, circuit, parts, bias)
    if hidden := [part.name for part in parts if part.kind in TRANSISTORS and part.name not in closed and _is_block(circuit, part.name)]:
        notes.append(f"gm and region are not available for {', '.join(hidden)}: the maker's model hides them.")
    results, runs = {"dc": bias}, {}
    summary: dict[str, Any] = {
        "inputs": list(roles.inputs), "outputs": list(roles.outputs), "supplies": dict(roles.supplies),
        # Only nets of the sheet. The simulator also lists nodes inside each op-amp.
        "dc_volts": {net: _volts(bias, net) for net in circuit.nodes if net != "0" and "_open_" not in net},
        "currents": currents(circuit, bias), "transistors": transistors(circuit, bias) | closed,
        "supply_power_w": supply_power(parts, bias),
    }
    if has_logic(parts):
        named = [_with_names(part, roles.names) for part in parts]
        logic = study_logic(multisim, circuit, named)
        its = dict(logic.summary)
        notes += its.pop("notes", [])
        summary["logic"] = its
        if loose := sorted({part.name for part in parts if is_logic(part.kind) for pin, net in part.nets.items() if is_open(net) and pin not in logic_pins(part)[1]}):
            notes.append(f"{', '.join(loose)}: an input that is not connected counts as low here and in Multisim. A real chip needs it wired.")
        notes += overloaded_gates(named, logic.result or bias)
        if logic.result:
            results["transient"], runs["transient"] = logic.result, (logic.circuit, logic.analysis)
        if not roles.paths and (rates := _rates(parts, its)) and _drives_analog(parts, roles):
            moving, span, periods = _settled(multisim, circuit, roles, rates, PERIODS)
            results["transient"], runs["transient"] = moving, (circuit, span)
            summary["waveforms"], more = _waves(moving, roles, rates, periods)
            notes += more
        if not roles.has_amplifier or not roles.paths and source_frequencies(parts):
            return Study(circuit, roles, {**summary, "gain": {}, "notes": notes}, results, runs, tuple(helped))
    signals = {path.source: path for path in roles.paths}
    hertz = source_frequencies(parts)
    gains: dict[str, dict[str, Any]] = {}
    if signals and _is_rectifier(parts, roles):
        notes.append("No AC sweep: a diode circuit without an amplifier has no useful small-signal gain.")
    elif signals:
        for path in roles.paths:
            sweep, found, asked = _small_signal(multisim, circuit, path, hertz, _may_resonate(parts, hertz))
            if end := found.pop("still_rises_at_hz", None):
                notes.append(f"{path.end}: the gain still rises at {end:.3g} Hz, where the sweep ends, so the band has no -3 dB limits to give.")
            if far := found.get("resonance_at_hz"):
                notes.append(f"{path.end}: the op-amps resonate at {far / 1e6:.3g} MHz, where the gain is higher than in the band given here.")
            results.setdefault("ac", sweep)
            runs.setdefault("ac", (only_signal(circuit, path.source), asked))
            gains[f"{path.end} / {path.start}" if len(signals) == len({p.start for p in signals.values()})
                  else f"{path.end} / {path.source}"] = found
    if signals and hertz:
        periods = _periods(hertz, gains)
        try:
            moving, span, periods = _settled(multisim, circuit, roles, hertz, periods)
            results["transient"], runs["transient"] = moving, (circuit, span)
        except SimulationError as error:  # DC and AC are still good.
            return Study(circuit, roles, {**summary, "gain": gains, "notes": [*notes, f"No waveforms: {error}"]}, results, runs, tuple(helped))
        summary["waveforms"], more = _waves(moving, roles, hertz, periods)
        notes += more
        for (name, found), path in zip(gains.items(), _measured(roles, gains)):
            notes += _large_signal(name, found, path, moving, hertz)
        if len(hertz) > 1:
            notes.append(f"The sources have different frequencies. The waveforms cover {periods} periods of the lowest.")
    elif signals:
        notes.append("No waveforms: no source has a frequency.")
    elif runs_by_itself := oscillation(multisim, circuit, [_with_names(part, roles.names) for part in parts], roles.supplies):
        summary |= {"oscillation": dict(runs_by_itself.summary), "waveforms": dict(runs_by_itself.waves)}
        results["transient"], runs["transient"] = runs_by_itself.result, (runs_by_itself.circuit, runs_by_itself.analysis)
        notes.append("There is no signal source, but the circuit oscillates by itself. It was started with a small push, because a simulator has no noise.")
    elif not has_logic(parts):
        notes.append("There is no signal source, so only DC was simulated. If this is an oscillator, use simulate_circuit with a transient; "
                     "it may need a line such as `.ic v(net)=0.1` in a netlist to start.")
    return Study(circuit, roles, {**summary, "gain": gains, "notes": notes}, results, runs, tuple(helped))


def _without_bias(multisim: Multisim, circuit: Circuit, parts: Sequence[Wanted], roles: Roles, notes: Sequence[str]) -> Study:
    """A latch whose inputs only hold has no state of its own at the start, so no DC values can be calculated."""
    logic = study_logic(multisim, circuit, [_with_names(part, roles.names) for part in parts])
    if logic.result is None:
        raise SimulationError("No DC values could be calculated for this logic circuit. " + " ".join(logic.summary.get("notes", [])))
    its = dict(logic.summary)
    summary = {"inputs": list(roles.inputs), "outputs": list(roles.outputs), "supplies": dict(roles.supplies), "dc_volts": {}, "currents": {},
               "transistors": {}, "gain": {}, "notes": [*notes, "No DC values: with these inputs the circuit only holds its state, and at the start it has none.", *its.pop("notes", [])], "logic": its}
    return Study(circuit, roles, summary, {"transient": logic.result}, {"transient": (logic.circuit, logic.analysis)})


def _is_block(circuit: Circuit, name: str) -> bool:
    return any(part.kind == "X" and part.name[1:].lower() == name.lower() for part in circuit.parts)


def _with_names(part: Wanted, names: Mapping[str, str]) -> Wanted:
    return replace(part, nets={pin: names.get(net, net) for pin, net in part.nets.items()})


def _ending_at(roles: Roles, output: str) -> Roles:
    net = next((name for old, name in roles.names.items() if output and output.lower() in (old.lower(), name.lower())), None)
    if net is None or all(path.end == net for path in roles.paths):
        return roles
    sources = {path.source: path for path in roles.paths}  # One path per input is left.
    paths = tuple(replace(path, end=net, load="") for path in sources.values())
    return replace(roles, outputs=(net,), paths=paths, notes=())


def _measured(roles: Roles, gains: Mapping[str, Any]) -> Sequence[SignalPath]:
    return roles.paths if gains else ()


def _is_rectifier(parts: Sequence[Wanted], roles: Roles) -> bool:
    diodes = {"diode", "zener", "led", "bridge rectifier"}
    return not roles.has_amplifier and any(part.kind in diodes for part in parts)


# DC

def currents(circuit: Circuit, bias: Result) -> dict[str, dict[str, float]]:
    """Current and power of each part. A positive current enters at the first pin."""
    found: dict[str, dict[str, float]] = {}
    for part in circuit.parts:
        if part.kind in "RV" and f"I({part.name})" in bias.traces:
            amps = bias[f"I({part.name})"][0]
            volts = _volts(bias, part.nodes[0]) - _volts(bias, part.nodes[1])
            found[part.name] = {"a": amps if part.kind == "V" else math.copysign(amps, volts), "w": abs(volts * amps)}
        elif part.kind == "D" and f"{part.name}.id" in bias.traces:
            amps = bias[f"{part.name}.id"][0]
            volts = _volts(bias, part.nodes[0]) - _volts(bias, part.nodes[1])
            found[part.name] = {"a": amps, "w": abs(volts * amps)}
    return found


def overloaded_gates(parts: Sequence[Wanted], seen: Result) -> list[str]:
    """The gates of the simulator deliver any current. Say so when a resistor asks for more than a real one can."""
    notes = []
    for gate in parts:
        if not is_logic(gate.kind) or gate.kind == CLOCK:
            continue
        most = next((amps for start, amps in GATE_CURRENT if gate.number.upper().startswith(start)), ANY_GATE_CURRENT)
        for net in {gate.nets[pin] for pin in logic_pins(gate)[1]}:
            loads = [part for part in parts if part.kind == "resistor" and net in part.nets.values() and len(set(part.nets.values())) == 2]
            needed = sum(_most_current(part, seen) for part in loads)
            if needed > most:
                notes.append(f"{gate.name} would have to deliver {needed * 1e3:.3g} mA at {net}, but a real one gives about {most * 1e3:g} mA. "
                             "The simulation does not show this. Use a larger resistor or a transistor.")
    return notes


def _most_current(resistor: Wanted, seen: Result) -> float:
    ohms = float(resistor.values.get("resistance", 0.0))
    try:
        traces = [[0.0] * len(seen.points) if net == GROUND else seen[f"V({net})"] for net in resistor.nets.values()]
    except KeyError:
        return 0.0
    if not ohms:
        return 0.0
    return max((abs(a - b) for a, b in zip(*traces)), default=0.0) / ohms


def _volts(result: Result, net: str) -> float:
    return 0.0 if net == "0" else result[f"V({net})"][0]


def supply_power(parts: Sequence[Wanted], bias: Result) -> float:
    """What all DC sources deliver together."""
    total = 0.0
    for part in parts:
        if part.kind == "dc voltage" and f"I({part.name})" in bias.traces:
            total -= float(part.values.get("voltage", 0.0)) * bias[f"I({part.name})"][0]
    return total


def transistors(circuit: Circuit, bias: Result) -> dict[str, dict[str, Any]]:
    """Bias, small-signal values and region. Voltages count as positive in the usual direction."""
    found: dict[str, dict[str, Any]] = {}
    for part in circuit.parts:
        prefix = f"{part.name}."
        inside = {name[len(prefix):]: trace[0] for name, trace in bias.traces.items() if name.startswith(prefix)}
        if part.kind == "Q" and inside:
            found[part.name] = {
                "ic": abs(inside["ic"]), "ib": abs(inside["ib"]), "vce": inside["vbe"] - inside["vbc"],
                "vbe": inside["vbe"], "gm": inside["gm"],
                "ro_ohm": _output_ohm(inside.get("go", 0.0)), "region": _bjt_region(inside),
            }
        elif part.kind == "M" and inside:
            found[part.name] = {
                "id": abs(inside["id"]), "vgs": abs(inside["vgs"]), "vds": abs(inside["vds"]),
                "vth": abs(inside["von"]), "gm": inside["gm"], "vbs": inside.get("vbs", 0.0),
                "ro_ohm": _output_ohm(inside.get("gds", 0.0)), "region": _mos_region(inside),
            }
    return found


def _output_ohm(siemens: float) -> float | None:
    """The output resistance, or None when the model has none."""
    return 1 / siemens if siemens > 1e-11 else None


def _bjt_region(inside: Mapping[str, float]) -> str:
    if inside["vbe"] < TURNED_ON:
        return "reverse" if inside["vbc"] > TURNED_ON else "off"
    return "saturated" if inside["vbc"] > SATURATED else "active"


def _mos_region(inside: Mapping[str, float]) -> str:
    if abs(inside["id"]) < NOTHING:
        return "off"
    return "saturation" if abs(inside["vds"]) >= abs(inside["vdsat"]) else "triode"


# Small signals

def _may_resonate(parts: Sequence[Wanted], hertz: Sequence[float]) -> bool:
    """Not when the circuit is driven up there: then that peak is the band it is made for."""
    return sum(part.kind.startswith("op-amp") for part in parts) > 1 and max(hertz, default=0.0) < FAR_ABOVE


def _small_signal(
    multisim: Multisim, circuit: Circuit, path: SignalPath, hertz: Sequence[float], may_resonate: bool = False
) -> tuple[Result, dict[str, Any], AcSweep]:
    """One source at a time, so every gain belongs to one input."""
    driven = only_signal(circuit, path.source)
    for asked in (SWEEP, SLOW_SWEEP):
        sweep = simulate(multisim, driven, asked)
        drive = [1.0 + 0j] * len(sweep.points)  # The source gives exactly 1 V.
        whole = gain(sweep.points, sweep[f"V({path.end})"], drive, may_resonate)
        if whole.goes_on != "below":
            break
    if whole.low_edge and whole.high_edge and whole.high_edge < NARROW * whole.low_edge:
        whole = _narrow_band(multisim, driven, path, whole.peak_frequency)
    spot = min(max(hertz[0] if hertz else whole.peak_frequency, SWEEP.start), SWEEP.stop / 2)
    single = AcSweep(spot, 2 * spot, 1)
    here = simulate(multisim, driven, single)
    ratio = here[f"V({path.end})"][0]
    into = abs(here[f"I({path.source})"][0])
    outside = simulate(multisim, _driven_from_behind(circuit, path), single)
    found = {
        "peak_v_per_v": whole.peak, "peak_db": whole.peak_db, "peak_at_hz": whole.peak_frequency,
        "low_3db_hz": whole.low_edge, "high_3db_hz": whole.high_edge,
        "at_hz": spot, "v_per_v": abs(ratio), "db": 20 * math.log10(max(abs(ratio), 1e-30)),
        "phase_deg": math.degrees(math.atan2(ratio.imag, ratio.real)),
        "input_ohm": 1 / into if into > 1e-12 else None,
        "output_ohm": abs(outside[f"V({path.end})"][0]),
    }
    if whole.goes_on:
        found["still_rises_at_hz"] = whole.peak_frequency
    if whole.far_peak:
        found["resonance_at_hz"] = whole.far_peak  # Outside the band of the circuit.
    if path.load:
        found["output_ohm_without"] = path.load
    return sweep, found, asked


def _narrow_band(multisim: Multisim, driven: Circuit, path: SignalPath, middle: float) -> Gain:
    """A sharp peak falls between the steps of a wide sweep. Look closely."""
    found = None
    for around, points in ((1.3, 4000), (3.0, 1000)):
        sweep = simulate(multisim, driven, AcSweep(middle / around, middle * around, points))
        found = gain(sweep.points, sweep[f"V({path.end})"], [1.0 + 0j] * len(sweep.points))
        if found.low_edge and found.high_edge:
            break
    return found


def only_signal(circuit: Circuit, name: str) -> Circuit:
    """Give one source an AC value of 1 and all others 0."""
    def set_ac(part: Part) -> Part:
        if part.kind not in "VI":
            return part
        size = int(part.name.lower() == name.lower())
        rest = re.sub(r"\bac\b(\s+[-+]?[\d.][\w.+-]*){0,2}", " ", part.value, flags=re.I)
        wave_at = re.search(r"\b(sin|pulse|pwl|exp|sffm)\s*\(", rest, re.I)
        cut = wave_at.start() if wave_at else len(rest)
        return replace(part, value=" ".join(f"{rest[:cut]} ac {size} {rest[cut:]}".split()))

    return replace(circuit, parts=tuple(map(set_ac, circuit.parts)))


def _driven_from_behind(circuit: Circuit, path: SignalPath) -> Circuit:
    """Silence the inputs and push 1 A into the output: its voltage is then the resistance."""
    quiet = only_signal(circuit, "")
    parts = tuple(replace(part, value="1t") if part.name == path.load else part for part in quiet.parts)
    return replace(quiet, parts=(*parts, Part("I_measure_out", ("0", path.end), "dc 0 ac 1")))


# Waveforms

def _periods(hertz: Sequence[float], gains: Mapping[str, Mapping[str, Any]]) -> int:
    """How long to wait. A sharp filter needs about 1.5 / bandwidth to come within 1% of its final size."""
    needed = PERIODS
    for found in gains.values():
        low, high = found["low_3db_hz"], found["high_3db_hz"]
        for corner in (low, high):  # A slow corner below the signal needs five time constants to settle.
            if corner and corner < hertz[0]:
                needed = max(needed, 2 + math.ceil(5 / (2 * math.pi) * hertz[0] / corner))
        if len(hertz) == 1 and low and high and low < hertz[0] < high:
            needed = max(needed, 2 + math.ceil(1.5 * hertz[0] / (high - low)))
    return min(needed, MOST_PERIODS)


def _settled(multisim: Multisim, circuit: Circuit, roles: Roles, hertz: Sequence[float], periods: int) -> tuple[Result, Transient, int]:
    moving = simulate(multisim, circuit, span := _span(hertz, periods))
    if len(hertz) == 1 and periods < MOST_PERIODS and _waves(moving, roles, hertz, periods)[1]:
        periods = MOST_PERIODS  # Something slow that the AC sweep does not show.
        moving = simulate(multisim, circuit, span := _span(hertz, periods))
    return moving, span, periods


def _rates(parts: Sequence[Wanted], logic: Mapping[str, Any]) -> list[float]:
    """How often everything repeats. A counter makes that slower than its clock."""
    if rounds := logic.get("repeats_after"):
        return [logic["clock_hz"] / rounds]
    return source_frequencies(parts)


def _drives_analog(parts: Sequence[Wanted], roles: Roles) -> bool:
    given = {roles.names.get(part.nets[pin]) for part in parts if is_logic(part.kind) for pin in logic_pins(part)[1]}
    return any(net not in given for net in roles.outputs)


def _span(hertz: Sequence[float], periods: int = PERIODS) -> Transient:
    duration = periods / hertz[0]
    step = max(1 / hertz[-1] / STEPS, duration / MOST_STEPS)
    return Transient(duration, step)


def _waves(moving: Result, roles: Roles, hertz: Sequence[float], periods: int) -> tuple[dict[str, Any], list[str]]:
    """The last period of each input and output, when start-up effects have faded."""
    found, notes = {}, []
    for net in dict.fromkeys([*roles.inputs, *roles.outputs]):
        trace = moving[f"V({net})"]
        if len(hertz) > 1:
            found[net] = asdict(wave(moving.points, trace))
            continue
        last = wave(*last_periods(moving.points, trace, hertz[0]))
        found[net] = asdict(last)
        if _still_to_go(moving.points, trace, hertz[0], last.mean) > UNSETTLED * max(last.peak_to_peak, 1e-9):
            notes.append(f"{net} is still drifting after {periods} periods. Simulate longer for its final value.")
    return found, notes


def _still_to_go(time: Sequence[float], trace: Sequence[float], hertz: float, last: float) -> float:
    """How far the mean will still move. Each period covers the same share of what is left, so three of them tell the end."""
    two, three = (wave(*last_periods(time, trace, hertz, n)).mean for n in (2, 3))
    middle = 2 * two - last
    first = 3 * three - 2 * two
    step, before = last - middle, middle - first
    share = step / before if before else 0.0
    return abs(step) * max(1.0, share / (1 - share) if 0 < share < 1 else 1.0)


def _large_signal(
    name: str, found: dict[str, Any], path: SignalPath, moving: Result, hertz: Sequence[float]
) -> list[str]:
    """Compare the real waveform with the small-signal gain. Adds to `found`."""
    if len(hertz) > 1:
        return []
    into, out = (wave(*last_periods(moving.points, moving[f"V({net})"], hertz[0])) for net in (path.start, path.end))
    if not into.peak_to_peak:
        return []
    found["waveform_v_per_v"] = out.peak_to_peak / into.peak_to_peak
    try:
        found["thd_percent"] = distortion(moving.points, moving[f"V({path.end})"], hertz[0]).thd
    except ValueError:
        found["thd_percent"] = None
    small = found["v_per_v"]
    if small and abs(found["waveform_v_per_v"] / small - 1) > CLIPPED:
        return [f"{name}: the waveform gives {found['waveform_v_per_v']:.3g} V/V, but small signals get {small:.3g} V/V. "
                "At this input level the output is clipped, distorted or not settled."]
    return []


__all__ = ["SimulationError", "Study", "currents", "measure", "only_signal", "supply_power", "transistors"]
