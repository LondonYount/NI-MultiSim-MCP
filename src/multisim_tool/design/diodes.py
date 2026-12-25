# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Diodes that hold a voltage, cut a wave or move it."""

from __future__ import annotations

import math

from ..draw.request import GROUND
from .draft import DesignError, Draft, NotPossible

# Voltage and test current of the 1 W zeners that Multisim knows.
ZENERS = {"1N4728A": (3.3, 76e-3), "1N4729A": (3.6, 69e-3), "1N4730A": (3.9, 64e-3), "1N4731A": (4.3, 58e-3), "1N4732A": (4.7, 53e-3),
          "1N4733A": (5.1, 49e-3), "1N4734A": (5.6, 45e-3), "1N4735A": (6.2, 41e-3), "1N4736A": (6.8, 37e-3), "1N4737A": (7.5, 34e-3),
          "1N4738A": (8.2, 31e-3), "1N4739A": (9.1, 28e-3), "1N4740A": (10.0, 25e-3), "1N4741A": (11.0, 23e-3), "1N4742A": (12.0, 21e-3)}
ZENER_WATTS = 1.0
DROP = 0.65  # A small silicon diode at some mA.
VBE = 0.7
BETA = 100
TRANSISTOR_WATTS = 0.5  # 2N2222A in free air.
MOST_AMPS = 0.5


def _zener_for(d: Draft, volts: float) -> tuple[str, float, float]:
    number = d.word("zener", "")
    if number and number not in ZENERS:
        raise DesignError(f"Known zeners: {', '.join(ZENERS)}.")
    if not number:
        number = min(ZENERS, key=lambda name: abs(ZENERS[name][0] - volts))
        if abs(ZENERS[number][0] / volts - 1) > 0.06:
            raise NotPossible(f"There is no standard zener near {volts:.3g} V. They go from 3.3 V to 12 V.")
    return number, *ZENERS[number]


def _input(d: Draft, least: float, usual: float) -> tuple[float, float, float]:
    volts = d.target("input_voltage", usual, "V")
    change = d.target("input_change_percent", 10, "%")
    low = d.calc("lowest input", "Vin*(1 - p/100)", "V", "The regulator must still work here.", Vin=volts, p=change)
    if low < least:
        raise NotPossible(f"The input falls to {low:.3g} V, but it must stay above {least:.3g} V. Use a higher input voltage.")
    d.input_change = change / 100
    return volts, low, volts * (1 + change / 100)


def zener_regulator(d: Draft) -> None:
    wanted = d.target("output_voltage", 5.1, "V")
    amps = _load_current(d, wanted, 0.01)
    number, volts, test = _zener_for(d, wanted)
    source, low, high = _input(d, wanted + 1.5, float(f"{max(12, 2 * wanted):.3g}"))
    least = d.calc("zener current to keep", "Iz/2", "A", "Half the test current of the data sheet: enough to stay on the steep part.", Iz=test)
    ohms = d.pick("RS", "(Vmin - Vz)/(Iz + IL)", "At the lowest input, RS must still carry the load and the zener.", Vmin=low, Vz=volts, Iz=least, IL=amps)
    most = d.calc("zener current at worst", "(Vmax - Vz)/RS", "A", "Highest input and no load: the zener takes everything.", Vmax=high, Vz=volts, RS=ohms)
    watts = d.calc("zener power at worst", "Vz*I", "W", Vz=volts, I=most)
    if watts > ZENER_WATTS:
        raise NotPossible(f"The {number} would take {watts:.2g} W without a load, more than its {ZENER_WATTS:g} W. "
                          "Ask for less load current or a lower input voltage, or use a series regulator.")
    d.calc("power in RS at worst", "(Vmax - Vz)**2/RS", "W", "Choose a resistor with twice this rating.", Vmax=high, Vz=volts, RS=ohms)
    d.supply("Vin", "in", source)
    d.two("RS", "in", "out", ohms)
    d.add("D1", "zener", {"A": GROUND, "K": "out"}, number)
    _regulates(d, wanted, 10)
    d.note("A zener regulator wastes power all the time: what the load does not take goes through the zener.")


