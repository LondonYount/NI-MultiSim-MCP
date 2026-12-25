# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Second-order filters with an op-amp, flat in the pass band."""

from __future__ import annotations

import math

from ..draw.request import GROUND
from .draft import Draft, NotPossible
from .opamps import INVERTS, START, common, op_amp
from .sums import standard

FLAT = 1 / math.sqrt(2)  # The Q without a hump. Then the corner is the -3 dB frequency.


def active_low_pass(d: Draft) -> None:
    cutoff = d.target("cutoff", 1000, "Hz")
    gain = _pass_gain(d)
    small = d.pick("C2", "1/(2*sqrt(2)*pi*fc*R)", "Start from R near 10k.", "E12", fc=cutoff, R=START)
    large = d.pick("C1", "4*Q**2*C2", "Below this, no pair of resistors gives the wanted Q.", "E12", True, Q=FLAT, C2=small)
    if large < 4 * FLAT**2 * small * (1 - 1e-9):
        raise NotPossible("C1 must be at least twice C2 for a flat response.")
    total = d.calc("R1 + R2", "1/(2*pi*fc*Q*C2)", "ohm", "This sum sets the Q.", fc=cutoff, Q=FLAT, C2=small)
    product = d.calc("R1 * R2", "1/((2*pi*fc)**2*C1*C2)", "ohm^2", "This product sets the corner.", fc=cutoff, C1=large, C2=small)
    first = d.pick("R1", "S/2 + sqrt(max(S**2/4 - P, 0))", "Two numbers with a known sum and product.", S=total, P=product)
    second = d.pick("R2", "P/R1", P=product, R1=first)
    d.calc("corner with these values", "1/(2*pi*sqrt(R1*R2*C1*C2))", "Hz", R1=first, R2=second, C1=large, C2=small)
    common(d, gain, usual_hertz=_inside(cutoff / 10))
    d.two("R1", "in", "x", first)
    d.two("R2", "x", "plus", second)
    d.two("C2", "plus", GROUND, small)
    end = _stages(d, gain)
    d.two("C1", "x", end, large)
    d.check("gain", gain, unit="V/V")
    d.check("high_3db_hz", cutoff, unit="Hz")
    d.knob("high_3db_hz", "R2")
    d.note("Above the cutoff the output falls by 40 dB for every ten times the frequency, twice as steep as one RC section.")


def active_high_pass(d: Draft) -> None:
    cutoff = d.target("cutoff", 1000, "Hz")
    gain = _pass_gain(d)
    farads = d.pick("C1", "1/(2*pi*fc*R)", "Start from R near 10k. Both capacitors are equal.", "E6", fc=cutoff, R=START)
    twin = d.fixed.get("C2", farads)
    first = d.pick("R1", "1/(2*pi*fc*Q*(C1 + C2))", "From the wanted Q.", fc=cutoff, Q=FLAT, C1=farads, C2=twin)
    second = d.pick("R2", "1/((2*pi*fc)**2*R1*C1*C2)", "From the wanted corner.", fc=cutoff, R1=first, C1=farads, C2=twin)
    d.calc("corner with these values", "1/(2*pi*sqrt(R1*R2*C1*C2))", "Hz", R1=first, R2=second, C1=farads, C2=twin)
    common(d, gain, usual_hertz=cutoff * 10)
    d.two("C1", "in", "x", farads)
    d.two("C2", "x", "plus", twin)
    d.two("R2", "plus", GROUND, second)
    end = _stages(d, gain)
    d.two("R1", "x", end, first)
    d.check("gain", gain, unit="V/V")
    d.check("low_3db_hz", cutoff, unit="Hz")
    d.knob("low_3db_hz", "R2")
    d.note("Below the cutoff the output falls by 40 dB for every ten times lower frequency, twice as steep as one RC section.")


def active_band_pass(d: Draft) -> None:
    center = d.target("center", 1000, "Hz")
    width = d.target("bandwidth", 200, "Hz")
    gain = d.gain(2, -1)
    d.note(INVERTS)
    quality = d.calc("Q", "f0/B", "", "How sharp the filter is.", f0=center, B=width)
    if not 0.7 <= quality <= 15:
        raise NotPossible(f"One op-amp can do a Q from 0.7 to 15, and this needs {quality:.3g}. "
                          + ("Use an RLC band pass for a sharper one." if quality > 15 else "Use a high pass followed by a low pass for a wide band."))
    if gain >= 2 * quality**2:
        raise NotPossible(f"The gain must stay below 2*Q^2 = {2 * quality**2:.3g} V/V for this bandwidth. Add an amplifier behind the filter.")
    farads = d.pick("C1", "1/(2*pi*f0*R)", "Start from R near 10k. Both capacitors are equal.", "E6", f0=center, R=START)
    twin = d.fixed.get("C2", farads)
    back = d.pick("R3", "2*Q/(2*pi*f0*C1)", "Sets the bandwidth.", Q=quality, f0=center, C1=farads)
    into = d.pick("R1", "R3/(2*A)", "Sets the gain in the middle.", R3=back, A=gain)
    down = d.pick("R2", "Q/(2*pi*f0*C1*(2*Q**2 - A))", "Sets the middle without touching the bandwidth.", Q=quality, f0=center, C1=farads, A=gain)
    common(d, gain, usual_hertz=center)
    d.two("R1", "in", "x", into)
    d.two("R2", "x", GROUND, down)
    d.two("C1", "x", "out", farads)
    d.two("C2", "x", "minus", twin)
    d.two("R3", "minus", "out", back)
    op_amp(d, "U1", GROUND, "minus", "out")
    d.check("peak_at_hz", center, unit="Hz")
    d.check("bandwidth_hz", width, within=0.1, unit="Hz")
    d.check("gain", gain, unit="V/V")
    d.knob("bandwidth_hz", "R3")
    d.knob("peak_at_hz", "R2")
    d.knob("gain", "R1")


def _pass_gain(d: Draft) -> float:
    gain = d.gain(1, 1)
    if gain < 1:
        raise NotPossible("This filter has a gain of 1 or more. For less, put a divider behind it.")
    return gain


def _inside(hertz: float) -> float:
    return float(f"{hertz:.3g}")


def _stages(d: Draft, gain: float) -> str:
    """The filter's follower and, for a gain above 1, an amplifier. Returns where the filter itself ends."""
    if gain == 1:
        op_amp(d, "U1", "plus", "out", "out")
        return "out"
    op_amp(d, "U1", "plus", "filtered", "filtered")
    down = d.pick("RG", "R", "Second op-amp: the gain. It is separate, so it does not change the filter.", R=standard(START))
    back = d.pick("RF", "(A - 1)*RG", A=gain, RG=down)
    d.two("RG", "minus2", GROUND, down)
    d.two("RF", "minus2", "out", back)
    op_amp(d, "U2", "filtered", "minus2", "out")
    return "filtered"
