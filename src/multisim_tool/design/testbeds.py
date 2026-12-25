# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Small circuits for measuring one part: curves of diodes and transistors, and the errors of an op-amp."""

from __future__ import annotations

from ..draw.request import GROUND
from .bjt import VBE
from .draft import Draft, NotPossible
from .mos import _start

DIODE_DROP = 0.62  # At about a milliampere.
MOST_OFFSET = 6e-3  # Volt, the limit in the data sheet of a 741.
MOST_BIAS = 500e-9  # Ampere, likewise.


def diode_curve(d: Draft) -> None:
    volts = d.target("supply", 5, "V")
    amps = d.target("current", 1e-3, "A")
    number = d.word("diode", "1N4148")
    if volts < 1:
        raise NotPossible("Below 1 V hardly any current flows. Start at 1 V or more; a sweep can still begin lower.")
    ohms = d.pick("R1", "(V1 - Vd)/I", "R1 limits the current, and its voltage shows it: I = V/R1.", V1=volts, Vd=DIODE_DROP, I=amps)
    d.supply("V1", "in", volts)
    d.add("D1", "diode", {"A": "in", "K": "out"}, number)
    d.two("R1", "out", GROUND, ohms)
    d.kind = "dc"
    d.check("current:R1", amps, within=0.1, unit="A")
    d.note("For the whole curve, run a DC sweep of V1 and plot the current against v(in) - v(out).")


def bjt_curves(d: Draft) -> None:
    kind = d.word("type", "npn", ("npn", "pnp"))
    number = d.word("part", "2N3904" if kind == "npn" else "2N3906")
    base, volts = d.target("base_supply", 2, "V"), d.target("supply", 5, "V")
    amps, beta = d.target("current", 1e-3, "A"), d.target("beta", 120)
    if base < 1:
        raise NotPossible("The base supply must be at least 1 V.")
    sign = 1 if kind == "npn" else -1
    into = d.pick("RB", "(V1 - VBE)*beta/IC", "Sets the base current.", V1=base, VBE=VBE, beta=beta, IC=amps)
    load = d.pick("RC", "V2/(5*IC)", "Small, so the transistor keeps most of the voltage. Its voltage shows the collector current.", V2=volts, IC=amps)
    d.supply("V1", "in", sign * base)
    d.supply("V2", "VCC" if kind == "npn" else "VEE", sign * volts)
    d.two("RB", "in", "base", into)
    d.two("RC", "VCC" if kind == "npn" else "VEE", "collector", load)
    d.add("Q1", kind, {"C": "collector", "B": "base", "E": GROUND}, number)
    d.kind = "dc"
    d.check("current:RC", amps, unit="A")
    d.knob("current:RC", "RB")
    d.check("all_active", 1, "at least")
    d.note("Sweep V1 for the current against the base voltage. Sweep V2 for the current against the collector voltage.")


def mosfet_curves(d: Draft) -> None:
    amps = d.target("current", 1e-3, "A")
    w = _start(d, 1, None, signal=False, supply=5)
    kind, volts = w["kind"], w["supply"]
    sign = 1 if kind == "nmos" else -1
    over = d.calc("Vov", "sqrt(2*ID/k)", "V", "Gate voltage above the threshold.", ID=amps, k=w["k"])
    gate = d.calc("V1", "Vt + Vov", "V", "The gate takes no current, so it needs no resistor.", Vt=w["vt"], Vov=over)
    load = d.pick("RD", "V2/(5*ID)", "Small, so the transistor keeps most of the voltage. Its voltage shows the drain current.", V2=volts, ID=amps)
    if over > 0.7 * volts:
        raise NotPossible(f"A supply of {volts:g} V is too low for this current.")
    rail = "VDD" if kind == "nmos" else "VSS"
    d.supply("V1", "gate", sign * float(f"{gate:.4g}"))
    d.supply("V2", rail, sign * volts)
    d.two("RD", rail, "drain", load)
    d.add("M1", kind, {"D": "drain", "G": "gate", "S": GROUND}, w["number"], w["model"])
    d.kind = "dc"
    d.check("current:RD", amps, within=0.3 if w["number"] else 0.05, unit="A")
    d.check("all_active", 1, "at least")
    d.note("Sweep V1 for the current against the gate voltage; the steepness and the threshold follow from that curve. "
           "Sweep V2 for the current against the drain voltage.")


def _real_op_amp(d: Draft, plus: str = GROUND, **more: str) -> None:
    supply = d.target("supply", 12, "V")
    number = d.word("part", "LM741CN")
    d.add("U1", "op-amp", {"IN+": plus, "IN-": "minus", "OUT": "out", "VS+": "VCC", "VS-": "VEE", **more}, number)
    d.supply("V1", "VCC", supply)
    d.supply("V2", "VEE", -supply)
    d.kind = "dc"


def offset_current(d: Draft) -> None:
    ohms = d.pick("R1", "100e3", "Large, so that the tiny input currents give a voltage that can be measured.")
    d.two("R1", "minus", GROUND, ohms)
    d.two("R2", "plus", GROUND, d.fixed.get("R2", ohms))
    d.two("RL", "out", GROUND, 10_000)
    _real_op_amp(d, "plus")
    for name in ("R1", "R2"):
        d.check(f"current:{name}", MOST_BIAS, "at most", unit="A")
    d.note("Input current = voltage across the resistor / its resistance. The offset current is the difference between the two. "
           "The output has no feedback, so it sits near one of the supplies; that is normal here.")


def _offset_gain(d: Draft) -> float:
    gain = d.gain(100, 1)
    if not 10 <= gain <= 1000:
        raise NotPossible("Use a gain between 10 and 1000: enough to see the offset, without reaching the supplies.")
    into = d.pick("R1", "100", "Small, so that the input current adds almost nothing.")
    back = d.pick("R2", "(A - 1)*R1", "The offset appears at the output, A times larger.", A=gain, R1=into)
    d.two("R1", "minus", GROUND, into)
    d.two("R2", "minus", "out", back)
    return d.calc("gain with these values", "1 + R2/R1", "V/V", R1=into, R2=back)


def offset_voltage(d: Draft) -> None:
    gain = _offset_gain(d)
    _real_op_amp(d)
    d.check("volts:out", 0, "near", gain * MOST_OFFSET, "V")
    d.note(f"Offset voltage = output voltage / {gain:.4g}.")


def offset_compensation(d: Draft) -> None:
    gain = _offset_gain(d)
    _real_op_amp(d, OFFSET1="null1", OFFSET2="null2")
    d.add("RP", "potentiometer", {"1": "null1", "2": "VEE", "3": "null2"}, resistance=10_000, position=50)
    d.check("volts:out", 0, "near", gain * MOST_OFFSET, "V")
    d.note("On the bench, turn RP until the output is 0 V. In Multisim RP changes nothing: its model of the 741 leaves the two offset pins out. The data sheet of the 741 asks for 10k between the two offset pins, with the slider at the negative supply.")