def series_regulator(d: Draft) -> None:
    wanted = d.target("output_voltage", 5, "V")
    amps = _load_current(d, wanted, 0.05)
    usual = float(f"{max(9, wanted + 5):.3g}")
    volts, low, high = _input(d, wanted + 2.5, usual)
    number, zener, test = _zener_for(d, wanted + VBE)
    d.calc("zener voltage needed", "Vout + VBE", "V", "The transistor's emitter follows its base, one VBE lower.", Vout=wanted, VBE=VBE)
    watts = d.calc("transistor power at worst", "(Vmax - Vout)*IL", "W", "It carries the whole load current and drops the difference.", Vmax=high, Vout=wanted, IL=amps)
    if watts > TRANSISTOR_WATTS or amps > MOST_AMPS:
        raise NotPossible(f"A 2N2222A would take {watts:.2g} W at {amps:.2g} A. It stands {TRANSISTOR_WATTS:g} W and {MOST_AMPS:g} A. "
                          "Ask for less current or a lower input voltage, or use a power transistor with a heat sink.")
    base = d.calc("base current", "IL/beta", "A", "The zener only has to spare the small base current, not the load current.", IL=amps, beta=BETA)
    ohms = d.pick("RB", "(Vmin - Vz)/(Iz/2 + IB)", "At the lowest input, RB must still feed the base and keep half the zener's test current.", Vmin=low, Vz=zener, Iz=test, IB=base)
    d.supply("Vin", "in", volts)
    d.two("RB", "in", "base", ohms)
    d.add("D1", "zener", {"A": GROUND, "K": "base"}, number)
    d.add("Q1", "npn", {"C": "in", "B": "base", "E": "out"}, "2N2222A")
    _regulates(d, wanted, 10)
    d.note("Nothing limits the current: a short circuit at the output destroys the transistor.")


def _load_current(d: Draft, volts: float, usual: float) -> float:
    load, amps = d.target("load", None, "ohm"), d.target("current", None, "A")
    if load and amps:
        raise DesignError("Give either load or current: each follows from the other.")
    if load is None and amps is None and "RL" not in d.fixed:
        amps, d.assumed["current"] = usual, f"{usual * 1000:g} mA"
    ohms = load or d.pick("RL", "Vout/I", "The load that draws the wanted current.", Vout=volts, I=amps or 1)
    d.two("RL", "out", GROUND, ohms)
    return volts / ohms


def _regulates(d: Draft, wanted: float, percent: float) -> None:
    d.kind = "regulator"
    d.check("output_v", wanted, unit="V", within=0.07)
    d.check("line_change_percent", percent / 2, "at most", unit="%")


# Waves

def clipper(d: Draft) -> None:
    amplitude = d.target("amplitude", 5, "V")
    hertz = d.target("frequency", 1000, "Hz")
    is_open = not (d.was_given("high_level") or d.was_given("low_level"))
    high = d.target("high_level", 3 if is_open else None, "V", -math.inf)
    low = d.target("low_level", -3 if is_open else None, "V", -math.inf)
    if high is not None and low is not None and low + 2 * DROP > high:
        raise NotPossible(f"The two levels must be at least {2 * DROP:g} V apart, or both diodes conduct at once.")
    for level in (high, low):
        if level is not None and abs(level) >= amplitude:
            raise NotPossible(f"The input only reaches {amplitude:g} V, so a level of {level:g} V cuts nothing. Give a larger amplitude.")
    load = d.target("load", None, "ohm")
    ohms = d.pick("R1", "R", "Takes the rest of the input voltage while a diode conducts. It also limits the diode current.", R=1000.0)
    d.signal("Vin", "in", amplitude, hertz)
    d.two("R1", "in", "out", ohms)
    if load:
        d.two("RL", "out", GROUND, load)
    if high is not None:
        volts = d.calc("V1", "Vhigh - Vd", "V", "D1 conducts one diode drop above this.", Vhigh=high, Vd=DROP)
        _held(d, "D1", "V1", volts, "A")
        d.check("high_v", high, "near", 0.2, "V")
    if low is not None:
        volts = d.calc("V2", "Vlow + Vd", "V", "D2 conducts one diode drop below this.", Vlow=low, Vd=DROP)
        _held(d, "D2", "V2", volts, "K")
        d.check("low_v", low, "near", 0.2, "V")
    d.kind, d.hertz, d.settle = "wave", hertz, 2
    d.note("The cut is rounded, not sharp, because a diode turns on gradually.")


