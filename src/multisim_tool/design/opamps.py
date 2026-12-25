# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Op-amp circuits with feedback."""

from __future__ import annotations

import math

from ..draw.request import GROUND
from .draft import DesignError, Draft, NotPossible, gain_value
from .sums import next_to, standard

START = 10_000.0  # Ohm. Light enough for any op-amp, heavy enough to ignore its input current.
MARGIN = 1.5  # Volt between the largest output and the supply.
RAIL = 12.0
SHORT = 1.0  # Volt. How far the output of an ordinary op-amp stays away from its supply.
# An ideal op-amp that switches between its limits is too abrupt for the simulator: it switches by itself, or no DC solution is found.
SWITCHING_PART = "LM741CN"
INVERTS = "This circuit inverts: the output is upside down compared with the input."


def common(d: Draft, gain: float, inputs: tuple[str, ...] = ("Vin",), usual_hertz: float = 1000) -> tuple[float, float]:
    """Supplies, signal size and load. Returns the input amplitude and the frequency."""
    supply = d.target("supply", RAIL, "V")
    swing = d.target("swing", 1, "V")
    hertz = d.target("frequency", usual_hertz, "Hz")
    load = d.target("load", None, "ohm")
    if swing > supply - MARGIN:
        raise NotPossible(f"An output of {swing:g} V does not fit between supplies of +/-{supply:g} V. Leave {MARGIN:g} V.")
    if load:
        d.two("RL", "out", GROUND, load)
    amplitude = float(f"{swing / max(gain, 1e-9):.2g}")
    for name in inputs:
        d.signal(name, "in" if len(inputs) == 1 else f"in{name[-1]}", amplitude, hertz)
    d.check("not_clipped", 1, "at least")
    return amplitude, hertz


def op_amp(d: Draft, name: str, plus: str, minus: str, out: str, switches: bool = False) -> None:
    supply = d.target("supply", RAIL, "V")
    number = d.word("part", SWITCHING_PART if switches else "")
    nets = {"IN+": plus, "IN-": minus, "OUT": out}
    if not number:
        d.note("The op-amp is ideal apart from its supply limits. Give `part`, such as LM741CN, for a real one.")
        d.add(name, "op-amp", nets, highest=supply, lowest=-supply)
        return
    d.add(name, "op-amp", {**nets, "VS+": "VCC", "VS-": "VEE"}, number)
    d.supply("V1", "VCC", supply)
    d.supply("V2", "VEE", -supply)


def inverting(d: Draft) -> None:
    gain = d.gain(10, -1)
    d.note(INVERTS)
    ri = d.target("input_resistance", None, "ohm")
    if "R2" in d.fixed and "R1" not in d.fixed:
        back = d.pick("R2", "0")
        into = d.pick("R1", "R2/A", "Both resistors carry the same current, because the op-amp takes none.", R2=back, A=gain)
    else:
        into = d.pick("R1", "Ri", "The minus input sits at 0 V, so R1 is the input resistance.", Ri=ri or START)
        back = d.pick("R2", "A*R1", "Both resistors carry the same current, because the op-amp takes none.", A=gain, R1=into)
    d.calc("gain with these values", "-R2/R1", "V/V", R1=into, R2=back)
    common(d, gain)
    d.two("R1", "in", "minus", into)
    d.two("R2", "minus", "out", back)
    op_amp(d, "U1", GROUND, "minus", "out")
    d.check("gain", gain, unit="V/V")
    d.knob("gain", "R2")
    if ri:
        d.check("input_ohm", ri, "at least", unit="ohm")


