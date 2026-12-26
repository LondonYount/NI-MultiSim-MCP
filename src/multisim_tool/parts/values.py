# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Give a part its values and model. The template itself never changes."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import replace

from .settings import SETTING_DEFAULTS, SETTINGS, with_setting
from .template import PartError, Template, plain

# Which numbered value of the part each name sets.
_SUPPLY = {"voltage": 0}
_SOURCE_AC = {"ac": 13, "ac_phase": 15}
_SINE = {"amplitude": 1, "offset": 3, "frequency": 5, "delay": 7, "damping": 9, "phase": 11, **_SOURCE_AC}
_PULSE = {"low": 1, "high": 3, "delay": 5, "rise": 7, "fall": 9, "width": 11, "period": 13, "ac": 15, "ac_phase": 17}
NUMBERS: dict[str, dict[str, int]] = {
    "resistor": {"resistance": 1},
    "potentiometer": {"resistance": 5},
    "capacitor": {"capacitance": 1},
    "polarized capacitor": {"capacitance": 1},
    "inductor": {"inductance": 1},
    "vcc": _SUPPLY,
    "vdd": _SUPPLY,
    "vss": _SUPPLY,
    "dc voltage": {"voltage": 1, "ac": 3, "ac_phase": 5},
    "dc current": {"current": 1, "ac": 3, "ac_phase": 5},
    "ac voltage": _SINE,
    "ac current": _SINE,
    "pulse voltage": _PULSE,
    "pulse current": _PULSE,
    "clock voltage": {"frequency": 1, "duty": 3, "voltage": 5, "rise": 7, "fall": 9},
    "clock current": {"frequency": 1, "duty": 3, "current": 5, "rise": 7, "fall": 9},
    "triangle voltage": {"amplitude": 1, "period": 3, "fall": 5, "delay": 7, "offset": 9},
    "voltage-controlled voltage": {"gain": 1},
    "voltage-controlled current": {"gain": 1},
    "current-controlled voltage": {"gain": 1},
    "current-controlled current": {"gain": 1},
    "switch": {"on_resistance": 3, "off_resistance": 5},
    "two-way switch": {"on_resistance": 3, "off_resistance": 5},
    "op-amp with supplies": {"offset": 1, "gain": 7, "bandwidth": 9, "slew_rate": 11, "current_limit": 15,
                             "input_resistance": 17, "output_resistance": 19},
    "comparator": {"high": 15, "low": 17},
    "zener": {"voltage": 1, "current": 3},
    "digital clock": {"frequency": 1, "duty": 3, "delay": 5},
    "op-amp": {"offset": 1, "gain": 7, "bandwidth": 9, "input_resistance": 11, "output_resistance": 13,
               "highest": 15, "lowest": 17},
}
_SINE_START = {"amplitude": 1, "offset": 0, "frequency": 1000, "delay": 0, "damping": 0, "phase": 0, "ac": 1, "ac_phase": 0}
_PULSE_START = {"low": 0, "delay": 0, "rise": 1e-9, "fall": 1e-9, "width": 0.5e-3, "period": 1e-3, "ac": 0, "ac_phase": 0}
# Used when the caller gives no value. Parts taken from samples hold odd leftovers.
DEFAULTS: dict[str, dict[str, float | str]] = {
    "resistor": {"resistance": 1000},
    "potentiometer": {"resistance": 10_000},
    "capacitor": {"capacitance": 1e-6},
    "polarized capacitor": {"capacitance": 10e-6},
    "inductor": {"inductance": 1e-3},
    "vcc": {"voltage": 5},
    "vdd": {"voltage": 5},
    "vss": {"voltage": 0},
    "dc voltage": {"voltage": 12, "ac": 0, "ac_phase": 0},
    "dc current": {"current": 1e-3, "ac": 0, "ac_phase": 0},
    "ac voltage": _SINE_START,
    "ac current": {**_SINE_START, "amplitude": 1e-3},
    "pulse voltage": {**_PULSE_START, "high": 5},
    "pulse current": {**_PULSE_START, "high": 1e-3},
    "clock voltage": {"frequency": 1000, "duty": 50, "voltage": 5, "rise": 1e-9, "fall": 1e-9},
    "clock current": {"frequency": 1000, "duty": 50, "current": 1e-3, "rise": 1e-9, "fall": 1e-9},
    "triangle voltage": {"amplitude": 5, "period": 1e-3, "fall": 0.5e-3, "delay": 0, "offset": 0},
    "voltage-controlled voltage": {"gain": 1},
    "voltage-controlled current": {"gain": 1e-3},
    "current-controlled voltage": {"gain": 1000},
    "current-controlled current": {"gain": 1},
    "switch": {"on_resistance": 1e-4, "off_resistance": 1e8},
    "two-way switch": {"on_resistance": 1e-4, "off_resistance": 1e8},
    "comparator": {"high": 5, "low": 0},
    "digital clock": {"frequency": 1000, "duty": 50, "delay": 0},
    "arbitrary voltage": {"expression": "0"},
    "arbitrary current": {"expression": "0"},
    "transformer": {"ratio": 10},
}
# Hidden numbers set to zero: distortion signals, and the switches for an
# initial voltage or a resistor's own temperature.
_ZERO = {
    "resistor": (4, 6, 8, 10), "capacitor": (4,), "polarized capacitor": (4,), "inductor": (4,),
    "dc voltage": (7, 9, 11, 13), "dc current": (7, 9, 11, 13),
    "ac voltage": (17, 19, 21, 23), "ac current": (17, 19, 21, 23),
    "pulse voltage": (19, 21, 23, 25), "pulse current": (19, 21, 23, 25),
}
SHOWN_VALUE, REPORTED_VALUE = 41, 42  # The second has the unit, and Multisim's parts report shows it.
_UNITS = {"R": "\u03a9", "C": "F", "L": "H"}
SIZES = {"width": "W", "length": "L", "drain_area": "AD", "source_area": "AS", "drain_perimeter": "PD",
         "source_perimeter": "PS", "drain_squares": "NRD", "source_squares": "NRS"}
