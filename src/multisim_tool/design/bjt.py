# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Amplifiers and current sources with bipolar transistors.

Every circuit is designed for NPN. For PNP the two supply rails trade places.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass

from ..draw.request import GROUND
from .draft import Draft, NotPossible
from .sums import parallel

VT = 0.0259  # Thermal voltage at 27 C.
VBE = 0.67
VCE = 0.4  # Least voltage a transistor needs to keep working.
STIFF = 10  # The base divider carries this many times the base current.
SPARE = 1.25  # More swing than asked for.
LARGEST = 0.05  # Ampere, for a small transistor.
CURRENTS = (1e-3, 1.5e-3, 2e-3, 3e-3, 5e-3, 7e-3, 10e-3, 0.7e-3, 0.5e-3, 0.3e-3, 0.2e-3, 0.1e-3)
STAGES = {1: "one gain stage", 2: "a gain stage and a follower", 3: "two gain stages and a follower"}


@dataclass(frozen=True)
class Wants:
    supply: float
    gain: float
    load: float | None
    swing: float
    beta: float
    low: float  # Lowest frequency.
    thd: float | None
    into: float | None  # Smallest input resistance.
    kind: str
    number: str

    @property
    def rails(self) -> tuple[str, str]:
        """Collector side and emitter side."""
        return ("VCC", GROUND) if self.kind == "npn" else (GROUND, "VCC")


def _wants(d: Draft, gain: float, load: float | None, supply: float = 12) -> Wants:
    kind = d.word("type", "npn", ("npn", "pnp"))
    return Wants(
        d.target("supply", supply, "V"), gain, d.target("load", load, "ohm"), d.target("swing", 1, "V"),
        d.target("beta", 120), d.target("low_cutoff", 100, "Hz"), d.target("thd_percent", None, "%"),
        d.target("input_resistance", None, "ohm"), kind, d.word("part", "2N3904" if kind == "npn" else "2N3906"))


def common_emitter(d: Draft) -> None:
    w = _wants(d, d.gain(10, -1), None)
    hertz = d.target("frequency", 1000, "Hz")
    asked = d.target("transistors", None)
    if asked is not None and asked not in STAGES:
        raise NotPossible(f"I can use 1, 2 or 3 transistors, not {asked:g}: " + "; ".join(f"{n} = {text}" for n, text in STAGES.items()) + ".")
    reasons = []

    def attempt(draft: Draft, count: int) -> None:
        try:
            _amplifier(draft, w, count)
        except NotPossible as error:
            reasons.append(f"With {STAGES[count]}: {error}")
            raise

    try:
        used = d.first_that_works([int(asked)] if asked else list(STAGES), attempt)
    except NotPossible as error:
        if not asked:
            raise NotPossible(" ".join(reasons)) from None
        more = _enough(d, w, int(asked))
        raise NotPossible(f"{error} {f'It is possible with {more} transistors: {STAGES[more]}.' if more else ''}".strip()) from None
    if not asked:
        d.assumed["transistors"] = f"{used} ({STAGES[used]})"
        for reason in reasons:
            d.note(reason)
    if used < 3:
        d.note("This circuit inverts: the output is upside down compared with the input.")
    else:
        d.note("Two gain stages invert twice, so the output has the same sign as the input.")
        if str(d.given.get("gain")).strip().startswith("-") and "db" not in str(d.given["gain"]).lower():
            d.note("You asked for a negative gain. That needs one or two transistors, or one more inverting stage.")
    d.supply("V1", "VCC", w.supply)
    d.signal("Vin", "in", w.swing / w.gain, hertz)
    d.check("gain", w.gain, unit="V/V")
    d.knob("gain", next(name for name in ("RG", "RG1", "RC") if name in d.parts))
    d.check("all_active", 1, "at least")
    d.check("not_clipped", 1, "at least")
    d.check("low_3db_hz", w.low, "at most", unit="Hz")
    if w.thd:
        d.check("thd_percent", w.thd, "at most", unit="%")
    if w.into:
        d.check("input_ohm", w.into, "at least", unit="ohm")


def _enough(d: Draft, w: Wants, asked: int) -> int | None:
    for count in range(asked + 1, 4):
        try:
            _amplifier(copy.deepcopy(d), w, count)
        except NotPossible:
            continue
        return count
    return None


