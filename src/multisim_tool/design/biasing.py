# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Transistors at rest: the usual ways to set their current, and the current sources themselves."""

from __future__ import annotations

from collections.abc import Callable

from ..draw.request import GROUND
from .bjt import LARGEST, VBE, VCE, _ma
from .draft import Draft, NotPossible
from .mos import _rails, _start

Pair = Callable[[str, str], tuple[str, str]]


def _begin(d: Draft) -> tuple[float, float, float, str, str]:
    supply = d.target("supply", 12, "V")
    amps = d.target("current", 1e-3, "A")
    beta = d.target("beta", 120)
    kind = d.word("type", "npn", ("npn", "pnp"))
    number = d.word("part", "2N3904" if kind == "npn" else "2N3906")
    if amps > LARGEST:
        raise NotPossible(f"{_ma(amps)} is more than a small transistor should carry.")
    return supply, amps, beta, kind, number


def _sides(kind: str) -> tuple[str, str, Pair]:
    """Collector rail, emitter rail, and a way to keep the plus end up for both types."""
    if kind == "npn":
        return "VCC", GROUND, lambda high, low: (high, low)
    return GROUND, "VCC", lambda high, low: (low, high)


def _divider(d: Draft, names: tuple[str, str], net: str, supply: float, volts: float, base: float, kind: str) -> None:
    top, bottom, pair = _sides(kind)
    lower = d.pick(names[1], "VB/(10*IB)", "The divider carries ten times the base current, so beta hardly matters.", VB=volts, IB=base)
    upper = d.pick(names[0], "(VCC - VB)/(VB/RB + IB)", VCC=supply, VB=volts, RB=lower, IB=base)
    d.two(names[0], *pair(top, net), upper)
    d.two(names[1], *pair(net, bottom), lower)


def _finish(d: Draft, supply: float, watched: str, amps: float, knob: str = "") -> None:
    d.supply("V1", "VCC", supply)
    d.kind = "dc"
    d.check(f"current:{watched}", amps, unit="A")
    if knob:
        d.knob(f"current:{watched}", knob)
    d.check("all_active", 1, "at least")


def _biased(d: Draft, below: Callable[..., str], least: float) -> None:
    """A transistor with a base divider and RC. `below` adds whatever sets the emitter current and returns its knob."""
    supply, amps, beta, kind, number = _begin(d)
    top, _, pair = _sides(kind)
    share = d.calc("VE", f"max({least:g}, VCC/5)", "V", "Voltage left for whatever sets the emitter current.", VCC=supply)
    room = supply - share - VCE
    if room < 1:
        raise NotPossible(f"A supply of {supply:g} V is too low for this circuit.")
    base = d.calc("IB", "IC/beta", "A", IC=amps, beta=beta)
    _divider(d, ("RB1", "RB2"), "base", supply, share + VBE, base, kind)
    collector = d.pick("RC", "(VCC - VE - VCE)/(2*IC)", "Half of what is left, so the collector can move both ways.",
                       VCC=supply, VE=share, VCE=VCE, IC=amps)
    d.two("RC", *pair(top, "collector"), collector)
    d.add("Q1", kind, {"C": "collector", "B": "base", "E": "emitter"}, number)
    _finish(d, supply, "RC", amps, below(d, supply, amps, beta, kind, number, share))


def divider_bias(d: Draft) -> None:
    def resistor(d: Draft, _supply: float, amps: float, _beta: float, kind: str, _number: str, volts: float) -> str:
        _, bottom, pair = _sides(kind)
        d.two("RE", *pair("emitter", bottom), d.pick("RE", "VE/IC", "Turns the steady voltage into a steady current.", VE=volts, IC=amps))
        return "RE"

    _biased(d, resistor, 1.0)


def current_source_bias(d: Draft) -> None:
    def ideal(d: Draft, _supply: float, amps: float, _beta: float, kind: str, _number: str, _volts: float) -> str:
        _, bottom, _ = _sides(kind)
        # The current leaves the source at its pin 1.
        nets = {"1": bottom, "2": "emitter"} if kind == "npn" else {"1": "emitter", "2": bottom}
        d.add("I1", "dc current", nets, current=amps)
        d.note("I1 is an ideal current source. 'transistor current source bias' and 'current mirror bias' build it from real parts.")
        return ""

    _biased(d, ideal, 1.5)


