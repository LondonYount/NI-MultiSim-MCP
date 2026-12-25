# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Filters without an amplifier, and rectifiers."""

from __future__ import annotations

import math

from ..draw.request import GROUND
from .draft import DesignError, Draft, NotPossible
from .sums import standard

ROOT = 1 / math.sqrt(2)


def rc_low_pass(d: Draft) -> None:
    _rc(d, low=True)


def rc_high_pass(d: Draft) -> None:
    _rc(d, low=False)


def _rc(d: Draft, low: bool) -> None:
    cutoff = d.target("cutoff", 1000, "Hz")
    if "R1" in d.fixed:
        ohms = d.pick("R1", "0")
        farads = d.pick("C1", "1/(2*pi*fc*R1)", "At the cutoff, R and the capacitor's reactance are equal.", fc=cutoff, R1=ohms)
    else:
        farads = d.pick("C1", "1/(2*pi*fc*R)", "Any pair with the right product works. Start from R near 10k.", "E6", fc=cutoff, R=1e4)
        ohms = d.pick("R1", "1/(2*pi*fc*C1)", "At the cutoff, R and the capacitor's reactance are equal.", fc=cutoff, C1=farads)
    d.calc("cutoff with these values", "1/(2*pi*R1*C1)", "Hz", R1=ohms, C1=farads)
    d.signal("Vin", "in", 1, cutoff)
    d.two("R1", *(("in", "out") if low else ("out", GROUND)), ohms)
    d.two("C1", *(("out", GROUND) if low else ("in", "out")), farads)
    d.check("high_3db_hz" if low else "low_3db_hz", cutoff, unit="Hz")
    d.knob(d.checks[-1].what, "R1")


def rc_low_pass_2(d: Draft) -> None:
    _rc_twice(d, low=True)


def rc_high_pass_2(d: Draft) -> None:
    _rc_twice(d, low=False)


def _rc_twice(d: Draft, low: bool) -> None:
    """Two sections in a row. The second is ten times lighter, so it hardly loads the first."""
    cutoff = d.target("cutoff", 1000, "Hz")
    each = d.calc("corner of each section", "fc/sqrt(sqrt(2) - 1)" if low else "fc*sqrt(sqrt(2) - 1)", "Hz",
                  "Together two equal sections are 3 dB down where each alone is only 1.5 dB down.", fc=cutoff)
    first = d.pick("C1", "1/(2*pi*f*R)", "First section. Start from R near 1k.", "E6", f=each, R=1e3)
    ohms = d.pick("R1", "1/(2*pi*f*C1)", f=each, C1=first)
    second = d.pick("C2", "C1/10", "Second section: ten times the resistance and a tenth of the capacitance.", "E6", C1=first)
    more = d.pick("R2", "1/(2*pi*f*C2)", f=each, C2=second)
    d.signal("Vin", "in", 1, cutoff)
    along, down = (("R", ohms, more), ("C", first, second)) if low else (("C", first, second), ("R", ohms, more))
    for number, start, end in ((1, "in", "mid"), (2, "mid", "out")):
        d.two(f"{along[0]}{number}", start, end, along[number])
        d.two(f"{down[0]}{number}", end, GROUND, down[number])
    d.check("high_3db_hz" if low else "low_3db_hz", cutoff, unit="Hz")
    d.knob(d.checks[-1].what, "R1")
    d.note("Resistors and capacitors alone give a soft corner: Q is always below 0.5. An RLC or active filter can be sharper.")


def rc_band_pass(d: Draft) -> None:
    low = d.target("low_cutoff", 100, "Hz")
    high = d.target("high_cutoff", 10_000, "Hz")
    if high < 10 * low:
        raise NotPossible(
            f"Two RC sections need corners at least a factor 10 apart; {low:g} Hz and {high:g} Hz are closer. "
            "Use an RLC band pass for a narrow band.")
    first = d.pick("C1", "1/(2*pi*fl*R)", "First section: high pass. Start from R near 1k.", "E6", fl=low, R=1e3)
    ohms = d.pick("R1", "1/(2*pi*fl*C1)", fl=low, C1=first)
    second = d.pick("C2", "1/(2*pi*fh*20*R1)", "Second section: low pass. It is 20 times lighter, so it hardly loads the first.",
                    "E6", fh=high, R1=ohms)
    more = d.pick("R2", "1/(2*pi*fh*C2)", fh=high, C2=second)
    middle = d.calc("middle of the band", "sqrt(fl*fh)", "Hz", fl=low, fh=high)
    d.signal("Vin", "in", 1, float(f"{middle:.3g}"))
    d.two("C1", "in", "mid", first)
    d.two("R1", "mid", GROUND, ohms)
    d.two("R2", "mid", "out", more)
    d.two("C2", "out", GROUND, second)
    for what, hertz, part in (("low_3db_hz", low, "R1"), ("high_3db_hz", high, "R2")):
        d.check(what, hertz, unit="Hz")
        d.knob(what, part)


