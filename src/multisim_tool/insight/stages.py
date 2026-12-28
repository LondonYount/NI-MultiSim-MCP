# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""See a circuit the way a designer does: which stage does what, and what sets its numbers."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from ..design.sums import engineering
from ..draw.request import GROUND, Wanted
from ..study import SignalPath, Study
from .digital import Digital, with_digital
from .logic_words import tell_logic
from .network import Device, Network, terminals

VT = 0.025865  # Thermal voltage at 27 degrees.
QUIET = 1e-7  # Of the input: no signal arrives here.
FAINT = 1e-3  # Of the input: too little to work out a gm from.
SHORT = 1.0  # Ohm to ground: a rail for signals.
REGIONS = {"active": "in its active region", "saturation": "in saturation (where a MOSFET amplifies)", "triode": "in its triode region",
           "off": "off", "saturated": "saturated (stuck on)", "reverse": "running backwards", "not known": "in a region the model does not show"}
EDGE = {"bjt": 0.3}  # Volts a transistor needs to stay active.


@dataclass(frozen=True)
class Stage:
    """One transistor with everything around it."""

    name: str
    family: str  # "bjt" or "mos".
    role: str  # "common emitter", ..., "bias".
    top: str
    control: str
    bottom: str
    amps: float
    gm: float
    volts: float  # Between top and bottom.
    needs: float  # Below this many volts it is no longer active.
    region: str
    load: float  # Ohm at the top for signals, and for DC.
    load_dc: float
    tail: float  # Ohm at the bottom for signals, and for DC.
    tail_dc: float  # Resistors only, without other transistors.
    base_dc: float  # Ohm that feed the control pin at DC.
    base_amps: float
    arriving: float  # Share of the source's signal at the input pin.
    is_estimate: bool = False

    @property
    def small(self) -> float:
        return 1 / self.gm if self.gm else math.inf

    @property
    def gain(self) -> float:
        """By hand, from its input pin to its output pin."""
        if self.role in ("common collector", "common drain"):
            return self.tail / (self.small + self.tail)
        if self.role in ("common base", "common gate"):
            return self.load / self.small
        return self.load / (self.small + self.tail)

    @property
    def is_follower(self) -> bool:
        return self.role in ("common collector", "common drain")

    @property
    def room(self) -> tuple[float, float]:
        """How far the output can move until the transistor turns off, and until it leaves the active region."""
        works = self.tail if self.is_follower else self.load
        return self.amps * works, max(self.volts - self.needs, 0.0)


@dataclass(frozen=True)
class View:
    """A measured circuit, ready to reason about."""

    study: Study
    parts: Mapping[str, Wanted]
    network: Network
    stages: tuple[Stage, ...]
    path: SignalPath | None
    hertz: float
    signal: Mapping[str, complex] = field(default_factory=dict)  # Per volt of input, by hand.
    digital: Digital | None = None  # Only with logic parts.

    def at(self, net: str) -> list[Wanted]:
        return [part for part in self.parts.values() if net in part.nets.values()]

    def between(self, kind: str, first: str, second: str) -> list[Wanted]:
        return [part for part in self.parts.values() if part.kind.endswith(kind) and {first, second} == set(part.nets.values())]

    def dc(self, net: str) -> float:
        return 0.0 if net == GROUND else self.study.summary["dc_volts"].get(net, 0.0)

    def is_rail(self, net: str) -> bool:
        return net == GROUND or net in self.study.roles.supplies

    @property
    def measured(self) -> Mapping[str, Any]:
        """The gain entry of the first path."""
        return next(iter(self.study.summary["gain"].values()), {})

    @property
    def amplitude(self) -> float:
        return float(self.parts[self.path.source].values.get("amplitude", 0) or 0) if self.path else 0.0


def look(study: Study, parts: Sequence[Wanted]) -> View:
    names = study.roles.names
    renamed = [replace(part, nets={pin: names.get(net, net) for pin, net in part.nets.items()}) for part in parts]
    named = {part.name: part for part in renamed}
    path = study.roles.paths[0] if study.roles.paths else None
    measured = next(iter(study.summary["gain"].values()), {})
    hertz = float(measured.get("at_hz") or 1000.0)
    found = {name: its for name, its in study.summary["transistors"].items() if name in named}
    devices = {name: Device(its["gm"], its["ic"] / its["ib"] if its.get("ib") else math.inf) for name, its in found.items() if its["gm"] > 0}
    guessed = _hidden(study, named, devices, hertz)
    devices |= {name: Device(its["gm"]) for name, its in guessed.items() if its["gm"] > 0}
    network = Network(renamed, devices, hertz)
    resting = Network(renamed, devices, 0.0)
    signal = network.driven(path.source) if path and path.source in named else {}
    stages = tuple(_stage(named[name], its, network, resting, signal, name in guessed) for name, its in {**found, **guessed}.items())
    return with_digital(View(study, named, network, stages, path, hertz, signal))


