# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Find out what each net does: input, output, supply, or a pin of some device.

The same circuit always gets the same names. Names somebody chose are kept.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from ..draw.request import GROUND, Wanted, is_open, logic_pins
from ..netlist import Circuit
from ..parts.logic import CLOCK, is_logic, is_supply_name

CONTROL = {"B", "G", "IN+", "IN-"}
UPPER, LOWER = {"C", "D"}, {"E", "S"}
WORDS = {"OUT": "out", "C": "collector", "D": "drain", "E": "emitter", "S": "source", "B": "base", "G": "gate",
         "IN+": "plus", "IN-": "minus", "K": "cathode", "A": "anode"}  # The first match names the net.
PASSIVE = {"resistor", "capacitor", "polarized capacitor", "inductor"}
NAMED_OUTPUT = re.compile(r"v?_?o(ut(put)?)?", re.I)
SEVERAL_WAYS = {"transformer", "bridge rectifier"}
SIGNALS = ("ac ", "pulse ", "clock ", "piecewise ")
_LOGIC_PIN = "logic "  # In front of the names of its pins.


@dataclass(frozen=True)
class SignalPath:
    """The way of one signal. `load` is the resistor behind an output capacitor."""

    source: str  # The name of the source.
    start: str
    end: str
    load: str = ""


@dataclass(frozen=True)
class Roles:
    names: Mapping[str, str]  # Net in the netlist -> name by role.
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    supplies: Mapping[str, float]
    paths: tuple[SignalPath, ...]
    has_amplifier: bool
    notes: tuple[str, ...] = ()


def _with_plain_pins(part: Wanted) -> Wanted:
    """The pin C of a gate is not the collector of a transistor."""
    return replace(part, nets={f"{_LOGIC_PIN}{pin}": net for pin, net in part.nets.items()})


