# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""The digital side of a circuit: its gates, and the transistors, comparators and filters that work with their levels.

A transistor behind a gate is a switch. It is meant to be fully on or off, so nothing that is said about amplifiers fits it.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from ..draw.request import GROUND, Wanted, is_open, logic_pins
from ..parts.logic import LOOKERS, is_logic
from ..study.logic import has_logic, high_level
from .network import Network

if TYPE_CHECKING:
    from .stages import Stage, View

LINEAR = {"active", "saturation"}  # Where a transistor amplifies.
FULLY_ON = 0.5  # Volts left across a switch, or
SHARE = 0.05  # this share of what it switches.
_DIODES = {"diode", "led", "zener"}
_CAPACITORS = ("capacitor", "polarized capacitor")


@dataclass(frozen=True)
class LowPass:
    """One resistor and one capacitor behind a gate."""

    start: str
    out: str
    resistor: str
    capacitor: str
    ohms: float  # With everything else that hangs there.
    farads: float

    @property
    def tau(self) -> float:
        return self.ohms * self.farads

    @property
    def hertz(self) -> float:
        return 1 / (2 * math.pi * self.tau)


@dataclass(frozen=True)
class Digital:
    high: float  # Volts of a high level.
    owners: Mapping[str, str]  # Net -> the logic part that sets it.
    readers: frozenset[str]  # Nets that logic parts read.
    switches: tuple[Stage, ...] = ()
    comparators: tuple[str, ...] = ()
    low_pass: LowPass | None = None
    nets: frozenset[str] = frozenset()  # Everything that follows the levels, also behind resistors and switches.
    coupled: frozenset[str] = frozenset()  # The same, and what is behind capacitors.
    numbers: Mapping[str, float | None] = field(default_factory=dict)  # What targets may ask for.


def with_digital(view: View) -> View:
    """The same view, with the parts that only switch taken out of the amplifier. Other circuits stay as they are."""
    parts = list(view.parts.values())
    if not has_logic(parts):
        return view
    owners = {part.nets[pin]: part.name for part in parts if is_logic(part.kind) for pin in logic_pins(part)[1] if not is_open(part.nets[pin])}
    readers = frozenset(part.nets[pin] for part in parts if is_logic(part.kind) for pin in logic_pins(part)[0] if not is_open(part.nets[pin]))
    nets, behind = _followed(view, owners)
    into = {name for net in readers for name in _resistor_neighbours(view, net)}
    switches = tuple(s for s in view.stages if s.role == "bias" and s.name in behind or s.name in into and s.region not in LINEAR)
    comparators = tuple(p.name for p in parts if p.kind.startswith("op-amp") and p.name in into and _has_no_loop(view, p))
    low_pass = _low_pass(view, owners)
    digital = Digital(high_level(view.study.circuit), owners, readers, switches, comparators, low_pass, frozenset(nets), frozenset(_followed(view, owners, _CAPACITORS)[0]))
    digital = replace(digital, numbers=_numbers(view, digital))
    view = replace(view, stages=tuple(s for s in view.stages if s not in switches), digital=digital)
    ends = {net for name in (*comparators, *(s.name for s in switches)) for net in view.parts[name].nets.values()}
    return _without_path(view) if view.path and view.path.end in ends | owners.keys() else view


def _without_path(view: View) -> View:
    """The signal ends as a level, so its gain means nothing."""
    study = replace(view.study, summary={**view.study.summary, "gain": {}}, roles=replace(view.study.roles, paths=()))
    return replace(view, study=study, path=None, signal={})


def _followed(view: View, starts: Iterable[str], also: Sequence[str] = ()) -> tuple[list[str], set[str]]:
    """Nets that follow the gates through resistors, diodes and transistors, and those transistors."""
    nets, behind = list(starts), set()

    def go(net: str) -> None:
        if net not in nets and not view.is_rail(net) and not is_open(net):
            nets.append(net)

    for net in nets:  # Grows while we go through it.
        for part in view.at(net):
            if part.kind == "resistor" or part.kind in _DIODES or part.kind in also:
                for far in part.nets.values():
                    go(far)
            elif net in (part.nets.get("B"), part.nets.get("G")):
                behind.add(part.name)
                for pin in ("C", "E", "D", "S"):
                    go(part.nets.get(pin, GROUND))
    return nets, behind