def non_inverting(d: Draft) -> None:
    gain = d.gain(10, 1)
    if gain <= 1:
        raise NotPossible("A non-inverting amplifier has a gain above 1. For exactly 1 use a buffer, for less a divider and a buffer.")
    if "R2" in d.fixed and "R1" not in d.fixed:
        back = d.pick("R2", "0")
        down = d.pick("R1", "R2/(A - 1)", "R1 and R2 divide the output down to the input voltage.", R2=back, A=gain)
    else:
        down = d.pick("R1", "R", "Any value from 1k to 100k works.", R=START if gain < 50 else 1000.0)
        back = d.pick("R2", "(A - 1)*R1", "R1 and R2 divide the output down to the input voltage.", A=gain, R1=down)
    d.calc("gain with these values", "1 + R2/R1", "V/V", R1=down, R2=back)
    common(d, gain)
    d.two("R1", "minus", GROUND, down)
    d.two("R2", "minus", "out", back)
    op_amp(d, "U1", "in", "minus", "out")
    d.check("gain", gain, unit="V/V")
    d.knob("gain", "R2")


def buffer(d: Draft) -> None:
    common(d, 1)
    d.calc("gain", "1", "V/V", "The output is tied to the minus input, so it follows the plus input.")
    op_amp(d, "U1", "in", "out", "out")
    d.check("gain", 1, unit="V/V")


def summing(d: Draft) -> None:
    given = d.given.get("gains") or [1, 2]
    d.asked["gains"] = "a list such as [1, 2]"
    if not d.was_given("gains"):
        d.assumed["gains"] = "1 and 2 V/V"
    if not isinstance(given, (list, tuple)) or not 2 <= len(given) <= 4:
        raise DesignError("gains must be a list of two to four numbers, one for each input.")
    gains = [abs(gain_value(value, "gains")) for value in given]
    back = d.pick("RF", "R", "A value for which every input resistor is close to a standard one, and at least 10k.",
                  R=_shared(max(gains) * START, gains))
    names = tuple(f"Vin{i}" for i in range(1, len(gains) + 1))
    common(d, sum(gains), names)
    for i, gain in enumerate(gains, 1):
        ohms = d.pick(f"R{i}", f"RF/A{i}", "Each input sends its own current into the same point.", RF=back, **{f"A{i}": gain})
        d.two(f"R{i}", f"in{i}", "minus", ohms)
        d.check(f"gain:Vin{i}", gain, unit="V/V")
        d.knob(f"gain:Vin{i}", f"R{i}")
    d.two("RF", "minus", "out", back)
    op_amp(d, "U1", GROUND, "minus", "out")
    d.note("Vout = -(" + " + ".join(f"{gain:g} in{i}" for i, gain in enumerate(gains, 1)) + ")")


def _shared(least: float, gains: list[float]) -> float:
    """The feedback resistor that leaves the smallest rounding error at the inputs."""
    options, size = [], standard(least, up=True)
    for _ in range(24):
        options.append(size)
        size = next_to(size)[1]
    return min(options, key=lambda ohms: max(abs(math.log(standard(ohms / gain) * gain / ohms)) for gain in gains))


def difference(d: Draft) -> None:
    gain = d.gain(1)
    into = d.pick("R1", "R", "Start value.", R=START)
    back = d.pick("R2", "A*R1", "Inverting side: gain -R2/R1.", A=gain, R1=into)
    _difference(d, "in1", "in2", into, back, ("R1", "R2", "R3", "R4"))
    op_amp(d, "U1", "plus", "minus", "out")
    common(d, gain, ("Vin1", "Vin2"))
    d.note("Vout = gain * (in2 - in1). Both sides must use the same pair of values, or signals common to both inputs leak through.")
    if "R3" in d.fixed or "R4" in d.fixed:
        d.note("With your own R3 or R4 the two sides may no longer match.")
    for name in ("Vin1", "Vin2"):
        d.check(f"gain:{name}", gain, unit="V/V")
    # Both inputs carry the same wave, so the output waveform is nearly zero.
    d.checks = [check for check in d.checks if check.what != "not_clipped"]