def _hidden(study: Study, parts: Mapping[str, Wanted], devices: Mapping[str, Device], hertz: float) -> dict[str, dict[str, Any]]:
    """Some maker's models hide the inside of a MOSFET. Work gm out from the signals around it."""
    found = {}
    volts = study.summary["dc_volts"]
    sweep = study.results.get("ac")
    for part in parts.values():
        if part.kind not in ("nmos", "pmos") or part.name in study.summary["transistors"]:
            continue
        top, control, bottom = terminals(part)
        amps = max(sum(abs(study.summary["currents"].get(other.name, {}).get("a", 0.0)) for other in parts.values()
                       if other.kind == "resistor" and net in other.nets.values()) for net in (top, bottom))
        across = abs(volts.get(top, 0.0) - volts.get(bottom, 0.0))
        gm = 0.0
        if sweep:
            at = min(range(len(sweep.points)), key=lambda i: abs(math.log(sweep.points[i] / hertz)))

            def ac(net: str) -> complex:
                return sweep.traces[f"V({net})"][at] if f"V({net})" in sweep.traces else 0j

            tail = abs(Network(list(parts.values()), devices, hertz).impedance(bottom, (part.name,)))
            load = abs(Network(list(parts.values()), devices, hertz).impedance(top, (part.name,)))
            moving = abs(ac(top)) / load if load > SHORT else abs(ac(bottom)) / max(tail, 1e-3)
            is_driven = _is_reached(parts, study.roles.supplies, study.roles.inputs, {control, bottom}, part.name)
            drive = abs(ac(control) - ac(bottom)) if is_driven else 0.0  # Otherwise it is a current source.
            gm = moving / drive if drive > FAINT else 0.0
        over = 2 * amps / gm if gm else 0.0
        found[part.name] = {"id": amps, "gm": gm, "vds": across, "over": over,
                            "region": ("saturation" if across >= over else "triode") if gm else "not known"}
    return found


def _is_reached(parts: Mapping[str, Wanted], supplies: Mapping[str, float], inputs: Sequence[str], wanted: set[str], without: str) -> bool:
    """Whether the signal gets to one of the nets by a way that does not lead through this part."""
    seen = list(inputs)
    for net in seen:
        for part in parts.values():
            if part.name != without and net in part.nets.values() and not part.kind.endswith("voltage"):
                seen += [n for n in dict.fromkeys(part.nets.values()) if n not in seen and n != GROUND and n not in supplies]
    return bool(wanted & set(seen))


def _stage(part: Wanted, its: Mapping[str, Any], network: Network, resting: Network, signal: Mapping[str, complex], guessed: bool) -> Stage:
    top, control, bottom = terminals(part)
    is_bjt = "ic" in its
    off = (part.name,)
    load, tail = abs(network.impedance(top, off)), abs(network.impedance(bottom, off))
    role, entry = _role(is_bjt, signal, top, control, bottom, load)
    over = its.get("over", 0.0) if guessed else _overdrive(its)
    return Stage(
        part.name, "bjt" if is_bjt else "mos", role, top, control, bottom, its["ic"] if is_bjt else its["id"], its["gm"],
        abs(its["vce"]) if is_bjt else its["vds"], EDGE["bjt"] if is_bjt else over, its["region"],
        load, abs(resting.impedance(top, off)), tail, abs(resting.impedance(bottom, tuple(resting.devices) + off)), abs(resting.impedance(control, off)),
        its.get("ib", 0.0), abs(signal.get(entry, 0)) if role != "bias" else 0.0, guessed,
    )


def _overdrive(its: Mapping[str, Any]) -> float:
    """Closed models give no threshold voltage outside saturation. There ID/gm = VOV - VDS/2."""
    if its.get("vth", 0.0) is not None:
        return abs(its.get("vgs", 0.0) - its.get("vth", 0.0))
    return min(its["id"] / its["gm"] + its["vds"] / 2, its["vgs"]) if its["gm"] else 0.0


def _role(is_bjt: bool, signal: Mapping[str, complex], top: str, control: str, bottom: str, load: float) -> tuple[str, str]:
    drive, below = abs(signal.get(control, 0)), abs(signal.get(bottom, 0))
    if max(drive, below) < QUIET or top == control:
        return "bias", control
    if drive < 0.1 * below:
        return ("common base" if is_bjt else "common gate"), bottom
    if load < SHORT:
        return ("common collector" if is_bjt else "common drain"), control
    return ("common emitter" if is_bjt else "common source"), control


def tell(view: View) -> list[str]:
    """Each stage in a sentence or two, with its numbers."""
    found = tell_logic(view)
    for s in view.stages:
        e = engineering
        about = "about " if s.is_estimate else ""
        bias = f"{s.name} carries {about}{e(s.amps, 'A')} with {e(s.volts, 'V')} across it and is {REGIONS.get(s.region, s.region)}."
        if s.role == "bias" and view.digital and s.control in view.digital.coupled:
            found.append(f"{bias} Its signal comes from the logic, so there is no input to measure a gain from.")
            continue
        if s.role == "bias":
            found.append(f"{bias} It sets a bias and does not carry the signal.")
            continue
        small = "re" if s.family == "bjt" else "1/gm"
        if s.region not in ("active", "saturation", "not known"):
            found.append(f"{bias} As a {s.role} it should be in its active region, so its gain formula does not hold now.")
        elif s.is_follower:
            found.append(f"{bias} It is a {s.role} (follower): gain = R/({small} + R) = {e(s.tail)}/({e(s.small)} + {e(s.tail)}) = {s.gain:.3g} V/V.")
        elif s.role in ("common base", "common gate"):
            found.append(f"{bias} It is a {s.role}: gain = R/{small} = {e(s.load)}/{e(s.small)} = {s.gain:.3g} V/V.")
        else:
            under = "RE" if s.family == "bjt" else "RS"
            found.append(f"{bias} It is a {s.role}: gain = R/({small} + {under}) = {e(s.load)}/({e(s.small)} + {e(s.tail if s.tail > SHORT / 2 else 0)}) = {s.gain:.3g} V/V, "
                         f"where R is everything at its output and {under} what signals see below it.")
    return found