class _Parts:
    def __init__(self, parts: Sequence[Wanted]) -> None:
        self.logic = [part for part in parts if is_logic(part.kind)]
        parts = [_with_plain_pins(part) if is_logic(part.kind) else part for part in parts]
        self.parts = {part.name: part for part in parts}
        self.pins: dict[str, list[tuple[str, str]]] = {}  # Net -> (part, pin).
        for part in sorted(parts, key=lambda part: part.name.lower()):
            for pin, net in part.nets.items():
                if not is_open(net):
                    self.pins.setdefault(net, []).append((part.name, pin))
        self.supplies = self._supplies()
        self.sources = {
            part.name: net for part in sorted(parts, key=lambda part: part.name.lower())
            if part.kind.startswith(SIGNALS) and part.kind.endswith("voltage") and (net := self._live_end(part))
        }

    def logic_outputs(self) -> list[str]:
        """What the gates give to something else than gates."""
        used = {part.nets[pin] for part in self.logic for pin in logic_pins(part)[0]}
        given = [part.nets[pin] for part in self.logic if part.kind != CLOCK for pin in logic_pins(part)[1]]
        return [net for net in dict.fromkeys(given) if net not in used and not is_open(net)]

    def powers(self, net: str) -> bool:
        """Next to an op-amp with supply pins, only what feeds those pins is a supply. The rest are DC inputs."""
        has_pins = any(pin.startswith("VS") for pins in self.pins.values() for _, pin in pins)
        return not has_pins or any(pin.startswith("VS") for _, pin in self.pins[net])

    def is_active(self, name: str) -> bool:
        return bool(CONTROL & self.parts[name].nets.keys())

    def is_quiet(self, net: str) -> bool:
        return net == GROUND or net in self.supplies or is_open(net)

    def far_end(self, name: str, net: str) -> str | None:
        ends = list(self.parts[name].nets.values())
        return next((end for end in ends if end != net), None) if len(ends) == 2 else None

    def onward(self, name: str, net: str) -> list[str]:
        """Where a signal goes from one pin of a part without a control pin. A transformer passes it to its other winding."""
        part = self.parts[name]
        if is_logic(part.kind):
            return []  # A gate gives a level of its own.
        if part.kind in SEVERAL_WAYS:
            return [far for far in dict.fromkeys(part.nets.values()) if far != net]
        far = self.far_end(name, net)
        return [far] if far else []

    @staticmethod
    def _live_end(part: Wanted) -> str | None:
        return next((net for net in part.nets.values() if net != GROUND), None)

    def _supplies(self) -> dict[str, float]:
        found: dict[str, float] = {}
        for name, part in self.parts.items():
            net = self._live_end(part)
            if part.kind != "dc voltage" or net is None or net not in self.pins or GROUND not in part.nets.values():
                continue
            others = [pin for other, pin in self.pins.get(net, ()) if other != name]
            if others and all(pin in CONTROL for pin in others):
                continue  # A bias voltage on an input, not a supply.
            is_input = self._only_dc_inputs() if net.isdigit() else not is_supply_name(net)
            if others and all(pin.startswith(_LOGIC_PIN) for pin in others) and is_input:
                continue  # An input of the logic.
            level = float(part.values.get("voltage", 0.0))
            found.setdefault(net, level if part.nets.get("1") == net else -level)
        return found

    def _only_dc_inputs(self) -> bool:
        """Numbered nets say nothing. DC sources are the inputs of the gates if nothing else could be: no switch, clock or signal."""
        return not any(part.kind == CLOCK or "switch" in part.kind or part.kind.startswith(SIGNALS) for part in self.parts.values())

    def is_comparator_output(self, net: str) -> bool:
        """An op-amp without feedback to its minus input, with a gate behind it."""
        if not any(pin.startswith(_LOGIC_PIN) for _, pin in self.pins.get(net, ())):
            return False
        return any(pin == "OUT" and self.parts[name].nets.get("IN-") not in self._through_passives(net) for name, pin in self.pins[net])

    def _through_passives(self, start: str) -> set[str]:
        seen, queue = {start}, [start]
        while queue:
            net = queue.pop()
            for name, _ in self.pins.get(net, ()):
                far = self.far_end(name, net) if self.parts[name].kind in PASSIVE else None
                if far and far not in seen and not self.is_quiet(far):
                    seen.add(far)
                    queue.append(far)
        return seen

    def reach(self, start: str) -> list[str]:
        """Nets a signal gets to through passive parts, until another device takes over."""
        seen, queue = [start], deque([start])
        while queue:
            net = queue.popleft()
            if net != start and any(self.is_active(name) for name, _ in self.pins[net]):
                continue
            for name, _ in self.pins[net]:
                far = self.far_end(name, net) if self.parts[name].kind in PASSIVE else None
                if far and far not in seen and not self.is_quiet(far):
                    seen.append(far)
                    queue.append(far)
        return seen

    def drives(self, name: str) -> list[str]:
        """Devices this one passes its signal to."""
        found = []
        for pin, net in self.parts[name].nets.items():
            if pin not in {"OUT", *UPPER, *LOWER} or self.is_quiet(net):
                continue
            found += [other for place in self.reach(net) for other, its in self.pins[place] if other != name and its in CONTROL]
            if pin in UPPER:
                found += [other for other, its in self.pins[net] if other != name and its in LOWER]
        return sorted(set(found))

    def output_of(self, name: str) -> str | None:
        nets = self.parts[name].nets
        for group in ({"OUT"}, UPPER, LOWER):
            found = next((nets[pin] for pin in sorted(group & nets.keys()) if not self.is_quiet(nets[pin])), None)
            if found:
                return found
        return None

    def past_capacitor(self, net: str) -> tuple[str, str]:
        """The load side of an output capacitor and the load, if there are any."""
        for name, _ in self.pins[net]:
            far = self.far_end(name, net) if "capacitor" in self.parts[name].kind else None
            if not far or self.is_quiet(far) or far in self.sources.values():
                continue
            if any(self.is_active(other) for other, _ in self.pins[far]):
                continue
            loads = [n for n, _ in self.pins[far] if self.parts[n].kind == "resistor" and self.far_end(n, far) == GROUND]
            if loads:
                return far, loads[0] if len(loads) == 1 else ""
        return self._open_end(net) or net, ""

    def _open_end(self, net: str) -> str | None:
        """A net where nothing but parts from the output end. Without a load at the output itself, somebody looks there."""
        if any(far and self.is_quiet(far) for far in (self.far_end(name, net) for name, _ in self.pins[net])):
            return None
        fars = {far for name, _ in self.pins[net] if self.parts[name].kind in PASSIVE and (far := self.far_end(name, net))}
        ends = [far for far in fars if all(self.parts[name].kind in PASSIVE and self.far_end(name, far) == net for name, _ in self.pins[far])]
        return ends[0] if len(ends) == 1 else None


