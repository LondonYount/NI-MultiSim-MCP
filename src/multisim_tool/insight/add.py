# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Parts a designer would add when no change of values reaches the target. Only used when the user allows it."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..design.draft import Check
from ..design.sums import engineering, standard
from ..netlist import Circuit, Part
from .explain import CAPACITORS
from .stages import SHORT, Stage, View

FOLLOWER_AMPS = 2e-3
SPARE = 1.25
LARGEST_AMPS = 0.05
LIGHT = 8  # The gain stage carries this many times the base current of a follower.
CONTROL = {"Q": 1, "M": 1}  # Place of base or gate among the nodes.
OPEN_LOAD = 1e6


@dataclass(frozen=True)
class Added:
    circuit: Circuit
    parts: tuple[str, ...]
    why: str


def bypass_values(view: View, check: Check) -> tuple[Stage, str, float, float] | None:
    """The stage, its resistor to the rail, and the resistor and capacitor to put beside that one."""
    for s in view.stages:
        if check.what != "gain" or s.role not in ("common emitter", "common source"):
            continue
        resistor = next((p for p in view.at(s.bottom) if p.kind == "resistor" and any(view.is_rail(n) for n in p.nets.values())), None)
        wanted = s.gain * check.target / max(view.measured.get("v_per_v", 0), 1e-9)
        below = s.load / wanted - s.small  # What signals should see under the transistor.
        if resistor and SHORT < below < s.tail and s.tail > 0.8 * s.tail_dc:
            signal = 1 / (1 / below - 1 / s.tail)
            return s, resistor.name, standard(signal), standard(10 / (2 * math.pi * view.hertz * (signal + s.small)), "E6", True)
    return None


def additions(circuit: Circuit, view: View, check: Check) -> Iterator[Added]:
    """Each one is a complete circuit that still has to prove itself in simulation."""
    if found := _bypass(circuit, view, check):
        yield found
    if check.what in ("gain", "output_ohm") and (found := _follower(circuit, view, check)):
        yield found


def _bypass(circuit: Circuit, view: View, check: Check) -> Added | None:
    found = bypass_values(view, check)
    if found is None:
        return None
    stage, resistor, ohms, farads = found
    bottom = circuit.part(stage.name).nodes[2]
    rail = _other(circuit.part(resistor), bottom)
    series, shunt, middle = _free(circuit, "RG"), _free(circuit, "CG"), _free_net(circuit, "bypass")
    parts = (Part(series, (bottom, middle), f"{ohms:.6g}"), Part(shunt, (middle, rail), f"{farads:.6g}"))
    return Added(_with(circuit, *parts), (series, shunt),
                 f"{series} and {shunt} lie beside {resistor}. Only signals pass {shunt}, so the gain of {stage.name} rises and its bias stays as it is.")


def _follower(circuit: Circuit, view: View, check: Check) -> Added | None:
    """Between the last gain stage and whatever hangs at its output."""
    s = next((s for s in reversed(view.stages) if s.role in ("common emitter", "common source")), None)
    if s is None or view.path is None or circuit.part(s.name).kind not in CONTROL:
        return None
    old = circuit.part(s.name)
    top, bottom = old.nodes[0], old.nodes[2]
    feeding = next((p for p in view.at(s.top) if p.kind == "resistor" and any(view.is_rail(n) for n in p.nets.values())), None)
    holding = next((p for p in view.at(s.bottom) if p.kind == "resistor" and any(view.is_rail(n) for n in p.nets.values())), None)
    leaving = [p for p in view.at(s.top) if p.kind in CAPACITORS and view.path.end in p.nets.values()]
    if feeding is None or holding is None or len(leaving) != 1:
        return None
    # The follower loses about as much voltage as the stage has between its control pin and its bottom.
    transistor = view.study.summary["transistors"].get(s.name, {})
    lost = abs(transistor.get("vbe") or transistor.get("vgs") or 0.0)
    rest = s.volts + s.amps * _ohms(view, holding.name) - lost
    swing = view.amplitude * (check.target if check.what == "gain" else view.measured.get("v_per_v", 1.0))
    load = float(view.parts[view.path.load].values["resistance"]) if view.path.load else OPEN_LOAD
    if rest <= SPARE * swing:
        return None
    most = load * (rest / (SPARE * swing) - 1) if swing else math.inf
    ohms = standard(min(rest / FOLLOWER_AMPS, 0.8 * most))
    amps = rest / ohms
    if amps > LARGEST_AMPS or (s.base_amps and amps * s.base_amps / s.amps > s.amps / LIGHT):
        return None
    name, resistor, net = _free(circuit, old.kind + "F"), _free(circuit, "RF"), _free_net(circuit, "follow")
    nodes = [_other(circuit.part(feeding.name), top), top, net, *old.nodes[3:]]
    if len(nodes) > 3 and old.nodes[3] == bottom:
        nodes[3] = net
    coupling = circuit.part(leaving[0].name)
    moved = replace(coupling, nodes=tuple(net if node == top else node for node in coupling.nodes))
    changed = replace(circuit, parts=tuple(moved if part is coupling else part for part in circuit.parts))
    return Added(
        _with(changed, replace(old, name=name, nodes=tuple(nodes)), Part(resistor, (net, _other(circuit.part(holding.name), bottom)), f"{ohms:.6g}")),
        (name, resistor),
        f"{name} is a follower with {resistor}, between {s.name} and {coupling.name}. It drives the load with about {engineering(amps, 'A')}, "
        f"so {s.name} no longer feels it and the output resistance is low.")


def _ohms(view: View, name: str) -> float:
    return float(view.parts[name].values["resistance"])


def _other(part: Part, node: str) -> str:
    return next(n for n in part.nodes if n != node)


def _with(circuit: Circuit, *parts: Part) -> Circuit:
    return replace(circuit, parts=(*circuit.parts, *parts))


def _free(circuit: Circuit, name: str) -> str:
    return _unused(name, {part.name.lower() for part in circuit.parts})


def _free_net(circuit: Circuit, name: str) -> str:
    return _unused(name, {node.lower() for node in circuit.nodes})


def _unused(name: str, taken: set[str]) -> str:
    number, found = 1, name
    while found.lower() in taken:
        number += 1
        found = f"{name}{number}"
    return found


def add_and_tune(circuit: Circuit, view: View, checks: Sequence[Check], failed: Sequence[Check],
                 look_at: Callable[[Circuit], View], tune_it: Callable[[Circuit, View], Any]) -> tuple[Added, Any] | None:
    """The first addition, or two of them, with which every target is met."""
    first = [found for check in failed for found in additions(circuit, view, check)]
    for one in first:
        done = tune_it(one.circuit, look_at(one.circuit))
        if done.is_met:
            return one, done
    for one in first:
        if len(first) > 1 and one.parts[0][0] not in CONTROL:
            continue  # Two at once: the follower goes in first.
        seen = look_at(one.circuit)
        for check in checks:
            for two in additions(one.circuit, seen, check):
                done = tune_it(two.circuit, look_at(two.circuit))
                if done.is_met:
                    return Added(two.circuit, one.parts + two.parts, f"{one.why} {two.why}"), done
    return None


__all__ = ["Added", "add_and_tune", "additions", "bypass_values"]