def _held(d: Draft, diode: str, source: str, volts: float, pin: str) -> None:
    """A diode from the output to a fixed voltage, or to ground when that is almost 0."""
    volts = float(f"{volts:.3g}")
    end = GROUND if abs(volts) < 0.1 else {"V1": "ref1", "V2": "ref2"}[source]
    d.add(diode, "diode", {pin: "out", "K" if pin == "A" else "A": end}, "1N4148")
    if end != GROUND:
        d.supply(source, end, volts)


def clamper(d: Draft) -> None:
    amplitude = d.target("amplitude", 5, "V")
    hertz = d.target("frequency", 1000, "Hz")
    is_up = d.word("type", "positive", ("positive", "negative")) == "positive"
    level = d.target("level", None, "V", -math.inf)
    if amplitude < 1:
        raise NotPossible("The input must be larger than a diode drop. Use at least 1 V.")
    load = d.target("load", 1e5, "ohm")
    farads = d.pick("C1", "100/(f*RL)", "The capacitor keeps its charge for 100 periods, so the shape stays the same.", "E6", True, f=hertz, RL=load)
    d.signal("Vin", "in", amplitude, hertz)
    d.two("C1", "in", "out", farads)
    d.two("RL", "out", GROUND, load)
    sign = 1 if is_up else -1
    edge = -sign * DROP if level is None else level
    if level is None:
        volts = 0.0
        d.note(f"The diode goes to ground, so the wave rests one diode drop {'below' if is_up else 'above'} 0 V. Give `level` to put that edge elsewhere.")
    else:
        volts = d.calc("V1", "level + Vd" if is_up else "level - Vd", "V", "Makes up for the diode drop.", level=level, Vd=DROP)
    _held(d, "D1", "V1", volts, "K" if is_up else "A")
    d.calc("other edge of the wave", "level + 2*Vp" if is_up else "level - 2*Vp", "V", "The size of the wave does not change, only where it stands.", level=edge, Vp=amplitude)
    d.kind, d.hertz, d.settle = "wave", hertz, 20
    d.check("low_v" if is_up else "high_v", edge, "near", 0.25, "V")
    d.check("swing_v", 2 * amplitude, unit="V")


def voltage_doubler(d: Draft) -> None:
    wanted = d.target("output_voltage", 12, "V")
    hertz = d.target("frequency", 60, "Hz")
    ripple = d.target("ripple_percent", 5, "%")
    amps = _load_current(d, wanted, 0.005)
    if ripple > 20:
        raise NotPossible("The formulas only hold for small ripple. Ask for 20% or less.")
    swing = d.calc("ripple, peak to peak", "Vout*r/100", "V", Vout=wanted, r=ripple)
    farads = d.pick("C2", "I/(f*Vr)", "C2 feeds the load alone for almost a whole period.", "E12", True, I=amps, f=hertz, Vr=swing)
    pump = d.pick("C1", "C2", "C1 passes the same charge once per period. As large as C2, it loses about as much voltage.", "E12", C2=farads)
    peak = d.calc("input amplitude", "(Vout + 2*Vd + Vr/2 + I/(f*C1))/2", "V", "C1 is charged to one peak and stands on top of the next: two peaks minus two diodes.",
                  Vout=wanted, Vd=0.7, Vr=swing, I=amps, f=hertz, C1=pump)
    d.add("Vin", "ac voltage", {"1": "in", "2": GROUND}, amplitude=float(f"{peak:.3g}"), frequency=hertz)
    d.two("C1", "in", "x", pump)
    d.add("D1", "diode", {"A": GROUND, "K": "x"}, "1N4007")
    d.add("D2", "diode", {"A": "x", "K": "out"}, "1N4007")
    d.two("C2", "out", GROUND, farads)
    d.kind = "rectifier"
    d.check("output_mean_v", wanted, unit="V", within=0.07)
    d.check("ripple_percent", ripple, "at most", unit="%")