def _amplifier(d: Draft, w: Wants, count: int) -> None:
    """Pick the bias first: the current, and how the supply voltage is shared."""
    options = [(share, amps) for share in (0.5, 0.6, 0.7, 0.8, 0.9, 1.0) for amps in CURRENTS]

    def design(draft: Draft, option: tuple[float, float]) -> None:
        share, amps = option
        if count == 1:
            _gain_stage(draft, w, "", amps, share, "in", "out", w.gain, w.load, w.swing, w.thd, w.into)
        elif count == 2:
            _gain_and_follower(draft, w, "", 2, amps, share, "in", w.gain, w.into)
        else:
            # The last stage makes the large swing and most of the distortion, so it gets the smaller gain.
            last = max(math.sqrt(w.gain) / 1.3, 2.0)
            into = _gain_and_follower(draft, w, "2", 3, amps, share, "mid", last, None)
            first = w.gain / last
            small = w.swing / last
            draft.first_that_works(
                [(s, a) for s in (0.5, 0.7, 0.9) for a in CURRENTS],
                lambda more, pick: _gain_stage(more, w, "1", pick[1], pick[0], "in", "mid", first, into, small, None, w.into))

    d.first_that_works(options, design)


def _gain_stage(d: Draft, w: Wants, tag: str, amps: float, share: float, start: str, end: str, gain: float,
                load: float | None, swing: float, thd: float | None, into: float | None, coupled: bool = True) -> float:
    """One common-emitter stage. Returns its input resistance."""
    top, bottom = w.rails
    n = {"": "", "1": "1", "2": "2"}[tag]
    if gain > 3:
        emitter = d.calc(f"VRE{n}", "min(1, VCC/5)", "V", "Voltage across RE. It keeps the current steady when VBE changes.", VCC=w.supply)
        most = w.supply - emitter - VCE - SPARE * swing
        drop = (w.supply - emitter - VCE) / 2
        if most <= 0:
            raise NotPossible(f"A swing of {swing:g} V does not fit in a supply of {w.supply:g} V.")
        drop = min(drop, most) if share <= 0.5 else min(drop + (most - drop) * (share - 0.5) * 2, most)
    else:  # A low gain needs no bypass: RC and RE set it, so they share the voltage in that ratio.
        span = w.supply - VCE - SPARE * swing * (1 + 1 / gain)
        if span <= 0:
            raise NotPossible(f"A swing of {swing:g} V does not fit in a supply of {w.supply:g} V.")
        real = gain
        for _ in range(8):  # The load lowers the gain, which the ratio must make up for.
            drop = span * share * real / (1 + real)
            real = gain * (1 + drop / amps / load) if load else gain
        drop = span * share * real / (1 + real)
        emitter = span * share / (1 + real)
        d.calc(f"VRE{n}", "V", "V", "RC and RE set the gain directly, so the supply voltage is shared in that ratio.", V=emitter)
    collector = d.pick(f"RC{n}", "VRC/IC", f"About {drop:.2g} V across RC leaves room for the swing.", VRC=drop, IC=amps)
    if gain > 3:
        steady = d.pick(f"RE{n}", "VRE/IC", VRE=emitter, IC=amps)
    else:
        steady = d.pick(f"RE{n}", "parallel(RC, RL)/A - re" if load else "RC/A - re", "No bypass capacitor: RE itself sets the gain.",
                        RC=collector, A=gain, re=VT / amps, **({"RL": load} if load else {}))
    works = parallel(collector, load) if load else collector
    moving = amps * works  # Largest AC voltage before the transistor turns off.
    if moving < SPARE * swing:
        raise NotPossible(f"The output can only move {moving:.2g} V at {_ma(amps)}, less than the {swing:g} V asked for with some spare."
                          + (f" The load of {load:.3g} ohm is too heavy for this stage." if load else ""), moving / (SPARE * swing))
    if thd:
        bent = 100 * swing * VT * gain / (4 * moving**2)
        if bent > 0.8 * thd:
            raise NotPossible(f"The distortion would be about {bent:.1f}%, too close to the limit of {thd:g}%.", 0.8 * thd / bent)
    small = d.calc(f"re{n}", "VT/IC", "ohm", "Resistance the emitter itself shows to small signals.", VT=VT, IC=amps)
    loaded = {"RL": load} if load else {}
    if gain > 3:
        limit = works / small
        if gain > 0.9 * limit:
            raise NotPossible(f"The gain can reach about {limit:.0f} V/V at most ({moving:.2g} V across the AC load / 26 mV), "
                              f"and {gain:.3g} leaves no room.", 0.9 * limit / gain)
        between = d.calc(f"needed emitter resistance{f' of stage {n}' if n else ''}", "parallel(RC, RL)/A - re" if load else "RC/A - re",
                         "ohm", "Gain = collector resistance / emitter resistance.", RC=collector, A=gain, re=small, **loaded)
        if between >= 0.95 * steady:
            raise NotPossible(f"RE alone already lowers the gain below {gain:g}.")
        signal = d.pick(f"RG{n}", "RE*X/(RE - X)", "RG and the bypass capacitor lie beside RE, so only signals see RG.", RE=steady, X=between)
        seen = small + parallel(steady, signal)
    else:
        seen = small + steady
        signal = None
    volts = d.calc(f"VB{n}", "IC*RE + VBE", "V", "Base voltage, counted from the emitter rail.", IC=amps, RE=steady, VBE=VBE)
    base = d.calc(f"IB{n}", "IC/beta", "A", IC=amps, beta=w.beta)
    names = (f"RB{n}1", f"RB{n}2") if n else ("RB1", "RB2")
    lower = d.pick(names[1], "VB/(10*IB)", "The divider carries ten times the base current, so beta hardly matters.", VB=volts, IB=base)
    upper = d.pick(names[0], "(VCC - VB)/(VB/RB + IB)", VCC=w.supply, VB=volts, RB=lower, IB=base)
    entry = parallel(upper, lower, w.beta * seen)
    d.calc(f"input resistance{f' of stage {n}' if n else ''}", f"parallel({names[0]}, {names[1]}, beta*r)", "ohm",
           **{names[0]: upper, names[1]: lower, "beta": w.beta, "r": seen})
    if into and entry < 1.15 * into:
        raise NotPossible(f"The input resistance would be about {entry:.3g} ohm, below or too close to {into:g}.", entry / (1.15 * into))
    lowest = w.low / 2
    couple = d.pick(f"Cin{n}", "1/(2*pi*(fL/8)*Ri)", "Large enough to pass everything above fL.", "E6", True, fL=lowest, Ri=entry)
    transistor = f"Q{n or 1}"
    direct = bool(n) and coupled  # The next stage starts with its own capacitor.
    where = {"C": end if direct else f"c{n}" if n or not coupled else "collector", "B": f"b{n}" if n else "base", "E": f"e{n}" if n else "emitter"}
    d.add(transistor, w.kind, where, w.number)
    d.two(names[0], *_pair(w, top, where["B"]), upper)
    d.two(names[1], *_pair(w, where["B"], bottom), lower)
    d.two(f"RC{n}", *_pair(w, top, where["C"]), collector)
    d.two(f"RE{n}", *_pair(w, where["E"], bottom), steady)
    d.two(f"Cin{n}", start, where["B"], couple)
    if signal:
        bypass = d.pick(f"CE{n}", "1/(2*pi*(fL/1.5)*(RG + re))", "Shorts RG to the rail for signals.", "E6", True, fL=lowest, RG=signal, re=small)
        d.two(f"RG{n}", where["E"], f"g{n}" if n else "bypass", signal)
        d.two(f"CE{n}", f"g{n}" if n else "bypass", bottom, bypass)
    if coupled and not direct:
        _output(d, "Cout", where["C"], end, load, lowest, collector)
    return entry


