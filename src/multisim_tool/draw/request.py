# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""What to draw: parts with their values and the net at each pin."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from ..netlist import Circuit, Part, read_number, with_least_resistance
from ..parts.kinds import FAMILIES, KINDS, OPAMP_MODELS, REAL_PARTS
from ..parts.logic import CHIP, CLOCK, LOOKERS, POWER_PINS, gate_name, guessed_outputs, is_basic_name, is_logic, kind_of_basic
from ..parts.settings import read_block
from ..parts.values import SIZES

GROUND = "0"


class RequestError(ValueError):
    """The circuit cannot be drawn as asked."""


@dataclass(frozen=True)
class Wanted:
    """One part. `nets` gives the net at each pin of the symbol."""

    name: str
    kind: str
    nets: Mapping[str, str]
    number: str = ""
    values: Mapping[str, object] = field(default_factory=dict)
    model: tuple[str, Mapping[str, float | str]] | None = None  # A name and its parameters.
    source: tuple[str, str] | None = None  # A name and its complete model text.
    outputs: tuple[str, ...] = ()  # Of a logic part, the pins that give its result.


_SIMPLE = {"R": ("resistor", "resistance"), "C": ("capacitor", "capacitance"), "L": ("inductor", "inductance")}
_OPAMP_PINS = ("IN+", "IN-", "OUT")
# Part numbers worth looking up. An unknown one makes Multisim close.
_REAL = re.compile(r"(1N|2N|2SC|BC|BD|BF|IRF|MPS|TIP)\d+\w*", re.I)
_SWITCH_OHMS = re.compile(r"\b(ron|roff)\s*=\s*([\d.]+(?:e[+-]?\d+)?)", re.I)
_MODEL = re.compile(r"\.model\s+(\S+)\s+(\w+)\s*(.*)", re.I | re.S)