def _source(d: Draft, name: str, net: str, supply: float, amps: float, beta: float, kind: str, number: str) -> str:
    """One transistor with a fixed base voltage draws a fixed current."""
    _, bottom, pair = _sides(kind)
    volts = d.calc("VRE", "min(1, VCC/10)", "V", "Voltage across RE. It keeps the current steady when VBE changes.", VCC=supply)
    steady = d.pick("RE", "VRE/I", "Sets the current.", VRE=volts, I=amps)
    base = d.calc(f"IB of {name}", "I/beta", "A", I=amps, beta=beta)
    _divider(d, ("R1", "R2"), "ref", supply, volts + VBE, base, kind)
    d.add(name, kind, {"C": net, "B": "ref", "E": "foot"}, number)
    d.two("RE", *pair("foot", bottom), steady)
    return "RE"


def transistor_source_bias(d: Draft) -> None:
    _biased(d, lambda d, supply, amps, beta, kind, number, _volts: _source(d, "Q2", "emitter", supply, amps, beta, kind, number), 2.0)
    d.connectors["emitter"] = "Ix"


def mirror_bias(d: Draft) -> None:
    def mirror(d: Draft, supply: float, amps: float, _beta: float, kind: str, number: str, _volts: float) -> str:
        top, bottom, pair = _sides(kind)
        volts = d.calc("VRE", "min(0.5, VCC/20)", "V", "A little voltage across both emitter resistors evens out differences between Q2 and Q3.", VCC=supply)
        even = d.pick("RE2", "VRE/I", VRE=volts, I=amps)
        ref = d.pick("RREF", "(VCC - VBE - VRE)/I", "Sets the current in Q3. Q2 copies it.", VCC=supply, VBE=VBE, VRE=volts, I=amps)
        d.add("Q2", kind, {"C": "emitter", "B": "ref", "E": "foot2"}, number)
        d.add("Q3", kind, {"C": "ref", "B": "ref", "E": "foot3"}, number)
        d.two("RE2", *pair("foot2", bottom), even)
        d.two("RE3", *pair("foot3", bottom), d.fixed.get("RE3", even))
        d.two("RREF", *pair(top, "ref"), ref)
        return "RREF"

    _biased(d, mirror, 2.0)
    d.connectors["emitter"] = "Ix"


def transistor_source(d: Draft) -> None:
    supply, amps, beta, kind, number = _begin(d)
    top, _, pair = _sides(kind)
    load = d.target("load", None, "ohm") or d.pick("RL", "VCC/(2*I)", "A load that leaves the transistor half the supply.", VCC=supply, I=amps)
    if amps * load > supply - VCE - min(1, supply / 10):
        raise NotPossible(f"{_ma(amps)} through {load:g} ohm needs {amps * load:.3g} V, more than the supply of {supply:g} V allows.")
    d.two("RL", *pair(top, "out"), load)
    _finish(d, supply, "RL", amps, _source(d, "Q1", "out", supply, amps, beta, kind, number))
    d.note("The current stays the same for any load, until the transistor runs out of voltage.")


def mosfet_bias(d: Draft) -> None:
    amps = d.target("current", 1e-3, "A")
    w = _start(d, 1, None, signal=False)
    supply = w["supply"]
    top, bottom = _rails(w)
    pair = (lambda a, b: (a, b)) if w["kind"] == "nmos" else (lambda a, b: (b, a))
    over = d.calc("Vov", "sqrt(2*ID/k)", "V", "Gate voltage above the threshold.", ID=amps, k=w["k"])
    volts = d.calc("VRS", "VDD/5", "V", "Voltage across RS. It keeps the current steady when the threshold changes.", VDD=supply)
    room = supply - volts - over
    gate = d.calc("VG", "VRS + Vt + Vov", "V", "The gate takes no current, so the divider only has to be light.", VRS=volts, Vt=w["vt"], Vov=over)
    if room < 0.5 or gate > 0.95 * supply:
        raise NotPossible(f"A supply of {supply:g} V is too low for {_ma(amps)} with this MOSFET.")
    lower = d.pick("RG2", "100e3", "Any large value works.")
    d.two("RG1", *pair(top, "gate"), d.pick("RG1", "RG2*(VDD - VG)/VG", RG2=lower, VDD=supply, VG=gate))
    d.two("RG2", *pair("gate", bottom), lower)
    d.two("RD", *pair(top, "drain"), d.pick("RD", "(VDD - VRS - Vov)/(2*ID)", "Half of what is left.", VDD=supply, VRS=volts, Vov=over, ID=amps))
    d.two("RS", *pair("source", bottom), d.pick("RS", "VRS/ID", VRS=volts, ID=amps))
    d.add("M1", w["kind"], {"D": "drain", "G": "gate", "S": "source"}, w["number"], w["model"])
    d.supply("V1", "VDD", supply)
    d.kind = "dc"
    d.check("current:RD", amps, unit="A")
    d.knob("current:RD", "RS")
    d.check("all_active", 1, "at least")