def _output(d: Draft, name: str, net: str, end: str, load: float | None, low: float, source: float) -> None:
    """Block DC on the way out. Without a load, a light resistor gives the output a DC path."""
    if load is None:
        load = 1e6
        d.note("No load was given, so RL = 1 Meg only marks the output.")
    size = d.pick(name, "1/(2*pi*(fL/8)*(RL + Rs))", "", "E6", True, fL=low, RL=load, Rs=source)
    d.two(name, net, end, size)
    d.two("RL", end, GROUND, load)


def two_stage(d: Draft) -> None:
    """A gain stage and a follower of the opposite type, which shifts the voltage back."""
    w = _wants(d, d.gain(10, -1), 1000)
    hertz = d.target("frequency", 1000, "Hz")
    second = d.word("follower_part", "2N3906" if w.kind == "npn" else "2N3904")
    if w.gain <= 3:
        raise NotPossible("For a gain of 3 or less, use a common emitter. This circuit is meant for more.")
    options = [(amps, current) for current in (2e-3, 3e-3, 5e-3, 10e-3, 20e-3, 30e-3) for amps in CURRENTS]
    d.first_that_works(options, lambda draft, pick: _opposite_follower(draft, w, second, *pick))
    d.note("This circuit inverts: the output is upside down compared with the input.")
    d.supply("V1", "VCC", w.supply)
    d.signal("Vin", "in", w.swing / w.gain, hertz)
    d.check("gain", w.gain, unit="V/V")
    d.knob("gain", "RG")
    d.check("all_active", 1, "at least")
    d.check("not_clipped", 1, "at least")
    d.check("low_3db_hz", w.low, "at most", unit="Hz")
    if w.thd:
        d.check("thd_percent", w.thd, "at most", unit="%")
    if w.into:
        d.check("input_ohm", w.into, "at least", unit="ohm")