def _resistor_neighbours(view: View, net: str) -> set[str]:
    """Transistors and op-amps whose output reaches a net directly or through one resistor."""
    near = {net, *(far for part in view.at(net) if part.kind == "resistor" for far in part.nets.values() if not view.is_rail(far))}
    return {part.name for part in view.parts.values() for pin in ("C", "D", "E", "S", "OUT") if not is_logic(part.kind) and part.nets.get(pin) in near}


def _has_no_loop(view: View, part: Wanted) -> bool:
    """No feedback, or feedback to the plus input, which gives a comparator two thresholds."""
    if not {"IN+", "IN-", "OUT"} <= part.nets.keys():
        return False
    minus, plus = Network(list(view.parts.values()), view.network.devices, 0.0).fed_back(part.name)
    return minus < 1e-6 or plus > minus


# A resistor and a capacitor


def _low_pass(view: View, owners: Mapping[str, str]) -> LowPass | None:
    """Only a plain one: with more parts the formula would not hold."""
    found = [each for part in view.parts.values() if part.kind == "resistor" for start, out in (tuple(part.nets.values()), tuple(part.nets.values())[::-1])
             if start in owners and out not in owners and not view.is_rail(out) and (each := _filter_at(view, part, start, out, owners))]
    return found[0] if len(found) == 1 else None


def _filter_at(view: View, resistor: Wanted, start: str, out: str, owners: Mapping[str, str]) -> LowPass | None:
    around = [part for part in view.at(out) if part is not resistor]
    capacitors = [part for part in around if part.kind in _CAPACITORS]
    others = [part for part in around if part not in capacitors]
    is_plain = all(is_logic(p.kind) or p.kind in LOOKERS or p.kind.startswith("op-amp") or p.kind == "resistor" and all(n == out or view.is_rail(n) for n in p.nets.values())
                   for p in others)
    if len(capacitors) != 1 or not is_plain or not all(net == out or view.is_rail(net) for net in capacitors[0].nets.values()):
        return None
    held = [Wanted(f"{net}#", "dc voltage", {"1": net, "2": GROUND}) for net in owners]
    ohms = abs(Network([*view.parts.values(), *held], view.network.devices, 0.0).impedance(out, (capacitors[0].name,)))
    return LowPass(start, out, resistor.name, capacitors[0].name, ohms, float(capacitors[0].values["capacitance"]))


def _numbers(view: View, digital: Digital) -> dict[str, float | None]:
    volts = view.study.summary["dc_volts"]
    found: dict[str, float | None] = {} if _has_loads(view) else {"supply_power_w": None}
    found |= {f"voltage:{net}": volts[net] for net in view.study.roles.outputs if net in volts}
    if digital.switches and all(s.region in ("saturated", "triode") for s in digital.switches):
        found["fully_on"] = 1.0
    elif digital.switches:
        found["fully_on"] = 0.0
    if digital.low_pass:
        found["high_3db_hz"] = digital.low_pass.hertz
        if wave := view.study.summary.get("waveforms", {}).get(digital.low_pass.out):
            found |= {"ripple_v": wave["highest"] - wave["lowest"], "output_mean_v": wave.get("mean")}
    return found


# Switches


def left_across(view: View, s: Stage) -> tuple[float, float]:
    """The least and the most voltage across a switch while the inputs move. Without a moving input, that at rest."""
    moving = view.study.results.get("transient")
    if moving is None:
        return s.volts, s.volts

    def trace(net: str) -> Sequence[float]:
        return [0.0] * len(moving.points) if net == GROUND else moving[f"V({net})"]

    try:
        across = [abs(top - bottom) for top, bottom in zip(trace(s.top), trace(s.bottom))]
    except KeyError:
        return s.volts, s.volts
    return min(across), max(across)


def is_follower(view: View, s: Stage) -> bool:
    """Its output is the emitter or source, or a resistor there sets its current. Both are meant to stay active."""
    return view.is_rail(s.top) or not view.is_rail(s.bottom)