def _difference(d: Draft, low: str, high: str, into: float, back: float, names: tuple[str, str, str, str]) -> None:
    r1, r2, r3, r4 = names
    d.two(r1, low, "minus", into)
    d.two(r2, "minus", "out", back)
    d.two(r3, high, "plus", d.fixed.get(r3, into))
    d.two(r4, "plus", GROUND, d.fixed.get(r4, back))


def instrumentation(d: Draft) -> None:
    gain = d.gain(10)
    if gain <= 1:
        raise NotPossible("This circuit has a gain above 1. For 1 or less use a difference amplifier.")
    ohms = d.pick("R1", "R", "Start value for both feedback resistors of the first stage.", R=START)
    twin = d.fixed.get("R2", ohms)
    middle = d.pick("RG", "(R1 + R2)/(A - 1)", "Only RG sees the difference of the inputs, so it alone sets the gain.", R1=ohms, R2=twin, A=gain)
    d.calc("gain with these values", "1 + (R1 + R2)/RG", "V/V", R1=ohms, R2=twin, RG=middle)
    d.two("R1", "x1", "a1", ohms)
    d.two("RG", "a1", "a2", middle)
    d.two("R2", "a2", "x2", twin)
    _difference(d, "x1", "x2", START, START, ("R3", "R4", "R5", "R6"))
    op_amp(d, "U1", "in1", "a1", "x1")
    op_amp(d, "U2", "in2", "a2", "x2")
    op_amp(d, "U3", "plus", "minus", "out")
    common(d, gain, ("Vin1", "Vin2"))
    d.checks = [check for check in d.checks if check.what != "not_clipped"]
    d.note("Vout = gain * (in2 - in1).")
    for name in ("Vin1", "Vin2"):
        d.check(f"gain:{name}", gain, unit="V/V")
    d.knob("gain:Vin1", "RG")


def ideal_integrator(d: Draft) -> None:
    gain = d.gain(1, -1)
    d.note(INVERTS)
    _, hertz = common(d, gain)
    farads = d.pick("C1", "1/(2*pi*f*A*R)", "Start from R near 10k.", "E6", f=hertz, A=gain, R=START)
    into = d.pick("R1", "1/(2*pi*f*A*C1)", "The gain is the capacitor's reactance divided by R1.", f=hertz, A=gain, C1=farads)
    d.two("R1", "in", "minus", into)
    d.two("C1", "minus", "out", farads)
    op_amp(d, "U1", GROUND, "minus", "out")
    d.check("gain", gain, unit="V/V")
    d.knob("gain", "R1")
    d.note("Nothing limits the gain at DC. A real op-amp drifts to one of its supplies here; 'integrator' and 'lossy integrator' add a resistor against that.")


def lossy_integrator(d: Draft) -> None:
    gain = d.gain(10, -1)
    cutoff = d.target("cutoff", 1000, "Hz")
    d.note(INVERTS)
    common(d, gain, usual_hertz=cutoff / 20)
    into = d.pick("R1", "Ri", "The input resistance.", Ri=START)
    back = d.pick("R2", "A*R1", "Sets the gain at low frequencies.", A=gain, R1=into)
    farads = d.pick("C1", "1/(2*pi*fc*R2)", "Above fc the capacitor takes over and the circuit integrates.", fc=cutoff, R2=back)
    d.two("R1", "in", "minus", into)
    d.two("R2", "minus", "out", back)
    d.two("C1", "minus", "out", farads)
    op_amp(d, "U1", GROUND, "minus", "out")
    d.check("gain", gain, unit="V/V")
    d.knob("gain", "R1")
    d.check("high_3db_hz", cutoff, within=0.1, unit="Hz")
    d.note("It is a low pass with gain: flat below the cutoff, an integrator above it.")