def _opposite_follower(d: Draft, w: Wants, number: str, amps: float, current: float) -> None:
    top, bottom = w.rails
    drop = (w.supply - min(1.0, w.supply / 5) - VCE) / 2  # Across RC, as the gain stage will choose it.
    rest = drop - VBE  # Across the follower's emitter resistor.
    if rest <= SPARE * w.swing:
        raise NotPossible(f"A supply of {w.supply:g} V leaves no room for a follower with {w.swing:g} V swing.")
    if amps < 8 * current / w.beta:
        raise NotPossible(f"The gain stage needs at least {_ma(8 * current / w.beta)} to feed the follower.")
    steady = d.pick("RE2", "(VRC - VBE)/IC2", "The follower sits one VBE from the collector of Q1.", VRC=drop, VBE=VBE, IC2=current)
    ends = parallel(steady, w.load) if w.load else steady
    if current * ends < SPARE * w.swing:
        raise NotPossible(f"Even {_ma(current)} in the follower cannot move this load by {w.swing:g} V.")
    weight = d.calc("load seen by the gain stage", "beta*R", "ohm", "The follower makes its load look beta times lighter.", beta=w.beta, R=ends)
    loss = d.calc("gain of the follower", "R/(R + re)", "V/V", R=ends, re=VT / current)
    _gain_stage(d, w, "", amps, 0.5, "in", "", w.gain / loss, weight, w.swing / loss, w.thd, w.into, coupled=False)
    d.add("Q2", "pnp" if w.kind == "npn" else "npn", {"C": bottom, "B": "c", "E": "follow"}, number)
    d.two("RE2", *_pair(w, top, "follow"), steady)
    _output(d, "Cout", "follow", "out", w.load, w.low / 2, 10.0)


def _gain_and_follower(d: Draft, w: Wants, tag: str, number: int, amps: float, share: float, start: str, gain: float,
                       into: float | None) -> float:
    """The follower drives the load, so the gain stage hardly notices it."""
    top, bottom = w.rails
    n = tag
    step = min(1.0, w.supply / 5)
    room = w.supply - step - VCE - SPARE * w.swing
    drop = max(min((w.supply - step - VCE) / 2 * (0.7 + 0.6 * share), room), 0)
    rest = w.supply - drop - VBE  # Voltage across the follower's emitter resistor.
    name = f"RE{number}"
    if rest <= SPARE * w.swing:
        raise NotPossible(f"A supply of {w.supply:g} V leaves no room for a follower with {w.swing:g} V swing.")
    if w.load:
        most = w.load * (rest / (SPARE * w.swing) - 1)
        follower = d.pick(name, "0.8*RL*(VE/(1.25*Vo) - 1)", "Small enough that the follower still conducts at the lowest output.",
                          RL=w.load, VE=rest, Vo=w.swing) if most < rest / 2e-3 else d.pick(name, "VE/IE", VE=rest, IE=2e-3)
    else:
        follower = d.pick(name, "VE/IE", "About 2 mA for the follower.", VE=rest, IE=2e-3)
    current = d.calc("follower current", "VE/RE", "A", VE=rest, RE=follower)
    if current > LARGEST:
        raise NotPossible(f"The follower would need {_ma(current)}, more than a small transistor should carry.")
    if amps < 8 * current / w.beta:
        raise NotPossible(f"The gain stage needs at least {_ma(8 * current / w.beta)} to feed the follower.", amps * w.beta / (8 * current))
    ends = parallel(follower, w.load) if w.load else follower
    weight = d.calc("load seen by the gain stage", "beta*R", "ohm", "The follower makes its load look beta times lighter.", beta=w.beta, R=ends)
    loss = d.calc("gain of the follower", "R/(R + re)", "V/V", R=ends, re=VT / current)
    shift = 2 * share - 1
    entry = _gain_stage(d, w, n, amps, max(shift, 0) / 2 + 0.5 if share > 0.5 else 0.5, start, "", gain / loss, weight, w.swing / loss,
                        w.thd, into, coupled=False)
    collector = f"c{n}" if n else "c"
    d.add(f"Q{number}", w.kind, {"C": top, "B": collector, "E": "follow"}, w.number)
    d.two(name, *_pair(w, "follow", bottom), follower)
    _output(d, "Cout", "follow", "out", w.load, w.low / 2, 10.0)
    return entry


