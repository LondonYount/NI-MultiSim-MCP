# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Circuits that make their own signal, and the switch with two thresholds behind one of them."""

from __future__ import annotations

import math

from ..draw.request import GROUND
from .draft import Draft, NotPossible
from .opamps import RAIL, SHORT, START, op_amp
from .sums import SERIES

NUDGE = 0.1  # Volt. Real circuits start from noise, which a simulator does not have.
STARTS = ("A simulator has no noise, so it can stay at 0 V for ever. This tool nudges it by 0.1 V. "
          "In Multisim itself, set the initial conditions of the simulation to user-defined and give a capacitor a small voltage if it does not start.")
SPARE = 1.5  # More starts faster, less distorts less.
KNEE = 0.6  # Volt. Effective voltage of the limiting diodes over a sine, fitted to simulations.
LEAST_SWING = 3.5  # Volt. Below this the bend of the diodes distorts the wave by more than 5%.


def wien_bridge(d: Draft) -> None:
    hertz = d.target("frequency", 1000, "Hz")
    swing = d.target("amplitude", 5, "V")
    supply = d.target("supply", RAIL, "V")
    load = d.target("load", None, "ohm")
    if swing > supply - 1.5 or swing < LEAST_SWING:
        raise NotPossible(f"The amplitude must lie between {LEAST_SWING:g} V, where the diodes start to distort the wave too much, and {supply - 1.5:g} V, 1.5 V below the supply.")
    farads = d.pick("C1", "1/(2*pi*f*R)", "Start from R near 10k. Both capacitors are equal.", "E6", f=hertz, R=START)
    ohms = d.pick("R1", "1/(2*pi*f*C1)", "At this frequency the RC network passes exactly 1/3 without a phase shift.", f=hertz, C1=farads)
    d.calc("frequency with these values", "1/(2*pi*R1*C1)", "Hz", R1=ohms, C1=farads)
    d.calc("gain needed", "3", "V/V", "It makes up for the 1/3 of the network. More: the wave grows. Less: it dies.")
    ratio = d.calc("RF1/RG", "2 - 3*Vd/Vp", "", "The rest of the gain comes from RF2. Its diodes conduct more as the wave grows, which holds the size steady.",
                   Vd=KNEE, Vp=swing)
    down, fixed_part = _two_for(ratio, d)
    extra = d.pick("RF2", "SPARE*(2*RG - RF1)", "More than balance needs, so the wave surely starts.", SPARE=SPARE, RG=down, RF1=fixed_part)
    d.two("R1", "out", "x", ohms)
    d.two("C1", "x", "plus", farads)
    d.two("R2", "plus", GROUND, d.fixed.get("R2", ohms))
    d.two("C2", "plus", GROUND, d.fixed.get("C2", farads))
    d.two("RG", "minus", GROUND, down)
    d.two("RF1", "minus", "y", fixed_part)
    d.two("RF2", "y", "out", extra)
    d.add("D1", "diode", {"A": "y", "K": "out"}, "1N4148")
    d.add("D2", "diode", {"A": "out", "K": "y"}, "1N4148")
    op_amp(d, "U1", "plus", "minus", "out")
    if load:
        d.two("RL", "out", GROUND, load)
    _runs(d, hertz, "plus", settle=30)
    d.check("frequency_hz", hertz, unit="Hz")
    d.check("amplitude_v", swing, within=0.15, unit="V")
    d.check("thd_percent", 5, "at most", unit="%")
    d.knob("frequency_hz", "R1+R2")


def _two_for(ratio: float, d: Draft) -> tuple[float, float]:
    """RG and RF1 with the best standard ratio: the size of the wave depends strongly on it."""
    lows = [d.fixed["RG"]] if "RG" in d.fixed else [size * 1e4 for size in SERIES["E24"] if size < 3]
    highs = [d.fixed["RF1"]] if "RF1" in d.fixed else [size * scale for scale in (1e4, 1e5) for size in SERIES["E24"]]
    down, up = min(((low, high) for low in lows for high in highs), key=lambda pair: abs(math.log(pair[1] / pair[0] / ratio)))
    d.pick("RG", "R", "The standard pair closest to the wanted ratio.", R=down)
    return down, d.pick("RF1", "r*RG", r=up / down, RG=down)


def relaxation(d: Draft) -> None:
    hertz = d.target("frequency", 1000, "Hz")
    supply = d.target("supply", RAIL, "V")
    if hertz > 2000:
        raise NotPossible("The output of an ordinary op-amp needs some microseconds to switch, so this works up to 2 kHz. Use a 555 oscillator above that.")
    first = d.pick("R1", "R", "R1 and R2 feed part of the output back: the level where it switches.", R=START)
    second = d.pick("R2", "R", R=START)
    part = d.calc("beta", "R1/(R1 + R2)", "", "The switching level as a part of the output.", R1=first, R2=second)
    farads = d.pick("C1", "1/(2*f*R*ln((1 + b)/(1 - b)))", "Start from R near 20k.", "E6", f=hertz, R=2 * START, b=part)
    ohms = d.pick("R3", "1/(2*f*C1*ln((1 + b)/(1 - b)))", "C1 charges through R3 from one switching level to the other, twice per period.", f=hertz, C1=farads, b=part)
    d.two("R1", "plus", GROUND, first)
    d.two("R2", "out", "plus", second)
    d.two("R3", "out", "minus", ohms)
    d.two("C1", "minus", GROUND, farads)
    op_amp(d, "U1", "plus", "minus", "out", switches=True)
    _runs(d, hertz, "minus", settle=5)
    d.check("frequency_hz", hertz, unit="Hz")
    d.check("duty_percent", 50, unit="%")
    d.check("amplitude_v", supply - SHORT, within=0.1, unit="V")
    d.knob("frequency_hz", "R3")