def rlc_low_pass(d: Draft) -> None:
    _rlc(d, "cutoff", ("L1", "R1", "C1"), ROOT)


def rlc_high_pass(d: Draft) -> None:
    _rlc(d, "cutoff", ("C1", "R1", "L1"), ROOT)


def rlc_band_pass(d: Draft) -> None:
    _rlc(d, "center", ("L1", "C1", "R1"), 5)


def _rlc(d: Draft, name: str, order: tuple[str, str, str], usual: float) -> None:
    """One coil, one capacitor and one resistor in series. The output is across the last one."""
    hertz = d.target(name, 10_000 if name == "center" else 1000, "Hz")
    quality = d.target("q", usual)
    if name == "center" and d.was_given("bandwidth"):
        if d.was_given("q"):
            raise DesignError("Give either q or bandwidth: each follows from the other.")
        d.assumed.pop("q", None)
    width = d.target("bandwidth", None, "Hz") if name == "center" else None
    if width:
        quality = d.calc("quality factor Q", "f0/B", f0=hertz, B=width)
    if "C1" in d.fixed and "L1" not in d.fixed:
        farads = d.pick("C1", "0")
        henry = d.pick("L1", "1/((2*pi*f0)**2*C1)", "Coil and capacitor resonate at f0.", f0=hertz, C1=farads)
    else:
        ohms = d.fixed.get("R1", 1000.0)
        if "L1" not in d.fixed and "C1" not in d.fixed:
            ohms = _start(quality, ohms, hertz)
        henry = d.pick("L1", "Q*R/(2*pi*f0)", f"Start from R near {ohms:.3g} ohm.", Q=quality, R=ohms, f0=hertz)
        farads = d.pick("C1", "1/((2*pi*f0)**2*L1)", "Coil and capacitor resonate at f0.", "E24", f0=hertz, L1=henry)
    size = d.pick("R1", "sqrt(L1/C1)/Q", "The resistor sets the damping. Q = 0.707 gives the flattest curve.", L1=henry, C1=farads, Q=quality)
    d.calc("resonance with these values", "1/(2*pi*sqrt(L1*C1))", "Hz", L1=henry, C1=farads)
    d.calc("Q with these values", "sqrt(L1/C1)/R1", L1=henry, C1=farads, R1=size)
    values = {"L1": henry, "C1": farads, "R1": size}
    nets = ("in", "mid", "out", GROUND)
    d.signal("Vin", "in", 1, hertz)
    for i, part in enumerate(order):
        d.two(part, nets[i], nets[i + 1], values[part])
    if name == "center":
        d.check("peak_at_hz", hertz, within=0.08, unit="Hz")
        d.check("bandwidth_hz", hertz / quality, within=0.08, unit="Hz")
        d.knob("bandwidth_hz", "R1")
    elif abs(quality / ROOT - 1) < 0.02:
        d.check("high_3db_hz" if order[2] == "C1" else "low_3db_hz", hertz, unit="Hz")
    else:
        d.note(f"With Q = {quality:g} the curve {'has a peak' if quality > ROOT else 'droops early'}, "
               f"so {name} means the resonance and not the -3 dB point.")
        d.check("gain", quality, unit="V/V")
        d.knob("gain", "R1")


def _start(quality: float, ohms: float, hertz: float) -> float:
    """Of a few coils near the start value, take the one whose capacitor comes closest to a standard value."""
    def miss(ohms_: float) -> float:
        henry = standard(quality * ohms_ / (2 * math.pi * hertz), "E12")
        farads = 1 / ((2 * math.pi * hertz) ** 2 * henry)
        size = math.sqrt(henry / farads) / quality
        return abs(math.log(standard(farads) / farads)) + abs(math.log(standard(size) / size))

    return min((ohms * step for step in (1, 1.2, 0.8, 1.5, 0.67, 1.8, 0.55)), key=miss)


# Rectifiers

DROP = 0.8  # A silicon diode at its peak current.


def half_wave(d: Draft) -> None:
    _rectifier(d, "half")


def center_tap(d: Draft) -> None:
    _rectifier(d, "center tap")


def bridge(d: Draft) -> None:
    _rectifier(d, "bridge")


