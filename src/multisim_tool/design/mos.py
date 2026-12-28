# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Amplifiers with one or two MOSFETs."""

from __future__ import annotations

import math

from ..draw.request import GROUND
from .bjt import SPARE, _ma
from .draft import EXAMPLES, Draft, NotPossible
from .sums import parallel

CURRENTS = (1e-3, 2e-3, 3e-3, 5e-3, 10e-3, 0.7e-3, 0.5e-3, 0.3e-3, 0.2e-3, 0.1e-3, 50e-6, 20e-6)
FOLLOWER_CURRENTS = (2e-3, 5e-3, 10e-3, 20e-3, 30e-3, 50e-3)
STAGES = {1: "one gain stage", 2: "a gain stage and a follower"}
THRESHOLD, STRENGTH = 1.5, 0.02  # Volt and A/V^2 of the textbook transistor used when no part is named.


def _start(d: Draft, gain: float, load: float | None, signal: bool = True, supply: float = 12, usual: str = "nmos") -> dict:
    kind = d.word("type", usual, ("nmos", "pmos"))
    wants = {"kind": kind, "supply": d.target("supply", supply, "V"), "vt": d.target("threshold", THRESHOLD, "V"), "k": d.target("k", STRENGTH)}
    if signal:
        wants |= {"load": d.target("load", load, "ohm"), "swing": d.target("swing", 1, "V"), "low": d.target("low_cutoff", 100, "Hz"),
                  "into": d.target("input_resistance", 100_000, "ohm"), "frequency": d.target("frequency", 1000, "Hz")}
    number = d.word("part", "")
    if number and not (d.was_given("threshold") and d.was_given("k")):
        d.note(f"Threshold and k are typical textbook values, not those of a {number}. Give `threshold` and `k` from its data sheet for a better start.")
    model = None if number else _textbook(kind, wants["vt"], wants["k"])
    if not number:
        d.note(f"{model[0]} is a textbook transistor. Give `part`, such as {EXAMPLES[kind]}, for a real one.")
    return {**wants, "number": number, "model": model, "gain": gain}


def _textbook(kind: str, threshold: float, k: float) -> tuple[str, dict[str, float]]:
    return ("NMOS_BASIC" if kind == "nmos" else "PMOS_BASIC"), {"VTO": threshold if kind == "nmos" else -threshold, "KP": k, "LAMBDA": 0.005}


def _finish(d: Draft, w: dict, amplitude: float) -> None:
    d.supply("V1", "VDD", w["supply"])
    d.signal("Vin", "in", amplitude, w["frequency"])
    d.check("all_active", 1, "at least")
    d.check("not_clipped", 1, "at least")
    d.check("low_3db_hz", w["low"], "at most", unit="Hz")
    if d.was_given("input_resistance"):
        d.check("input_ohm", w["into"], "at least", unit="ohm")


def _gate(d: Draft, w: dict, volts: float) -> None:
    """The gate takes no current, so the divider only has to be light."""
    share = d.calc("divider ratio", "VG/VDD", "", VG=volts, VDD=w["supply"])
    if not 0 < share < 0.95:
        raise NotPossible(f"The gate would need {volts:.3g} V, too much for a supply of {w['supply']:g} V.")
    lower = d.pick("RG2", "1.2*Ri/(1 - a)", "Both gate resistors side by side make the input resistance.", Ri=w["into"], a=share)
    upper = d.pick("RG1", "RG2*(1 - a)/a", RG2=lower, a=share)
    couple = d.pick("Cin", "1/(2*pi*(fL/8)*Ri)", "", "E6", True, fL=w["low"], Ri=parallel(lower, upper))
    d.two("RG1", *_pair(w, _rails(w)[0], "gate"), upper)
    d.two("RG2", *_pair(w, "gate", _rails(w)[1]), lower)
    d.two("Cin", "in", "gate", couple)


def _rails(w: dict) -> tuple[str, str]:
    return ("VDD", GROUND) if w["kind"] == "nmos" else (GROUND, "VDD")


def _pair(w: dict, high: str, low: str) -> tuple[str, str]:
    return (high, low) if w["kind"] == "nmos" else (low, high)