def _pair(w: Wants, high: str, low: str) -> tuple[str, str]:
    """Keep the plus end up for both transistor types."""
    return (high, low) if w.kind == "npn" else (low, high)


def _ma(amps: float) -> str:
    return f"{amps * 1000:.3g} mA"


def common_collector(d: Draft) -> None:
    given = d.gain(None)
    if given and given > 1:
        raise NotPossible("An emitter follower has a gain just below 1. For more gain use a common emitter, if needed with a follower behind it.")
    w = _wants(d, 1, 1000)
    hertz = d.target("frequency", 1000, "Hz")
    top, bottom = w.rails
    volts = d.calc("VE", "VCC/2", "V", "Half the supply leaves equal room both ways.", VCC=w.supply)

    def design(draft: Draft, amps: float) -> None:
        steady = draft.pick("RE", "VE/IC", VE=volts, IC=amps)
        works = parallel(steady, w.load)
        if amps * works < SPARE * w.swing:
            raise NotPossible(f"Even {_ma(amps)} cannot move a load of {w.load:g} ohm by {w.swing:g} V.")
        small = draft.calc("re", "VT/IC", "ohm", VT=VT, IC=amps)
        draft.calc("gain", "R/(R + re)", "V/V", "R is RE beside the load.", R=works, re=small)
        base = draft.calc("IB", "IC/beta", "A", IC=amps, beta=w.beta)
        lower = draft.pick("RB2", "VB/(10*IB)", "The divider carries ten times the base current.", VB=volts + VBE, IB=base)
        upper = draft.pick("RB1", "(VCC - VB)/(VB/RB2 + IB)", VCC=w.supply, VB=volts + VBE, RB2=lower, IB=base)
        entry = draft.calc("input resistance", "parallel(RB1, RB2, beta*R)", "ohm", RB1=upper, RB2=lower, beta=w.beta, R=works + small)
        if w.into and entry < 1.15 * w.into:
            raise NotPossible(f"The input resistance would be about {entry:.3g} ohm, below or too close to {w.into:g}.")
        couple = draft.pick("Cin", "1/(2*pi*(fL/8)*Ri)", "", "E6", True, fL=w.low, Ri=entry)
        draft.add("Q1", w.kind, {"C": top, "B": "base", "E": "emitter"}, w.number)
        draft.two("RB1", *_pair(w, top, "base"), upper)
        draft.two("RB2", *_pair(w, "base", bottom), lower)
        draft.two("RE", *_pair(w, "emitter", bottom), steady)
        draft.two("Cin", "in", "base", couple)
        _output(draft, "Cout", "emitter", "out", w.load, w.low, small)

    d.first_that_works((*CURRENTS[:7], 15e-3, 20e-3, 30e-3, 50e-3), design)
    d.supply("V1", "VCC", w.supply)
    d.signal("Vin", "in", w.swing, hertz)
    d.check("gain", given or 0.9, "at least" if not given or given > 0.9 else "about", unit="V/V")
    d.check("all_active", 1, "at least")
    d.check("not_clipped", 1, "at least")
    d.check("low_3db_hz", w.low, "at most", unit="Hz")
    if w.into:
        d.check("input_ohm", w.into, "at least", unit="ohm")