WITH_SIZE = {"nmos", "pmos", "nmos with body", "pmos with body"}
WITH_POINTS = {"piecewise voltage", "piecewise current"}
WITH_EXPRESSION = {"arbitrary voltage": "V", "arbitrary current": "I"}
MODEL_KINDS = {
    "npn": "NPN", "pnp": "PNP", "nmos": "NMOS", "pmos": "PMOS", "nmos with body": "NMOS", "pmos with body": "PMOS",
    "n-jfet": "NJF", "p-jfet": "PJF", "diode": "D",
}
_PREFIXES = {12: "T", 9: "G", 6: "M", 3: "k", 0: "", -3: "m", -6: "u", -9: "n", -12: "p", -15: "f"}


def with_values(template: Template, kind: str, **values: float | str | Sequence[tuple[float, float]]) -> Template:
    """`with_values(t, "ac voltage", amplitude=0.01, frequency=1000)`

    Values that are not given get a sensible default.
    """
    if kind in SETTINGS:
        name = SETTINGS[kind]
        template = with_setting(template, kind, _number(name, values.get(name, SETTING_DEFAULTS[kind])))
        values = {key: value for key, value in values.items() if key != name}
    component = ET.fromstring(template.records[0])
    known = NUMBERS.get(kind, {})
    left = {**DEFAULTS.get(kind, {}), **values}
    for index in _ZERO.get(kind, ()):
        _set_number(component, index, 0.0)
    for name in [name for name in left if name in known]:
        _set_number(component, known[name], _number(name, left.pop(name)))
    if kind in WITH_SIZE and SIZES.keys() & left.keys():
        _set_size(component, {name: left.pop(name) for name in SIZES if name in left})
    if kind in WITH_EXPRESSION and "expression" in left:
        _set_text(component, str(left.pop("expression")))
    if kind in WITH_POINTS and "points" in left:
        _set_points(component, left.pop("points"))
    if kind == "transformer" and "ratio" in left:
        _set_ratio(component, _number("ratio", left.pop("ratio")))
    if left:
        raise PartError(f"A {kind} has no '{next(iter(left))}'. It has: {', '.join(names(kind)) or 'no values'}.")
    records = (ET.tostring(component, encoding="unicode"), *template.records[1:])
    return replace(template, records=records)  # Multisim writes the label itself.