def _out(d: Draft, w: dict, net: str, source: float) -> None:
    load = w["load"]
    if load is None:
        load = 1e6
        d.note("No load was given, so RL = 1 Meg only marks the output.")
    size = d.pick("Cout", "1/(2*pi*(fL/8)*(RL + Rs))", "", "E6", True, fL=w["low"], RL=load, Rs=source)
    d.two("Cout", net, "out", size)
    d.two("RL", "out", GROUND, load)


def common_source(d: Draft) -> None:
    gain = d.gain(10, -1)
    w = _start(d, gain, None)
    asked = d.target("transistors", None)
    if asked is not None and asked not in STAGES:
        raise NotPossible(f"I can use 1 or 2 MOSFETs, not {asked:g}: " + "; ".join(f"{n} = {text}" for n, text in STAGES.items()) + ".")
    reasons = []

    def attempt(draft: Draft, count: int) -> None:
        try:
            draft.first_that_works(CURRENTS, lambda more, amps: _amplifier(more, w, gain, amps, count))
        except NotPossible as error:
            reasons.append(f"With {STAGES[count]}: {error}")
            raise

    try:
        used = d.first_that_works([int(asked)] if asked else list(STAGES), attempt)
    except NotPossible:
        raise NotPossible(" ".join(reasons)) from None
    if not asked:
        d.assumed["transistors"] = f"{used} ({STAGES[used]})"
        for reason in reasons:
            d.note(reason)
    d.note("This circuit inverts: the output is upside down compared with the input.")
    _finish(d, w, w["swing"] / gain)
    d.check("gain", gain, unit="V/V")
    if "RSB" in d.parts:
        d.knob("gain", "RSB")


def _amplifier(d: Draft, w: dict, gain: float, amps: float, count: int) -> None:
    if count == 1:
        drain, _ = _gain_stage(d, w, amps, gain, w["load"], w["swing"])
        _out(d, w, "drain", drain)
        return
    top, bottom = _rails(w)

    def follower(draft: Draft, second: float) -> None:
        lost = w["vt"] + math.sqrt(2 * second / w["k"])  # Between the gate and the source of the follower.
        rest = w["supply"] - _drop(w, amps) - lost
        if rest <= SPARE * w["swing"]:
            raise NotPossible(f"A supply of {w['supply']:g} V leaves no room for a follower with {w['swing']:g} V swing.")
        steady = draft.pick("RS2", "VS2/ID2", "Source resistor of the follower.", VS2=rest, ID2=second)
        ends = parallel(steady, w["load"]) if w["load"] else steady
        if second * ends < SPARE * w["swing"]:
            raise NotPossible(f"Even {_ma(second)} in the follower cannot move this load by {w['swing']:g} V.")
        gm = draft.calc("gm of the follower", "sqrt(2*k*ID2)", "A/V", k=w["k"], ID2=second)
        loss = draft.calc("gain of the follower", "gm*R/(1 + gm*R)", "V/V", "Its gate takes no current, so the gain stage does not feel the load.", gm=gm, R=ends)
        if loss < 0.6:
            raise NotPossible(f"The follower would pass on only {loss:.2f} of the signal: the load is too heavy.")
        _gain_stage(draft, w, amps, gain / loss, None, w["swing"] / loss)
        draft.add("M2", w["kind"], {"D": top, "G": "drain", "S": "follow"}, w["number"], w["model"])
        draft.two("RS2", *_pair(w, "follow", bottom), steady)
        _out(draft, w, "follow", 1 / gm)

    d.first_that_works(FOLLOWER_CURRENTS, follower)


def _drop(w: dict, amps: float) -> float:
    return (w["supply"] - min(1.0, w["supply"] / 5) - math.sqrt(2 * amps / w["k"])) / 2