def center_tap_transformer(d: Draft) -> None:
    _rectifier(d, "center tap", transformer=True)


def bridge_transformer(d: Draft) -> None:
    _rectifier(d, "bridge", transformer=True)


def _rectifier(d: Draft, kind: str, transformer: bool = False) -> None:
    volts = d.target("output_voltage", 12, "V")
    hertz = d.target("frequency", 60, "Hz")
    ripple = d.target("ripple_percent", 5, "%")
    load, amps = d.target("load", None, "ohm"), d.target("current", None, "A")
    if load and amps:
        raise DesignError("Give either load or current: each follows from the other.")
    number = d.word("diode", "1N4007")
    if ripple > 40:
        raise NotPossible("The ripple formula only holds for small ripple. Ask for 40% or less.")
    if load is None and "RL" not in d.fixed:
        amps = amps or 0.012
        if not d.was_given("current"):
            d.assumed["current"] = "12 mA"
        load = d.pick("RL", "Vout/I", "The load that draws the wanted current.", Vout=volts, I=amps)
    load = d.fixed.get("RL", load)
    swing = d.calc("ripple, peak to peak", "Vout*r/100", "V", Vout=volts, r=ripple)
    pulses = 1 if kind == "half" else 2
    farads = d.pick("C1", "Vout/(RL*n*f*Vr)", f"The capacitor feeds the load alone between two peaks; there are {pulses} peaks per period.",
                    "E12", True, Vout=volts, RL=load, n=pulses, f=hertz, Vr=swing)
    drops = 2 if kind == "bridge" else 1
    peak = d.calc("input amplitude", "Vout + Vr/2 + n*Vd", "V", f"The peak loses {drops} diode drop(s) on its way.",
                  Vout=volts, Vr=swing, n=drops, Vd=DROP)
    peak = float(f"{peak:.3g}")
    reverse = d.calc("reverse voltage at each diode", "Vp - Vd" if kind == "bridge" else "2*Vp - Vd", "V",
                     "The diode must stand this. Choose one with at least 50% to spare.", Vp=peak, Vd=DROP)
    if number.startswith("1N400") and number[5:].isdigit():
        limit = {"1": 50, "2": 100, "3": 200, "4": 400, "5": 600, "6": 800, "7": 1000}.get(number[5], 0)
        if reverse * 1.2 > limit:
            raise NotPossible(f"A {number} stands {limit} V, but this circuit puts {reverse:.0f} V on it.")
    sources = {"half": [("Vin", "in", GROUND)], "center tap": [("Vin1", "in1", GROUND), ("Vin2", GROUND, "in2")],
               "bridge": [("Vin", "ac1", "ac2")]}[kind]
    if transformer:
        line = d.target("line_voltage", 120, "V")
        across = d.calc("line amplitude", "sqrt(2)*Vline", "V", "The line voltage is given as an RMS value.", Vline=line)
        ratio = float(f"{d.calc('turns ratio', 'Vline/Vp', '', 'Primary turns for each turn of one winding.', Vline=across, Vp=peak):.4g}")
        d.add("Vin", "ac voltage", {"1": "line", "2": GROUND}, amplitude=float(f"{across:.4g}"), frequency=hertz)
        for i, (_, first, second) in enumerate(sources, 1):
            d.add(f"T{i}", "transformer", {"p1pos": "line", "p1neg": GROUND, "s1pos": first, "s1neg": second}, ratio=ratio)
        sources = []
    for name, first, second in sources:
        d.add(name, "ac voltage", {"1": first, "2": second}, amplitude=peak, frequency=hertz)
    diodes = {"half": [("in", "out")], "center tap": [("in1", "out"), ("in2", "out")],
              "bridge": [("ac1", "out"), ("ac2", "out"), (GROUND, "ac1"), (GROUND, "ac2")]}[kind]
    for i, (first, second) in enumerate(diodes, 1):
        d.add(f"D{i}", "diode", {"A": first, "K": second}, number)
    d.two("C1", "out", GROUND, farads)
    d.two("RL", "out", GROUND, load)
    if transformer:
        if kind == "center tap":
            d.note("T1 and T2 are the two halves of one center-tapped winding; their primaries are in parallel. The middle is ground.")
    elif kind == "center tap":
        d.note("The two halves of the transformer winding are drawn as two sources in series, with ground at the middle.")
    elif kind == "bridge":
        d.note("The source stands for the transformer winding. Neither of its ends is ground; that is what makes a bridge work.")
    d.kind = "rectifier"
    d.check("output_mean_v", volts, unit="V")
    d.check("ripple_percent", ripple, "at most", unit="%")