def logic_pins(part: Wanted) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Inputs and outputs of a logic part."""
    pins = tuple(pin for pin in part.nets if pin.upper() not in POWER_PINS)
    outputs = pins if part.kind == CLOCK else tuple(pin for pin in part.outputs or guessed_outputs(pins) if pin in pins)
    return tuple(pin for pin in pins if pin not in outputs), outputs


def is_open(net: str) -> bool:
    """Exported netlists name an unconnected pin like `u1_open_vs+`."""
    return "_open_" in net


def from_netlist(circuit: Circuit) -> list[Wanted]:
    models = {model.name.lower(): model.text for model in circuit.models}
    sensors = _sensors(circuit)
    used = {part.name.lower() for part in sensors.values()}
    return [_current_controlled(part, sensors[part.name]) if part.name in sensors else _wanted(part, models, circuit)
            for part in circuit.parts if part.name.lower() not in used]


def sheet_parts(circuit: Circuit) -> list[Wanted]:
    """The same with the names of the sheet, for drawing it again. Measurements use the names of the netlist."""
    check_shapes(circuit)
    return [replace(part, name=circuit.on_sheet(part.name)) for part in from_netlist(circuit)]


def check_shapes(circuit: Circuit) -> None:
    """A source with a shape that has no symbol here would silently be drawn as another source."""
    for part in circuit.parts:
        if part.kind not in "VI":
            continue
        value = part.value.lower()
        if other := next((name for name in re.findall(r"([a-z]\w*)\s*\(", value) if name not in ("sin", "pulse", "pwl")), None):
            raise RequestError(f"{part.name} is a source with the shape {other.upper()}, which cannot be drawn yet. Simulating it works.")
        if its := re.findall(r"\b[a-z]\w*\s*=\s*\S+", re.sub(r"\{[^}]*\}", "", value)):
            raise RequestError(f"{part.name} is a source with {its[0]}, which cannot be drawn yet. Simulating it works.")


def _sensors(circuit: Circuit) -> dict[str, Part]:
    """F and H sources name a 0 V source that carries the current. On the sheet both are one symbol."""
    found: dict[str, Part] = {}
    for part in circuit.parts:
        if part.kind not in "FH":
            continue
        name = part.value.split()[0].lower()
        sensor = next((other for other in circuit.parts if other.name.lower() == name and other.kind == "V"), None)
        if sensor is None:
            raise RequestError(f"{part.name} follows the current of {name}, which is not a voltage source here.")
        if source_of(sensor)[1].get("voltage") != 0 or "(" in sensor.value:
            raise RequestError(f"{part.name} must follow the current of a 0 V source. {sensor.name} is a real source: "
                               "put a 0 V source in series with it and use that one.")
        if sensor in found.values():
            raise RequestError(f"Two sources follow the current of {sensor.name}. Give each its own 0 V source.")
        found[part.name] = sensor
    return found


def _current_controlled(part: Part, sensor: Part) -> Wanted:
    kind = "current-controlled voltage" if part.kind == "H" else "current-controlled current"
    nets = {"4": part.nodes[0], "3": part.nodes[1], "2": sensor.nodes[0], "1": sensor.nodes[1]}
    return Wanted(part.name, kind, nets, values={"gain": read_number(part.value.split()[1])})


def _plain_value(part: Part, models: Mapping[str, str]) -> float:
    """`1k`, or `1k rmodel` when the part has a model. `10 k` is a mistake, not 10 ohm."""
    first, *rest = part.value.split()
    return read_number(first if len(rest) == 1 and rest[0].lower() in models else part.value)


def _wanted(part: Part, models: Mapping[str, str], circuit: Circuit) -> Wanted:
    nodes, letter = part.nodes, part.kind
    if letter in _SIMPLE:
        kind, value = _SIMPLE[letter]
        return Wanted(part.name, kind, {"1": nodes[0], "2": nodes[1]}, values={value: _plain_value(part, models)})
    if letter in "VI":
        kind, values = source_of(part)
        return Wanted(part.name, kind, _source_pins(kind, nodes), values=values)
    if letter == "Q":
        return _with_model(part, {"npn": "npn", "pnp": "pnp"}, dict(zip("CBE", nodes)), models)
    if letter == "J":
        return _with_model(part, {"njf": "n-jfet", "pjf": "p-jfet"}, dict(zip("DGS", nodes)), models)
    if letter == "D":
        return _with_model(part, {"d": "diode"}, dict(zip("AK", nodes)), models)
    if letter == "M":
        own_body = nodes[3] != nodes[2]
        ending = " with body" if own_body else ""
        nets = dict(zip(("D", "G", "S", "SUB"), nodes if own_body else nodes[:3]))
        found = _with_model(part, {"nmos": f"nmos{ending}", "pmos": f"pmos{ending}"}, nets, models)
        given = {key.upper(): read_number(value) for key, value in part.parameters.items()}
        values = {name: given[key] for name, key in SIZES.items() if key in given}
        return replace(found, values=values)
    if letter in "EG":
        if expression := re.fullmatch(r"value\s*=\s*\{\s*(.*?)\s*\}", part.value, re.I):
            kind = "arbitrary voltage" if letter == "E" else "arbitrary current"
            return Wanted(part.name, kind, _source_pins(kind, nodes), values={"expression": expression[1]})
        if len(nodes) == 4 and _is_number(part.value):
            kind = "voltage-controlled voltage" if letter == "E" else "voltage-controlled current"
            return Wanted(part.name, kind, dict(zip("4321", nodes)), values={"gain": read_number(part.value)})
    if letter == "A":
        if found := re.search(r"\bzener\s*\((.*)\)", models.get(part.value.split()[0].lower(), ""), re.I):
            given = dict(re.findall(r"(\w+)=(\S+)", found[1]))
            values = {name: read_number(given[key]) for key, name in (("v_breakdown", "voltage"), ("i_breakdown", "current")) if key in given}
            return Wanted(_sheet_name(part), "zener", dict(zip("AK", nodes)), values=values)
    if letter == "B":
        found = re.fullmatch(r"([vi])\s*=\s*\{?\s*(.*?)\s*\}?", part.value, re.I)
        if found:
            kind = "arbitrary voltage" if found[1].lower() == "v" else "arbitrary current"
            return Wanted(part.name, kind, _source_pins(kind, nodes), values={"expression": found[2]})
    if letter == "X":
        return _block(part, circuit)
    raise RequestError(f"{part.name} cannot be drawn yet.")


def _source_pins(kind: str, nodes: tuple[str, ...]) -> dict[str, str]:
    # SPICE current flows from the first node through the source to the second.
    first, second = ("2", "1") if kind.endswith("current") else ("1", "2")
    return {first: nodes[0], second: nodes[1]}


def source_of(part: Part) -> tuple[str, dict[str, object]]:
    unit = "voltage" if part.kind == "V" else "current"
    text = part.value.lower()
    wave = re.search(r"(sin|pulse|pwl)\s*\(([^)]*)\)", text)
    plain = re.sub(r"(sin|pulse|pwl)\s*\([^)]*\)", " ", text)
    words = plain.split()
    values: dict[str, object] = {}
    if "ac" in words:
        numbers = [read_number(word) for word in words[words.index("ac") + 1:][:2] if _is_number(word)]
        values.update(zip(("ac", "ac_phase"), numbers or [1.0]))
    level = next((read_number(word) for word in words[: words.index("ac") if "ac" in words else None] if _is_number(word)), 0.0)
    if wave is None:
        return f"dc {unit}", {unit: level, **values}
    numbers = [_calculated(word) for word in re.findall(r"\{[^}]*\}|[^\s,]+", wave[2])]
    if wave[1] == "sin":
        names = ("offset", "amplitude", "frequency", "delay", "damping", "phase")
        return f"ac {unit}", {"ac": 0.0, **dict(zip(names, numbers)), **values}
    if wave[1] == "pulse":
        names = ("low", "high", "delay", "rise", "fall", "width", "period")
        return f"pulse {unit}", {**dict(zip(names, numbers)), **values}
    return f"piecewise {unit}", {"points": list(zip(numbers[::2], numbers[1::2]))}


def _calculated(word: str) -> float:
    """A number, or simple arithmetic on numbers in braces."""
    if not word.startswith("{"):
        return read_number(word)
    total = 0.0
    for sign, term in re.findall(r"([-+]?)((?:[^-+]|(?<=\de)[-+])+)", word.strip("{} "), re.I):
        result, action = 1.0, "*"
        for piece in re.findall(r"[*/]|[^*/\s]+", term):
            if piece in "*/":
                action = piece
            else:
                result = result * read_number(piece) if action == "*" else result / read_number(piece)
        total += -result if sign == "-" else result
    return total


def _is_number(word: str) -> bool:
    try:
        read_number(word)
    except ValueError:
        return False
    return True


def _with_model(part: Part, kinds: Mapping[str, str], nets: dict[str, str], models: Mapping[str, str]) -> Wanted:
    name = part.value.split()[0]
    if name.lower() not in models and (real := REAL_PARTS.get(name.upper())):
        if real not in kinds.values() and not (real == "zener" and "diode" in kinds.values()):
            raise RequestError(f"{part.name} cannot be a {name}: that is a {real}.")
        return Wanted(part.name, real, nets, name.upper())
    found = _MODEL.match(models.get(name.lower(), "").strip())
    kind = kinds.get(found[2].lower()) if found else None
    if found is None or kind is None:
        raise RequestError(f"{part.name}: the model '{name}' does not fit this part.")
    if kind == "diode" and "__zener__" in name.lower():
        kind = "zener"
    short = name.split("__")[0].upper()  # Multisim's own naming puts the part number first.
    if "__" in name and _REAL.fullmatch(short := re.sub(r"^D(?=1N)", "", short)):
        return Wanted(part.name, kind, nets, short, source=(name, models[name.lower()]))
    if not re.search(r"\w+\s*=", found[3]):
        return Wanted(part.name, kind, nets)
    return Wanted(part.name, kind, nets, source=(name, models[name.lower()]))


def _sheet_name(part: Part) -> str:
    """`XU1` -> `U1`. The first letter belongs to the netlist, unless only a number follows."""
    return part.name[1:] if part.name[1:2].isalpha() else part.name


# Blocks that Multisim writes for its basic parts: how their names start, and their pins in order.
_BASIC = {
    "potentiometer": ("potentiometer", "123"), "tran_": ("transformer", ("p1pos", "p1neg", "s1pos", "s1neg")),
    "comp_ideal": ("comparator", _OPAMP_PINS), "5t_virtual": ("op-amp with supplies", ("IN+", "IN-", "VS+", "VS-", "OUT")),
    "led_": ("led", "AK"), "ic_v_source": ("current-controlled voltage", "1234"),
    "ic_i_source": ("current-controlled current", "1234"), "hex_display": ("hex display", "1234"), "probex": ("logic probe", "1"), "probe_": ("logic probe", "1"),
    "probeu": ("logic probe", "1"),
}
_SUPPLIED = {"vos": "offset", "av": "gain", "bw": "bandwidth", "sr": "slew_rate", "iomax": "current_limit",
             "rin": "input_resistance", "rout": "output_resistance"}


def _basic_block(part: Part, text: str) -> Wanted | None:
    low = part.value.split()[0].lower()
    given = {key.lower(): read_number(value) for key, value in part.parameters.items()}
    if low.startswith("switch") and len(part.nodes) in (2, 3):
        two_way = len(part.nodes) == 3
        closed = read_block(text).get("closed", 0.0)
        given = {key.lower(): read_number(value) for key, value in reversed(_SWITCH_OHMS.findall(text))} | given  # The first one is the default.
        values = {"position": 3.0 if closed else 1.0} if two_way else {"closed": closed}
        values |= {name: given[key] for key, name in (("ron", "on_resistance"), ("roff", "off_resistance")) if key in given}
        return Wanted(part.name, "two-way switch" if two_way else "switch", dict(zip("123", part.nodes)), values=values)
    found = next((its for start, its in _BASIC.items() if low.startswith(start)), None)
    if found is None or len(found[1]) != len(part.nodes):
        return None
    kind, pins = found
    if kind in LOOKERS:
        return Wanted(part.name, kind, dict(zip(pins, part.nodes)))
    values: dict[str, object] = {}
    if kind == "potentiometer":
        values = dict(read_block(text))
    elif kind == "transformer":
        turns = re.search(r"\*\s*([\d.]+)\s*/\s*([\d.]+)\s*\}", text)
        values = {"ratio": float(turns[2]) / float(turns[1])} if turns else {}
    elif kind == "comparator":
        levels = re.findall(r"^v(?:pos|neg)pwr \S+ 0 (\S+)", text, re.I | re.M)
        values = dict(zip(("high", "low"), map(read_number, levels)))
    elif kind == "op-amp with supplies":
        values = {name: given[key] for key, name in _SUPPLIED.items() if key in given}
    elif gain := re.search(r"^[fh]1 \S+ \S+ \S+ (\S+)", text, re.I | re.M):
        values = {"gain": read_number(gain[1])}
    return Wanted(part.name, kind, dict(zip(pins, part.nodes)), values=values)


def _number(part: Part, circuit: Circuit) -> str:
    """The part number in the design file, if the circuit came from one. `U1A` belongs to package U1."""
    name = circuit.on_sheet(part.name).lower()
    return circuit.numbers.get(name) or circuit.numbers.get(name[:-1], "")


def _of_family(part: Part, source: tuple[str, str] | None, number: str) -> Wanted | None:
    """`2N1599__SCR__1`: Multisim names the block after the part and its family."""
    words = part.value.split()[0].split("__")
    if len(words) < 2:
        return None
    kind = next((kind for kind, places in FAMILIES.items() if any(family.lower() == words[1].lower() for _, family in places)), None)
    if kind not in ("bridge rectifier", "scr", "igbt", "555 timer", "comparator"):
        return None
    if kind == "igbt" and source:
        source = source[0], with_least_resistance(source[1])
    usual = KINDS[kind].name.upper()  # The basic part of this kind is a real one too.
    number = number or words[0].upper()
    number = "" if number.upper() == usual else number
    return Wanted(part.name, kind, {str(i): net for i, net in enumerate(part.nodes)}, number, source=source)


def _logic_block(part: Part, text: str, circuit: Circuit) -> Wanted:
    nets = {str(i): net for i, net in enumerate(part.nodes)}
    if part.value.split()[0].lower() == "logic_clock":
        values = {key.lower(): read_number(value) for key, value in part.parameters.items()}
        return Wanted(part.name, CLOCK, {"1": part.nodes[0]}, values=values, outputs=("1",))
    drives = re.search(r"^a3 \[[^\]]*\] \[([^\]]*)\] drives", text, re.M)
    its = [pin.removeprefix("p") for pin in drives[1].split()] if drives else []
    its += re.findall(r"^x\d+ d\d+ p(\d+) ", text, re.M)  # Tri-state and open collector.
    outputs = tuple(sorted(its, key=int))
    model = part.value.split()[0][len("logic_"):]
    first = model.split("__")[0].upper()
    if "__til" in model.lower():
        # Several gates share a model, so the part on the sheet tells more: OR3 uses the model of OR2.
        kind, number = kind_of_basic(on_sheet if is_basic_name(on_sheet := _number(part, circuit)) else first)
        number = gate_name(kind, len(nets) - 1) or number
        return Wanted(part.name, kind, nets, number, outputs=outputs)
    return Wanted(part.name, CHIP, nets, _number(part, circuit).upper() or first, outputs=outputs)


def _block(part: Part, circuit: Circuit) -> Wanted:
    name = part.value.split()[0]
    low = name.lower()
    text = next((block.text for block in circuit.subcircuits if block.name.lower() == low), "")
    source = (name, text) if text else None
    if part.name[0] in "xX":
        part = replace(part, name=_sheet_name(part))
    if low.startswith("logic_"):
        return _logic_block(part, text, circuit)
    if found := _basic_block(part, text) or _of_family(part, source, _number(part, circuit)):
        return found
    if low.startswith("3t_virtual"):
        given = {key.lower(): read_number(value) for key, value in part.parameters.items()}
        names = {"vos": "offset", "av": "gain", "bw": "bandwidth", "rin": "input_resistance", "rout": "output_resistance",
                 "vpos": "highest", "vneg": "lowest"}
        values = {names[key]: value for key, value in given.items() if key in names}
        return Wanted(part.name, "op-amp", dict(zip(_OPAMP_PINS, part.nodes)), values=values)
    if "__opamp__" in low:
        number = name.split("__")[0].upper()
        number = _number(part, circuit) or OPAMP_MODELS.get(number, number)
        return Wanted(part.name, "op-amp", {str(i): net for i, net in enumerate(part.nodes)}, number, source=source)
    if re.search(r"__(power_)?mos", low):
        return Wanted(part.name, "pmos" if re.search(r"mos_\w*p(__|$)", low) else "nmos", dict(zip("DGS", part.nodes)), re.split(r"/|__", name)[0].upper(), source=source)
    raise RequestError(f"{part.name}: the block '{name}' cannot be drawn yet.")