def names(kind: str) -> list[str]:
    more = {**{k: list(SIZES) for k in WITH_SIZE}, **{k: ["expression"] for k in WITH_EXPRESSION},
            **{k: ["points"] for k in WITH_POINTS}, **{k: [name] for k, name in SETTINGS.items()}, "transformer": ["ratio"]}
    return [*NUMBERS.get(kind, {}), *more.get(kind, [])]


def with_model(template: Template, kind: str, name: str, parameters: Mapping[str, float | str]) -> Template:
    """Use the caller's own model, such as `BF=150 VAF=100`."""
    if kind not in MODEL_KINDS:
        raise PartError(f"A {kind} cannot use its own model.")
    if not re.fullmatch(r"\w+", name):
        raise PartError(f"'{name}' cannot be a model name. Use letters, digits and _.")
    if bad := [key for key in parameters if not re.fullmatch(r"[A-Za-z]\w*", key)]:
        raise PartError(f"'{bad[0]}' is not a model parameter.")
    body = " ".join(f"{key}={_spice(value)}" for key, value in parameters.items())
    records = [ET.fromstring(text) for text in template.records]
    model = next((record for record in records if record.get("Class") == "CiModel"), None)
    if model is None:
        raise PartError(f"This {kind} has no model to change.")
    model[0].set("LocalName", f"&ASC{name}")
    model[0].set("ChangedByUser", "1")
    text = next(model.iter("CiaCString"))
    text.set("String", f"&ASC.MODEL {name} {MODEL_KINDS[kind]}({body})")
    changed = replace(template, records=tuple(ET.tostring(record, encoding="unicode") for record in records))
    return with_label(changed, name)


def with_source(template: Template, name: str, text: str) -> Template:
    """Use a complete `.model` or `.subckt` text, exactly as another circuit has it."""
    records = [ET.fromstring(record) for record in template.records]
    model = next((record for record in records if record.get("Class") == "CiModel"), None)
    if model is None:
        raise PartError("This part has no model to change.")
    holder = next(model.iter("CiaCString"))
    if _same_model(plain(holder.get("String", "")), text):
        return template
    if not text.isascii():
        raise PartError(f"The model '{name}' has characters that Multisim cannot store.")
    model[0].set("LocalName", f"&ASC{name.upper()}")
    model[0].set("ChangedByUser", "1")
    holder.set("String", f"&ASC{text}")
    return replace(template, records=tuple(ET.tostring(record, encoding="unicode") for record in records))


def _same_model(first: str, second: str) -> bool:
    """Compare two model texts without their names, comments and spacing."""
    def words(text: str) -> list[str]:
        lines = [line for line in text.lower().splitlines() if not line.lstrip().startswith("*")]
        found = re.sub(r"[\s+(),]+", " ", " ".join(lines)).split()
        return [found[0], *found[2:]] if len(found) > 2 else found

    return words(first) == words(second)


def with_label(template: Template, label: str | None) -> Template:
    """The text beside the symbol. None leaves it as it is."""
    if label is None:
        return template
    symbol = ET.fromstring(template.symbol)
    texts = list(symbol.iter("CIITSymTextCompValue"))
    for number, text in enumerate(texts):
        text.set("Output", encode(label if number == 0 else ""))
    return replace(template, symbol=ET.tostring(symbol, encoding="unicode"))


def encode(text: str) -> str:
    """Multisim stores text as plain ASCII and marks other characters."""
    if text.isascii():
        return f"&ASC{text}" if text else ""
    return "&UNI" + "".join(c if c.isascii() else f"_uc1{ord(c):04x}" for c in text)


def short(value: float, digits: int = 6) -> str:
    """1e6 -> `1M`. In design files M is mega and m is milli, unlike SPICE."""
    if value == 0:
        return "0"
    rounded = float(f"{value:.{digits}g}")
    power = min(max(math.floor(math.log10(abs(rounded)) / 3) * 3, -15), 12)
    return f"{rounded / 10**power:.{digits}g}{_PREFIXES[power]}"