def common_base(d: Draft) -> None:
    w = _wants(d, d.gain(10, 1), None)
    hertz = d.target("frequency", 1000, "Hz")
    top, bottom = w.rails
    emitter = d.calc("VRE", "min(1, VCC/5)", "V", "Voltage across RE. It keeps the current steady.", VCC=w.supply)
    drop = d.calc("VRC", "(VCC - VRE - VCE)/2", "V", "Equal room for the output both ways.", VCC=w.supply, VRE=emitter, VCE=VCE)

    def design(draft: Draft, amps: float) -> None:
        collector = draft.pick("RC", "VRC/IC", VRC=drop, IC=amps)
        steady = draft.pick("RE", "VRE/IC", VRE=emitter, IC=amps)
        works = parallel(collector, w.load) if w.load else collector
        small = draft.calc("re", "VT/IC", "ohm", "What the emitter itself shows to small signals.", VT=VT, IC=amps)
        if amps * works < SPARE * w.swing:
            raise NotPossible(f"The output can only move {amps * works:.2g} V, less than the {w.swing:g} V asked for with some spare.")
        if w.gain > 0.9 * works / small:
            raise NotPossible(f"The gain can reach about {works / small:.0f} V/V at most; {w.gain:.3g} leaves no room.")
        series = draft.pick("RG", "R/A - re", "In series with the input. R is RC beside the load.", R=works, A=w.gain, re=small)
        entry = draft.calc("input resistance", "RG + parallel(RE, re)", "ohm", "Low: that is typical for a common base.", RG=series, RE=steady, re=small)
        if w.into and entry < 1.1 * w.into:
            raise NotPossible(f"The input resistance would be about {entry:.3g} ohm. A common base is always low; use a common emitter.")
        volts = draft.calc("VB", "IC*RE + VBE", "V", IC=amps, RE=steady, VBE=VBE)
        base = draft.calc("IB", "IC/beta", "A", IC=amps, beta=w.beta)
        lower = draft.pick("RB2", "VB/(10*IB)", "The divider carries ten times the base current.", VB=volts, IB=base)
        upper = draft.pick("RB1", "(VCC - VB)/(VB/RB2 + IB)", VCC=w.supply, VB=volts, RB2=lower, IB=base)
        couple = draft.pick("Cin", "1/(2*pi*(fL/3)*Ri)", "", "E6", True, fL=w.low, Ri=entry)
        hold = draft.pick("CB", "1/(2*pi*(fL/8)*RB)", "Holds the base still for signals.", "E6", True,
                          fL=w.low, RB=parallel(lower, upper, w.beta * (small + series)))
        draft.add("Q1", w.kind, {"C": "collector", "B": "base", "E": "emitter"}, w.number)
        draft.two("RB1", *_pair(w, top, "base"), upper)
        draft.two("RB2", *_pair(w, "base", bottom), lower)
        draft.two("CB", "base", GROUND, hold)
        draft.two("RC", *_pair(w, top, "collector"), collector)
        draft.two("RE", *_pair(w, "emitter", bottom), steady)
        draft.two("Cin", "in", "mid", couple)
        draft.two("RG", "mid", "emitter", series)
        _output(draft, "Cout", "collector", "out", w.load, w.low, collector)

    d.first_that_works(CURRENTS, design)
    d.supply("V1", "VCC", w.supply)
    d.signal("Vin", "in", w.swing / w.gain, hertz)
    d.check("gain", w.gain, unit="V/V")
    d.knob("gain", "RG")
    d.check("all_active", 1, "at least")
    d.check("not_clipped", 1, "at least")
    d.check("low_3db_hz", w.low, "at most", unit="Hz")
    if w.into:
        d.check("input_ohm", w.into, "at least", unit="ohm")