def pseudo_differentiator(d: Draft) -> None:
    gain = d.gain(10, -1)
    cutoff = d.target("cutoff", 1000, "Hz")
    d.note(INVERTS)
    common(d, gain, usual_hertz=cutoff * 20)
    into = d.pick("R1", "R", "Limits the gain at high frequencies.", R=START / 10)
    back = d.pick("R2", "A*R1", "Sets the gain at high frequencies.", A=gain, R1=into)
    farads = d.pick("C1", "1/(2*pi*fc*R1)", "Below fc the capacitor takes over and the circuit differentiates.", fc=cutoff, R1=into)
    d.two("C1", "in", "mid", farads)
    d.two("R1", "mid", "minus", into)
    d.two("R2", "minus", "out", back)
    op_amp(d, "U1", GROUND, "minus", "out")
    d.check("gain", gain, unit="V/V")
    d.knob("gain", "R2")
    d.check("low_3db_hz", cutoff, within=0.1, unit="Hz")
    d.note("It is a high pass with gain: a differentiator below the cutoff, flat above it.")


def ideal_differentiator(d: Draft) -> None:
    gain = d.gain(1, -1)
    d.note(INVERTS)
    _, hertz = common(d, gain)
    farads = d.pick("C1", "A/(2*pi*f*R)", "Start from R near 10k.", "E6", f=hertz, A=gain, R=START)
    back = d.pick("R1", "A/(2*pi*f*C1)", "The gain is R1 divided by the capacitor's reactance.", f=hertz, A=gain, C1=farads)
    d.two("C1", "in", "minus", farads)
    d.two("R1", "minus", "out", back)
    op_amp(d, "U1", GROUND, "minus", "out")
    d.check("gain", gain, unit="V/V")
    d.knob("gain", "R1")
    d.note("Nothing limits the gain at high frequencies, so a real one is noisy and may oscillate. 'differentiator' and 'pseudo differentiator' add a resistor against that.")


def integrator(d: Draft) -> None:
    gain = d.gain(1, -1)
    d.note(INVERTS)
    _, hertz = common(d, gain)
    farads = d.pick("C1", "1/(2*pi*f*A*R)", "Start from R near 10k.", "E6", f=hertz, A=gain, R=START)
    into = d.pick("R1", "1/(2*pi*f*A*C1)", "The gain is the capacitor's reactance divided by R1.", f=hertz, A=gain, C1=farads)
    back = d.pick("R2", "20/(2*pi*f*C1)", "Stops the output from drifting away at DC. It only acts far below f.", f=hertz, C1=farads)
    d.calc("integrates above", "1/(2*pi*R2*C1)", "Hz", R2=back, C1=farads)
    d.two("R1", "in", "minus", into)
    d.two("C1", "minus", "out", farads)
    d.two("R2", "minus", "out", back)
    op_amp(d, "U1", GROUND, "minus", "out")
    d.check("gain", gain, unit="V/V")
    d.knob("gain", "R1")
    d.note("The gain falls by 20 dB for every ten times the frequency. The target holds at `frequency`.")


def differentiator(d: Draft) -> None:
    gain = d.gain(1, -1)
    d.note(INVERTS)
    _, hertz = common(d, gain)
    farads = d.pick("C1", "A/(2*pi*f*R)", "Start from R near 10k.", "E6", f=hertz, A=gain, R=START)
    back = d.pick("R2", "A/(2*pi*f*C1)", "The gain is R2 divided by the capacitor's reactance.", f=hertz, A=gain, C1=farads)
    into = d.pick("R1", "1/(2*pi*20*f*C1)", "Limits the gain for noise far above f.", f=hertz, C1=farads)
    d.calc("differentiates below", "1/(2*pi*R1*C1)", "Hz", R1=into, C1=farads)
    d.two("C1", "in", "mid", farads)
    d.two("R1", "mid", "minus", into)
    d.two("R2", "minus", "out", back)
    op_amp(d, "U1", GROUND, "minus", "out")
    d.check("gain", gain, unit="V/V")
    d.knob("gain", "R2")
    d.note("The gain rises by 20 dB for every ten times the frequency. The target holds at `frequency`.")