def _gain_stage(d: Draft, w: dict, amps: float, gain: float, load: float | None, swing: float) -> tuple[float, float]:
    """From `in` to `drain`. Returns RD and gm."""
    top, bottom = _rails(w)
    supply = w["supply"]
    over = d.calc("Vov", "sqrt(2*ID/k)", "V", "Gate voltage above the threshold.", ID=amps, k=w["k"])
    steady_v = d.calc("VRS", "min(1, VDD/5)", "V", "Voltage across RS. It keeps the current steady.", VDD=supply)
    drop = d.calc("VRD", "(VDD - VRS - Vov)/2", "V", "Equal room for the output both ways.", VDD=supply, VRS=steady_v, Vov=over)
    drain = d.pick("RD", "VRD/ID", VRD=drop, ID=amps)
    steady = d.pick("RS", "VRS/ID", VRS=steady_v, ID=amps)
    works = parallel(drain, load) if load else drain
    if amps * works < SPARE * swing or drop < SPARE * swing:
        raise NotPossible(f"The output can only move {min(amps * works, drop):.2g} V at {_ma(amps)}, less than the {swing:.3g} V needed with some spare.",
                          min(amps * works, drop) / (SPARE * swing))
    gm = d.calc("gm", "2*ID/Vov", "A/V", ID=amps, Vov=over)
    if gain > 0.9 * gm * works:
        raise NotPossible(f"One MOSFET stage reaches about {gm * works:.0f} V/V here; {gain:.3g} leaves no room.", 0.9 * gm * works / gain)
    between = d.calc("needed source resistance", "R/A - 1/gm", "ohm", "R is RD beside the load." if load else "", R=works, A=gain, gm=gm)
    signal = None
    if between < 0.95 * steady:
        signal = d.pick("RSB", "RS*X/(RS - X)", "RSB and the bypass capacitor lie beside RS, so only signals see RSB.", RS=steady, X=between)
    elif between > 1.05 * steady:
        raise NotPossible(f"RS alone gives more gain than {gain:.3g}. Use a larger voltage across RS or an op-amp.")
    _gate(d, w, steady_v + w["vt"] + over)
    d.add("M1", w["kind"], {"D": "drain", "G": "gate", "S": "source"}, w["number"], w["model"])
    d.two("RD", *_pair(w, top, "drain"), drain)
    d.two("RS", *_pair(w, "source", bottom), steady)
    if signal:
        d.two("RSB", "source", "bypass", signal)
        d.two("CS", "bypass", bottom, d.pick("CS", "1/(2*pi*(fL/3)*(RSB + 1/gm))", "Shorts RSB to the rail for signals.", "E6", True,
                                             fL=w["low"], RSB=signal, gm=gm))
    return drain, gm


def common_drain(d: Draft) -> None:
    given = d.gain(None)
    if given and given > 1:
        raise NotPossible("A source follower has a gain just below 1. For more gain use a common source.")
    w = _start(d, 1, 10_000)
    top, bottom = _rails(w)

    def design(draft: Draft, amps: float) -> None:
        over = draft.calc("Vov", "sqrt(2*ID/k)", "V", "Gate voltage above the threshold.", ID=amps, k=w["k"])
        volts = draft.calc("VS", "(VDD - Vov)/2", "V", "Equal room both ways.", VDD=w["supply"], Vov=over)
        steady = draft.pick("RS", "VS/ID", VS=volts, ID=amps)
        works = parallel(steady, w["load"])
        gm = draft.calc("gm", "2*ID/Vov", "A/V", ID=amps, Vov=over)
        size = draft.calc("gain", "gm*R/(1 + gm*R)", "V/V", "R is RS beside the load.", gm=gm, R=works)
        if amps * works < SPARE * w["swing"]:
            raise NotPossible(f"Even {_ma(amps)} cannot move a load of {w['load']:g} ohm by {w['swing']:g} V.")
        if size < 0.85:
            raise NotPossible(f"The gain would be only {size:.2f}: the load of {w['load']:g} ohm is too heavy.")
        _gate(draft, w, volts + w["vt"] + over)
        draft.add("M1", w["kind"], {"D": top, "G": "gate", "S": "source"}, w["number"], w["model"])
        draft.two("RS", *_pair(w, "source", bottom), steady)
        _out(draft, w, "source", 1 / gm)

    d.first_that_works((1e-3, 2e-3, 3e-3, 5e-3, 10e-3, 20e-3, 30e-3), design)
    _finish(d, w, w["swing"])
    d.check("gain", given or 0.8, "at least" if not given or given > 0.8 else "about", unit="V/V")


# Two stages of opposite types

SINK_ROOM = 0.3  # Volt an ideal current source is left with.


