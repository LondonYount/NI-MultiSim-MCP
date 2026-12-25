# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""The gates of one chip. A 74LS00 has four of them: `U1A` to `U1D`.

Multisim hands out a new chip with its first gate. The others differ only in the names and numbers of their pins.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .template import Template, plain, simulation_pins

LETTERS = "ABCDEF"
_FIRST = re.compile(r"(~?)1([A-Z]\w*)")

# Pins of the first gate, inputs first, and of the gates after it. From the data sheets.
_HEX = ((1, 2), (3, 4), (5, 6), (9, 8), (11, 10), (13, 12))
_TTL = (
    ((1, 2, 3), (4, 5, 6), (9, 10, 8), (12, 13, 11)),  # 7400, 7408, 7432, 7486
    ((2, 3, 1), (5, 6, 4), (8, 9, 10), (11, 12, 13)),  # 7402
    _HEX,
    ((1, 2, 13, 12), (3, 4, 5, 6), (9, 10, 11, 8)),  # 7410, 7411, 7427
    ((1, 2, 4, 5, 6), (9, 10, 12, 13, 8)),  # 7420, 7421
)
_CMOS = (
    ((1, 2, 3), (5, 6, 4), (8, 9, 10), (12, 13, 11)),  # 4001, 4011, 4070, 4071, 4081
    _HEX,  # 4069
    ((1, 2, 8, 9), (3, 4, 5, 6), (11, 12, 13, 10)),  # 4023, 4025, 4073, 4075
    ((2, 3, 4, 5, 1), (9, 10, 11, 12, 13)),  # 4002, 4012, 4072, 4082
    ((3, 2), (5, 4), (7, 6), (9, 10), (11, 12), (14, 15)),  # 4049, 4050
)
_DUAL = (  # Flip-flops, by the pins of the first one in rising order.
    ((1, 2, 3, 4, 5, 6), (13, 12, 11, 10, 9, 8)),  # 7474, 4013
    ((1, 2, 3, 4, 5, 6, 7), (15, 14, 13, 12, 11, 10, 9)),  # 4027
    ((1, 2, 3, 4, 5, 6, 15), (13, 12, 11, 10, 9, 7, 14)),  # 74112
)


def gates_of(template: Template, number: str) -> list[dict[int, int]]:
    """For every gate of the chip: its pin numbers, by those of the first gate. Only the first if the others are not known."""
    numbers = _numbers(template)
    order = tuple(numbers[pin] for pin in simulation_pins(template) if pin in numbers)
    same = dict(zip(order, order))
    if len(order) != len(numbers) or not all(_FIRST.fullmatch(pin) for pin in numbers):
        return [same]
    known = next((scheme for scheme in (_CMOS if re.match(r"\D*4\d{3}", number) else _TTL) if scheme[0] == order), None)
    if known is None:
        order = tuple(sorted(order))
        known = next((scheme for scheme in _DUAL if scheme[0] == order), None)
    count = int(ET.fromstring(template.symbol)[0].get("NumSections", "1"))
    return [dict(zip(order, its)) for its in known] if known and len(known) == count else [same]


def _numbers(template: Template) -> dict[str, int]:
    """The number of each pin on the chip, without the hidden supply pins."""
    drawn = ((plain(pin.get("PinName", "")), plain(pin.get("PinNumber", ""))) for pin in ET.fromstring(template.symbol).iter("CIITPinSymbolComp"))
    return {name: int(number) for name, number in drawn if number.isdigit() and name.upper() not in ("VCC", "GND", "VDD", "VSS")}


def pin_of_gate(pin: str, gate: int) -> str:
    """`1A` of the third gate is `3A`."""
    return _FIRST.sub(lambda found: f"{found[1]}{gate + 1}{found[2]}", pin) if _FIRST.fullmatch(pin) else pin


def gate(template: Template, number: str, which: int) -> Template:
    """Gate `which` of the chip, counted from 0. Needs `gates_of` to know it."""
    if which == 0:
        return template
    renumbered = {str(old): str(new) for old, new in gates_of(template, number)[which].items()}
    names = {pin: pin_of_gate(pin, which) for pin in template.pins}
    records = tuple(_changed(text, names, renumbered, which) for text in template.records)
    return Template(_changed(template.symbol, names, renumbered, which), records, {names[pin]: spot for pin, spot in template.pins.items()}, template.origin)


def _changed(text: str, names: dict[str, str], numbers: dict[str, str], which: int) -> str:
    element, letter = ET.fromstring(text), LETTERS[which]
    if element.get("Class") == "CiModel":
        return text
    port = next((plain(item.get("LocalName", "")) for item in element if element.get("Class") == "CiPort"), "")
    for item in element.iter():
        for key, value in item.attrib.items():
            bare = plain(value)
            if key in ("PinName", "LocalName", "Output") and bare in names:
                item.set(key, f"&ASC{names[bare]}")
            elif bare in numbers and (key == "PinNumber" or item.tag == "CIITPinSymTextCompNumber" and key == "Output" or port in names and value.startswith("&ASC") and key == "Value"):
                item.set(key, f"&ASC{numbers[bare]}")
            elif key in ("DBComponentSectionName", "IRSection", "Value") and value == "&ASCA":
                item.set(key, f"&ASC{letter}")
            elif key == "Value" and value == "&ASCGRP:A":
                item.set(key, f"&ASCGRP:{letter}")
            elif key == "IRSectionID":
                item.set(key, str(which))
            elif "%p_a" in value or "%t" in value:
                its = value.replace("%p_a", f"%p_{letter.lower()}")
                item.set(key, re.sub(r"(%t|;)(~?)1(?=[A-Z])", rf"\g<1>\g<2>{which + 1}", its))
    return ET.tostring(element, encoding="unicode")


__all__ = ["LETTERS", "gate", "gates_of", "pin_of_gate"]