def _chain(circuit: _Parts, start: str) -> list[str]:
    """Devices the signal passes through, nearest first."""
    first = [name for net in circuit.reach(start) for name, pin in circuit.pins[net]
             if circuit.is_active(name) and pin in CONTROL | LOWER]
    order = list(dict.fromkeys(first))
    for name in order:  # Grows while we go through it.
        order += [other for other in circuit.drives(name) if other not in order]
    return order


def _paths(circuit: _Parts) -> list[SignalPath]:
    found: list[SignalPath] = []
    for source, start in circuit.sources.items():
        chain = _chain(circuit, start)
        if not chain:
            found += [SignalPath(source, start, net) for net in _passive_output(circuit, start)]
            continue
        last = [name for name in chain if not circuit.drives(name)] or chain[-1:]
        ends = [circuit.past_capacitor(net) for name in last if (net := circuit.output_of(name))]
        found += [SignalPath(source, start, net, load) for net, load in dict.fromkeys(ends) if not circuit.is_quiet(net)]
    return found


def _behind_gates(circuit: _Parts) -> list[str]:
    """Where the signals of the gates end up: at the gate itself, or behind the analog parts it drives."""
    given = circuit.logic_outputs()
    found = [end for net in given for end in _analog_ends(circuit, net) or [net]]
    named = [net for net in circuit.pins if NAMED_OUTPUT.fullmatch(net)]
    if len(named) == 1 and named[0] not in found:
        found = [named[0] if net not in given else net for net in found]
    return list(dict.fromkeys(found))


def _analog_ends(circuit: _Parts, start: str) -> list[str]:
    if chain := _chain(circuit, start):
        last = [name for name in chain if not circuit.drives(name)] or chain[-1:]
        ends = [circuit.past_capacitor(net)[0] for name in last if (net := circuit.output_of(name))]
    else:
        ends = _passive_output(circuit, start)
    return [net for net in dict.fromkeys(ends) if not circuit.is_quiet(net) and not any(
        pin.startswith(_LOGIC_PIN) or circuit.parts[name].kind == "led" for name, pin in circuit.pins[net])]


def _to_named_output(circuit: _Parts, paths: list[SignalPath]) -> list[SignalPath]:
    """Somebody who names a net "out" means it."""
    named = [net for net in circuit.pins if NAMED_OUTPUT.fullmatch(net)]
    if len(named) != 1 or not paths or any(path.end == named[0] for path in paths):
        return paths
    first = {path.source: path for path in reversed(paths)}
    return [replace(path, end=named[0], load="") for path in reversed(first.values())]


def _passive_output(circuit: _Parts, start: str) -> list[str]:
    """Without transistors or op-amps: the net furthest from the source that has a part to ground."""
    seen, inputs = [start], {net for name in circuit.sources for net in circuit.parts[name].nets.values()}
    for net in seen:
        for name, _ in circuit.pins[net]:
            seen += [far for far in circuit.onward(name, net) if far not in seen and far not in inputs and not circuit.is_quiet(far)]
    loaded = [net for net in seen[1:] if any(circuit.far_end(name, net) == GROUND for name, _ in circuit.pins[net])]
    return loaded[-1:] or seen[1:][-1:]