def two_stage_ideal(d: Draft) -> None:
    _two_stage(d, real=False)


def two_stage_sink(d: Draft) -> None:
    _two_stage(d, real=True)
    d.connectors["follow"] = "Ix"


def _two_stage(d: Draft, real: bool) -> None:
    """A gain stage, then a follower of the opposite type that is fed by a current source."""
    gain = d.gain(10, -1)
    w = _start(d, gain, 1000, usual="pmos")
    other = {**w, "kind": "nmos" if w["kind"] == "pmos" else "pmos"}
    other["number"] = d.word("follower_part", "")
    other["model"] = None if other["number"] else _textbook(other["kind"], w["vt"], w["k"])
    foot = d.calc("VRX", "min(1, VDD/8)", "V", "Voltage across RX. It keeps the current of the source steady.", VDD=w["supply"]) if real else 0.0

    def follower(draft: Draft, amps: float, current: float) -> None:
        over = math.sqrt(2 * current / w["k"])
        rest = _drop(w, amps) - w["vt"] - over - foot - (over if real else SINK_ROOM)
        if rest < SPARE * w["swing"]:
            raise NotPossible(f"A supply of {w['supply']:g} V leaves the follower only {max(rest, 0):.2g} V to move, less than {w['swing']:g} V with some spare.")
        if current < SPARE * w["swing"] / w["load"]:
            raise NotPossible(f"{_ma(current)} in the follower cannot move a load of {w['load']:g} ohm by {w['swing']:g} V.")
        gm = draft.calc("gm of the follower", "sqrt(2*k*IX)", "A/V", k=w["k"], IX=current)
        loss = draft.calc("gain of the follower", "gm*RL/(1 + gm*RL)", "V/V", "The current source takes no signal, so only the load counts.", gm=gm, RL=w["load"])
        if loss < 0.6:
            raise NotPossible(f"The follower would pass on only {loss:.2f} of the signal: the load is too heavy.")
        _gain_stage(draft, w, amps, gain / loss, None, w["swing"] / loss)
        rail, home = _rails(other)
        draft.add("M2", other["kind"], {"D": rail, "G": "drain", "S": "follow"}, other["number"], other["model"])
        if real:
            _sink(draft, other, current, foot)
        else:
            nets = {"1": home, "2": "follow"} if other["kind"] == "nmos" else {"1": "follow", "2": home}
            draft.add("I1", "dc current", nets, current=current)  # The current leaves the source at its pin 1.
        _out(draft, w, "follow", 1 / gm)

    options = [(amps, current) for current in FOLLOWER_CURRENTS for amps in CURRENTS]
    d.first_that_works(options, lambda draft, pick: follower(draft, *pick))
    d.note("This circuit inverts: the output is upside down compared with the input.")
    if not real:
        d.note("I1 is an ideal current source. 'two-stage mosfet amplifier with transistor current source' builds it from a MOSFET.")
    _finish(d, w, w["swing"] / gain)
    d.check("gain", gain, unit="V/V")
    if "RSB" in d.parts:
        d.knob("gain", "RSB")


def _sink(d: Draft, w: dict, amps: float, foot: float) -> None:
    """A MOSFET with a fixed gate voltage draws a fixed current."""
    top, bottom = _rails(w)
    over = math.sqrt(2 * amps / w["k"])
    gate = d.calc("VG3", "VRX + Vt + Vov", "V", VRX=foot, Vt=w["vt"], Vov=over)
    lower = d.pick("RG4", "100e3", "Any large value works: the gate takes no current.")
    d.two("RG3", *_pair(w, top, "ref"), d.pick("RG3", "RG4*(VDD - VG3)/VG3", RG4=lower, VDD=w["supply"], VG3=gate))
    d.two("RG4", *_pair(w, "ref", bottom), lower)
    d.two("RX", *_pair(w, "foot", bottom), d.pick("RX", "VRX/IX", "Sets the current of the source.", VRX=foot, IX=amps))
    d.add("M3", w["kind"], {"D": "follow", "G": "ref", "S": "foot"}, w["number"], w["model"])


__all__ = ["common_drain", "common_source", "two_stage_ideal", "two_stage_sink"]