def current_mirror(d: Draft) -> None:
    supply = d.target("supply", 12, "V")
    amps = d.target("current", 1e-3, "A")
    load = d.target("load", None, "ohm")
    kind = d.word("type", "npn", ("npn", "pnp"))
    number = d.word("part", "2N3904" if kind == "npn" else "2N3906")
    if amps > LARGEST:
        raise NotPossible(f"{_ma(amps)} is more than a small transistor should carry.")
    if supply < VBE + 0.5:
        raise NotPossible(f"A supply of {supply:g} V is too low for a mirror.")
    rail, home = ("VCC", GROUND) if kind == "npn" else (GROUND, "VCC")
    ref = d.pick("RREF", "(VCC - VBE)/I", "Sets the current in Q1. Q2 has the same base voltage, so it copies it.", VCC=supply, VBE=VBE, I=amps)
    drop = load or d.pick("RL", "VCC/(2*I)", "A load that leaves Q2 half the supply.", VCC=supply, I=amps)
    if amps * drop > supply - VCE:
        raise NotPossible(f"{_ma(amps)} through {drop:g} ohm needs {amps * drop:.3g} V, more than the supply of {supply:g} V allows.")
    pair = (lambda a, b: (a, b)) if kind == "npn" else (lambda a, b: (b, a))
    d.supply("V1", "VCC", supply)
    d.two("RREF", *pair(rail, "ref"), ref)
    d.two("RL", *pair(rail, "out"), drop)
    d.add("Q1", kind, {"C": "ref", "B": "ref", "E": home}, number)
    d.add("Q2", kind, {"C": "out", "B": "ref", "E": home}, number)
    d.kind = "dc"
    d.check("current:RL", amps, unit="A")
    d.knob("current:RL", "RREF")
    d.check("all_active", 1, "at least")
    d.note("The copy differs a little from the original: both bases take current, and Q2 has another collector voltage than Q1.")


def differential_pair(d: Draft) -> None:
    gain = d.gain(20)
    supply = d.target("supply", 12, "V")
    swing = d.target("swing", 1, "V")
    hertz = d.target("frequency", 1000, "Hz")
    amps = d.target("current", 1e-3, "A")  # In the tail.
    number = d.word("part", "2N3904")
    each = d.calc("current in each transistor", "I/2", "A", "The tail current splits evenly.", I=amps)
    small = d.calc("re", "VT/IC", "ohm", VT=VT, IC=each)
    tail = d.pick("RT", "(VEE - VBE)/I", "Sets the tail current from the negative supply.", VEE=supply, VBE=VBE, I=amps)
    most = supply - SPARE * swing - VCE
    highest = most / each / (2 * small)
    if gain > 0.9 * highest:
        raise NotPossible(f"With a supply of +/-{supply:g} V this pair reaches about {highest:.0f} V/V from one input to one output.")
    collector = d.pick("RC2", "VRC/IC", "Half the supply across the collector resistor.", VRC=min(supply / 2, most), IC=each)
    needed = d.calc("needed emitter resistance", "RC/(2*A) - re", "ohm", "One input drives both transistors in series, hence the 2.",
                    RC=collector, A=gain, re=small)
    if needed <= 0:
        collector = d.pick("RC2", "2*A*re*1.1", "Larger, to reach the gain.", A=gain, re=small)
        needed = d.calc("needed emitter resistance", "RC/(2*A) - re", "ohm", RC=collector, A=gain, re=small)
    if each * collector > most:
        raise NotPossible(f"RC would need {each * collector:.3g} V, which does not fit in +{supply:g} V.")
    emitter = d.pick("RE1", "X", "One in each emitter. They set the gain and allow larger inputs.", X=needed)
    d.supply("V1", "VCC", supply)
    d.supply("V2", "VEE", -supply)
    d.signal("Vin", "in", swing / gain, hertz)
    d.add("Q1", "npn", {"C": "c1", "B": "in", "E": "e1"}, number)
    d.add("Q2", "npn", {"C": "out", "B": GROUND, "E": "e2"}, number)
    d.two("RC1", "VCC", "c1", d.fixed.get("RC1", collector))
    d.two("RC2", "VCC", "out", collector)
    d.two("RE1", "e1", "tail", emitter)
    d.two("RE2", "tail", "e2", d.fixed.get("RE2", emitter))
    d.two("RT", "tail", "VEE", tail)
    d.check("gain", gain, unit="V/V")
    d.knob("gain", "RE1+RE2")
    d.check("all_active", 1, "at least")
    d.check("not_clipped", 1, "at least")
    d.note("The other base is grounded. The output at Q2 has the same sign as the input; the collector of Q1 has the opposite sign.")