def find_roles(parts: Sequence[Wanted]) -> Roles:
    circuit = _Parts(parts)
    paths = _to_named_output(circuit, _paths(circuit))
    if circuit.logic and not any(circuit.is_active(name) for name in circuit.parts):
        paths = []  # A gate has no gain.
    paths = [path for path in paths if not circuit.is_comparator_output(path.end)]  # Nor has a comparator that sets a gate.
    outputs = list(dict.fromkeys([*(path.end for path in paths), *_behind_gates(circuit)]))
    names = _names(circuit, outputs)
    notes = []
    if circuit.sources and not outputs:
        notes.append("No output was recognized. Name the net to look at.")
    if len(outputs) > max(len(circuit.sources), 1) and not circuit.logic:
        notes.append(f"Several outputs are possible: {', '.join(names[net] for net in outputs)}.")
    return Roles(
        names, tuple(dict.fromkeys(names[net] for net in circuit.sources.values())), tuple(names[net] for net in outputs),
        {names[net]: level for net, level in circuit.supplies.items() if level and circuit.powers(net)},
        tuple(replace(path, start=names[path.start], end=names[path.end]) for path in paths),
        any(circuit.is_active(name) for name in circuit.parts), tuple(notes),
    )


def _names(circuit: _Parts, outputs: Sequence[str]) -> dict[str, str]:
    chosen = {net: net for net in circuit.pins if not net.isdigit() or net == GROUND}
    owners = {net: name for name, net in circuit.sources.items()}
    groups = [
        ("VCC", {n: _supply(circuit, n) for n, v in circuit.supplies.items() if v > 0 and circuit.powers(n)}),
        ("VEE", {n: _supply(circuit, n) for n, v in circuit.supplies.items() if v < 0 and circuit.powers(n)}),
        ("in", owners), ("out", {net: _by_pin(circuit, net) for net in outputs}),
    ]
    for word, nets in groups:
        for net, owner in nets.items():
            chosen.setdefault(net, word if len(nets) == 1 else f"{word}_{owner}")
    names: dict[str, str] = {}
    taken: set[str] = set()
    # Names somebody chose come first, so a clash never changes them.
    for net in sorted(circuit.pins, key=lambda n: (n.isdigit() and n != GROUND, n not in chosen, len(n), n)):
        wanted = chosen.get(net) or _by_pin(circuit, net)
        name = next(n for i in range(1, len(circuit.pins) + 2) if (n := wanted if i == 1 else f"{wanted}_{i}").lower() not in taken)
        taken.add(name.lower())
        names[net] = name
    return names


def _supply(circuit: _Parts, net: str) -> str:
    return next(name for name, _ in circuit.pins[net] if circuit.parts[name].kind == "dc voltage")


def _by_pin(circuit: _Parts, net: str) -> str:
    """After the device pin that sets the net, or after the parts it joins."""
    pins = circuit.pins[net]
    for part in circuit.logic:
        if pin := next((pin for pin in logic_pins(part)[1] if part.nets[pin] == net), ""):
            return _plain(f"{part.name}_{pin.replace('~', 'not')}")
    for pin, word in WORDS.items():
        if owner := next((name for name, its in pins if its == pin), None):
            return _plain(f"{owner}_{word}")
    return _plain("_".join(dict.fromkeys(name for name, _ in pins[:2])))


def _plain(name: str) -> str:
    return re.sub(r"\W", "_", name)


def renamed(circuit: Circuit, names: Mapping[str, str]) -> Circuit:
    """The same netlist with other net names."""
    def in_text(text: str) -> str:
        return re.sub(r"(\bv\()([^()]+)", lambda m: m[1] + ",".join(names.get(n.strip(), n.strip()) for n in m[2].split(",")),
                      text, flags=re.I)

    parts = tuple(replace(part, nodes=tuple(names.get(node, node) for node in part.nodes),
                          value=in_text(part.value)) for part in circuit.parts)
    return replace(circuit, parts=parts, settings=tuple(map(in_text, circuit.settings)))


def source_frequencies(parts: Iterable[Wanted]) -> list[float]:
    found = set()
    for part in parts:
        if (part.kind.startswith(("ac ", "clock ")) or part.kind == CLOCK) and part.values.get("amplitude", 1):
            found.add(float(part.values.get("frequency", 0) or 0))
        elif part.kind.startswith("pulse ") and part.values.get("period"):
            found.add(1 / float(part.values["period"]))
    return sorted(found - {0.0})