def timer_555(d: Draft) -> None:
    hertz = d.target("frequency", 1000, "Hz")
    duty = d.target("duty_percent", 60, "%")
    supply = d.target("supply", 5, "V")
    if not 4.5 <= supply <= 16:
        raise NotPossible("A 555 needs a supply from 4.5 V to 16 V.")
    if not 52 <= duty <= 95:
        raise NotPossible("This circuit gives a duty cycle from 52% to 95%, because C1 charges through both resistors but discharges through RB only.")
    if hertz > 100_000:
        raise NotPossible("A 555 works up to about 100 kHz.")
    farads = d.pick("C1", "1.443/(f*R)", "Start from RA + 2*RB near 20k.", "E6", f=hertz, R=2 * START)
    total = d.calc("RA + 2*RB", "1.443/(f*C1)", "ohm", "C1 moves between 1/3 and 2/3 of the supply. Each half takes ln(2)*R*C.", f=hertz, C1=farads)
    lower = d.pick("RB", "(1 - D/100)*S", "C1 discharges through RB only: the time the output is low.", D=duty, S=total)
    upper = d.pick("RA", "S - 2*RB", S=total, RB=lower)
    if upper < 1000:
        d.note("RA is below 1k, so the discharge pin carries much current. A smaller C1 allows larger resistors.")
    d.supply("V1", "VCC", supply)
    d.two("RA", "VCC", "dis", upper)
    d.two("RB", "dis", "cap", lower)
    d.two("C1", "cap", GROUND, farads)
    d.two("C2", "ctrl", GROUND, d.fixed.get("C2", 1e-8))
    d.two("RL", "out", GROUND, d.fixed.get("RL", START))
    d.add("U1", "555 timer", {"GND": GROUND, "TRI": "cap", "THR": "cap", "OUT": "out", "RST": "VCC", "VCC": "VCC", "CON": "ctrl", "DIS": "dis"})
    d.note("C2 only keeps noise off the control pin. RL marks the output.")
    _runs(d, hertz, "", settle=5)
    d.check("frequency_hz", hertz, unit="Hz")
    d.check("duty_percent", duty, unit="%")
    d.knob("frequency_hz", "RB")


def _runs(d: Draft, hertz: float, nudged: str, settle: int) -> None:
    d.kind, d.hertz, d.settle = "wave", hertz, settle
    if nudged:
        d.nudge = {nudged: NUDGE}
        d.note(STARTS)


def schmitt_trigger(d: Draft) -> None:
    high = d.target("high_threshold", 2, "V", -math.inf)
    low = d.target("low_threshold", -2, "V", -math.inf)
    supply = d.target("supply", RAIL, "V")
    if low >= high:
        raise NotPossible("The high threshold must be above the low one. The distance between them is what keeps noise out.")
    peak = d.calc("output limit", "Vs - Vd", "V", "A real op-amp stops about 1 V before its supply.", Vs=supply, Vd=SHORT)
    part = d.calc("beta", "(VH - VL)/(2*Vo)", "", "The output moves by 2*Vo, and beta of that reaches the plus input.", VH=high, VL=low, Vo=peak)
    if part >= 0.9 or max(abs(high), abs(low)) > supply - 2:
        raise NotPossible(f"Thresholds of {high:g} V and {low:g} V do not fit between supplies of +/-{supply:g} V. Stay 2 V away from them.")
    middle = d.calc("reference", "(VH + VL)/2/(1 - b)", "V", "Moves both thresholds together.", VH=high, VL=low, b=part)
    middle = 0.0 if abs(middle) < 0.01 else float(f"{middle:.3g}")
    back = d.pick("R2", "R", "Any value from 10k to 1M works.", R=10 * START)
    down = d.pick("R1", "b/(1 - b)*R2", b=part, R2=back)
    for name, sign in (("upper threshold with these values", "+"), ("lower threshold with these values", "-")):
        d.calc(name, f"(Vref*R2 {sign} Vo*R1)/(R1 + R2)", "V", Vref=middle, R1=down, R2=back, Vo=peak)
    d.two("R1", "plus", "ref" if middle else GROUND, down)
    d.two("R2", "out", "plus", back)
    if middle:
        d.supply("Vref", "ref", middle)
    op_amp(d, "U1", "plus", "in", "out", switches=True)
    d.signal("Vin", "in", min(1.5 * max(abs(high), abs(low)), supply), d.target("frequency", 10, "Hz"))
    d.kind, d.hertz, d.settle = "wave", quantity_of(d), 2
    d.note("It inverts: the output goes low when the input rises past the high threshold.")
    near = 0.05 * (high - low)
    d.check("high_threshold_v", high, "near", near, "V")
    d.check("low_threshold_v", low, "near", near, "V")


def quantity_of(d: Draft) -> float:
    return float(d.parts["Vin"].values["frequency"])