def is_weak(view: View, s: Stage) -> bool:
    least, most = left_across(view, s)
    never_on = s.region == "off" and least == most
    return not is_follower(view, s) and not never_on and least > max(FULLY_ON, SHARE * most)


# Targets


def misfit(view: View, what: str) -> str:
    """Why a target makes no sense in a logic circuit. Empty when it does."""
    its = view.digital
    if its is None:
        return ""
    kind, _, item = what.partition(":")
    if kind == "voltage":
        return _fixed_level(view, item)
    if kind == "current" or view.path:
        return ""
    if what == "supply_power_w":
        return "" if _has_loads(view) else "The gates of the simulator are ideal and take no supply current, so there is no supply power to set. The data sheet tells it."
    if its.low_pass and what in ("high_3db_hz", "ripple_v", "output_mean_v"):
        return "" if its.numbers.get(what) is not None else "Ripple and average need an input that repeats. Put a clock or pulse source there."
    more = f" The low-pass of {its.low_pass.resistor} and {its.low_pass.capacitor} can be tuned with high_cutoff or ripple." if its.low_pass else ""
    return ("This target does not fit a logic circuit. Its signals are either low or high, so there is no gain, band, resistance or distortion to set. "
            f"What can be set are currents, such as current:<part>, and part values.{more}")


def _has_loads(view: View) -> bool:
    """Whether a supply feeds anything but gates. Those are ideal here and take no current."""
    return any(not is_logic(part.kind) and part.kind not in LOOKERS and part.kind != "dc voltage" and any(net in view.study.roles.supplies for net in part.nets.values())
               for part in view.parts.values())


def _fixed_level(view: View, item: str) -> str:
    its, net = view.digital, item.lower()
    if owner := next((owner for name, owner in its.owners.items() if name.lower() == net), ""):
        return f"{item} is the output of {owner}. It is either 0 V or about {its.high:g} V, and no part value sets a level between."
    if s := next((s for s in its.switches if net in (s.top.lower(), s.bottom.lower())), None):
        return f"{s.name} switches {item} between two levels. To hold a level between them needs an analog stage or a voltage divider."
    if its.low_pass and its.low_pass.out.lower() == net:
        return (f"At rest {item} has the level of {its.low_pass.start}, 0 V or about {its.high:g} V, whatever {its.low_pass.resistor} and {its.low_pass.capacitor} are. "
                "While the input runs, the share of the time that it is high sets the average.")
    return ""


def digital_moves(view: View, what: str) -> list[tuple[tuple[str, ...], str, str]]:
    """Parts, why these, and what it costs."""
    its = view.digital
    if its is None:
        return []
    if its.low_pass and what in ("high_3db_hz", "ripple_v"):
        why = f"{its.low_pass.resistor} and {its.low_pass.capacitor} set the corner: 1/(2*pi*R*C). A lower corner also means less ripple."
        return [((its.low_pass.capacitor,), why, "A lower corner smooths more, but the output then follows its input more slowly."),
                ((its.low_pass.resistor,), why, "A smaller resistor takes more current from the gate.")]
    kind, _, item = what.partition(":")
    part = next((p for p in view.parts.values() if p.name.lower() == item.lower()), None)
    if kind != "current" or part is None or not set(part.nets.values()) & its.nets:
        return []
    if s := next((s for s in its.switches if s.name == part.name), None):
        ends = (s.top, s.bottom)
        return [((r.name,), f"While {s.name} is fully on, {r.name} alone sets its current: supply voltage / resistance.", "")
                for net in ends if not view.is_rail(net) for r in view.at(net) if r.kind == "resistor"]
    if part.kind == "resistor":
        return [((part.name,), f"The level in front of {part.name} is fixed, so its own resistance sets its current.", "")]
    return [((r.name,), f"{r.name} is in series with {part.name} and takes the rest of the voltage, so it sets the current.", "")
            for net in part.nets.values() if not view.is_rail(net) for r in view.at(net) if r.kind == "resistor"]


__all__ = ["Digital", "LowPass", "digital_moves", "is_follower", "is_weak", "left_across", "misfit", "with_digital"]