def _number(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PartError(f"{name} must be a number, not {value!r}.")
    return float(value)


def _spice(value: float | str) -> str:
    text = repr(float(value)) if isinstance(value, (int, float)) else value
    if not re.fullmatch(r"[\w.+-]+", text):
        raise PartError(f"'{value}' cannot be a model value.")
    return text


def _list(component: ET.Element, name: str) -> ET.Element:
    found = component.find(f"CiComponent/Attributes/Item/CiaParamList/{name}")
    if found is None:
        raise PartError("This part has no values to set.")
    return found


def _set_number(component: ET.Element, index: int, value: float) -> None:
    numbers, texts, plain_numbers = (_list(component, name) for name in ("doubles", "parameters", "paramindicators"))
    if index >= len(texts):
        raise PartError("This part stores its values in an unknown way.")
    texts[index].set("Value", f"&ASC{short(value, 12)}")
    if index < len(numbers):
        numbers[index].set("Value", repr(value))
    if index < len(plain_numbers):
        plain_numbers[index].set("Value", "1")
    # Resistors, capacitors and inductors repeat their value for display.
    if plain(component[0].get("LocalName", ""))[:1] in "RCL" and index == 1:
        attributes, name = component.findall("CiComponent/Attributes/Item"), plain(component[0].get("LocalName", ""))
        for place, text in ((SHOWN_VALUE, f"&ASC{short(value, 12)}"), (REPORTED_VALUE, value_with_unit(name, value))):
            holder = attributes[place].find("CiaCString") if place < len(attributes) else None
            if holder is not None:
                holder.set("String", text)


def value_with_unit(name: str, value: float) -> str:
    return encode(short(value, 12).replace("u", "\u00b5") + _UNITS[name[0]])


def _set_text(component: ET.Element, text: str) -> None:
    if re.search(r"[\r\n{}]", text) or not text.strip():
        raise PartError("The expression must be one line without braces.")
    _list(component, "strings")[0].set("Value", f"&ASC{text.strip()}")


def _set_size(component: ET.Element, sizes: Mapping[str, object]) -> None:
    holder = _list(component, "strings")[0]
    now = {key.upper(): value for key, value in re.findall(r"(\w+)=(\S+)", plain(holder.get("Value", "")))}
    for name, value in sizes.items():
        size = _number(name, value)
        if size < 0 or size == 0 and name in ("width", "length"):
            raise PartError(f"The {name.replace('_', ' ')} must be above zero.")
        now[SIZES[name]] = repr(size)
    holder.set("Value", "&ASC " + "  ".join(f"{key}={value}" for key, value in now.items()))


def size_text(sizes: Mapping[str, object]) -> str:
    """Width and length as they are written beside a MOSFET."""
    return "\n".join(f"{SIZES[name]}={short(_number(name, sizes[name]), 4)}" for name in ("width", "length") if name in sizes)


def _set_points(component: ET.Element, points: object) -> None:
    pairs = [(_number("time", t), _number("value", v)) for t, v in points]  # type: ignore[union-attr]
    if len(pairs) < 2 or any(b[0] <= a[0] for a, b in zip(pairs, pairs[1:])):
        raise PartError("Points need at least two times, each later than the one before.")
    line = next(component.iter("CiaSpiceTmpltExprt"))  # Some of these sources expect a file with points.
    line.set("String", line.get("String", "").replace('pwlfile("%s0")', "pwl(%f11:10:1)"))
    texts, plain_numbers = _list(component, "parameters"), _list(component, "paramindicators")
    wanted = [pairs[0][1], 2 * len(pairs), *(number for pair in pairs for number in pair)]
    texts[9:] = [ET.Element("Item", Value=f"&ASC{short(number, 12)}") for number in wanted]
    plain_numbers[:] = [ET.Element("Item", Value="1") for _ in texts]


def _set_ratio(component: ET.Element, ratio: float) -> None:
    if ratio <= 0:
        raise PartError("The turns ratio must be above zero.")
    holder = _list(component, "strings")[0]
    holder.set("Value", re.sub(r"1/[\d.]+", f"1/{ratio:g}", holder.get("Value", "")))
    for item in component.iter("Item"):
        if re.fullmatch(r"&ASC[\d.]+:1", item.get("Value", "")):
            item.set("Value", f"&ASC{ratio:g}:1")
