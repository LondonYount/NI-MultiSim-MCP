# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Logic parts: their kinds, where Multisim keeps them, and which pins are outputs."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence

from .template import Template, plain, simulation_pins

CHIP = "logic chip"
CLOCK = "digital clock"
_BASIC = ("Misc Digital", "TIL")  # Parts without a maker: gates and flip-flops.
_GATES = {"and gate": "AND", "nand gate": "NAND", "or gate": "OR", "nor gate": "NOR", "xor gate": "XOR", "xnor gate": "XNOR"}
MOST_GATE_INPUTS = 8
_OTHERS = {
    "inverter": "NOT", "buffer": "BUFFER", "d flip-flop": "D_FF", "jk flip-flop": "JK_FF", "t flip-flop": "T_FF",
    "sr flip-flop": "SR_FF", "d latch": "D_LATCH",
}
BASIC_LOGIC: dict[str, str] = {**{kind: f"{name}2" for kind, name in _GATES.items()}, **_OTHERS}  # Names in Multisim's database.
LOGIC = {*BASIC_LOGIC, CHIP, CLOCK}
LOOKERS = {"logic probe": "PROBE_DIG", "hex display": "DCD_HEX"}  # They only show a level.
POWER_PINS = {"VCC", "GND", "VDD", "VSS"}  # Of chips. Multisim hides them and joins them itself.
FAMILY_VOLTS = {"CMOS_5V": "5V", "CMOS_10V": "10V", "CMOS_15V": "15V", "74HC_2V": "2V", "74HC_4V": "4V", "74HC_6V": "6V"}
_FAMILIES = ((r"74LS\d", "74LS"), (r"74ALS\d", "74ALS"), (r"74AS\d", "74AS"), (r"74S\d", "74S"), (r"74F\d", "74F"), (r"74\d", "74STD"))
_USUAL_VOLTS = {"HC": "74HC_4V", "4000": "CMOS_5V"}

_ONE_OUTPUT = {"d_and", "d_nand", "d_or", "d_nor", "d_xor", "d_xnor", "d_inverter", "d_buffer", "d_constsource"}
_TWO_OUTPUTS = {"d_dff", "d_jkff", "d_tff", "d_srff", "d_dlatch", "d_srlatch"}  # Q and its opposite come last.
MODELS = _ONE_OUTPUT | _TWO_OUTPUTS | {"d_chip"}


_SUPPLY = re.compile(r"[+-]?\d+(\.\d+)?V(_\d+)?|V(CC|DD|EE|SS)\w*|high|low|one|zero", re.I)


def is_logic(kind: str) -> bool:
    return kind in LOGIC


def is_supply_name(net: str) -> bool:
    """Whether a net holds a fixed level. Any other source at a gate is one of its inputs."""
    return bool(_SUPPLY.fullmatch(net))


def outputs_of(model: str, pins: int) -> int:
    """How many of the last pins are outputs, from the text of the model."""
    kind = (re.search(r"\.model\s+\S+\s+(\w+)", model, re.I) or ["", ""])[1].lower()
    if kind in _TWO_OUTPUTS:
        return 2
    if kind == "d_chip" and (names := re.search(r"/outputs[ \t]+([^\n]*(?:\n\+[ \t]*(?![/;])\S[^\n]*)*)", model, re.I)):
        return min(len(re.sub(r"\n\+", " ", names[1]).split()), pins)
    return 1


def output_pins(template: Template) -> tuple[str, ...]:
    """The pins where a logic part gives its result."""
    order = simulation_pins(template)
    texts = (plain(item.get("String", "")) for record in template.records[1:] for item in ET.fromstring(record).iter("CiaCString"))
    model = next((text for text in texts if re.search(r"\.model\s+\S+\s+d_\w+", text, re.I)), "")
    if not model:
        return tuple(order) if len(order) == 1 else ()
    return tuple(order[len(order) - outputs_of(model, len(order)):])


def places_for(number: str) -> list[tuple[str, str, str]]:
    """Where a chip such as `74LS00` or `4011` can be: group, family and the full name there."""
    text = re.sub(r"^(SN|CD|MM|HEF|MC1)(?=\d)", "", number.strip().upper())
    volts = next((family for family, ending in FAMILY_VOLTS.items() if text.endswith(f"_{ending}") and (("HC" in text) == ("HC" in family))), "")
    base = text.split("_")[0]
    if re.match(r"74HCT?\d", base):
        family = volts or _USUAL_VOLTS["HC"]
        return [("CMOS", family, f"{name}_{FAMILY_VOLTS[family]}") for name in _with_package(base, "N")]
    if re.match(r"4\d{3}", base):
        family = volts or _USUAL_VOLTS["4000"]
        return [("CMOS", family, f"{name}_{FAMILY_VOLTS[family]}") for name in _with_package(base, "BP", "BD", "BCN")]
    family = next((family for pattern, family in _FAMILIES if re.match(pattern, base)), "")
    return [("TTL", family, name) for name in _with_package(base, "N")] if family else []


def _with_package(base: str, *endings: str) -> list[str]:
    """Without a package, the usual one with pins in two rows."""
    return [base] if re.search(r"\d[A-Z]+$", base) else [base + ending for ending in endings]


def gate_name(kind: str, inputs: int) -> str:
    """The part for a gate with more than two inputs. Empty for the usual one."""
    return f"{_GATES[kind]}{inputs}" if kind in _GATES and 2 < inputs <= MOST_GATE_INPUTS else ""


def kind_of_basic(name: str) -> tuple[str, str]:
    """`AND3` -> ("and gate", "AND3"), `D_FF` -> ("d flip-flop", "")."""
    name = name.upper()
    known = next((kind for kind, its in BASIC_LOGIC.items() if its == name), None)
    if known:
        return known, ""
    if (found := re.fullmatch(r"([A-Z]+)(\d)", name)) and (kind := next((k for k, its in _GATES.items() if its == found[1]), None)):
        return kind, name
    return CHIP, name


def is_basic_name(name: str) -> bool:
    return bool(re.fullmatch(r"(AND|NAND|OR|NOR|XOR|XNOR)[2-8]|[A-Z]{1,2}_(FF|LATCH)\w*", name.upper()))


def without_power(pins: Iterable[str]) -> list[str]:
    return [pin for pin in pins if pin.upper() not in POWER_PINS]


def guessed_outputs(pins: Iterable[str]) -> tuple[str, ...]:
    """The outputs by their usual names, as long as the part itself has not been looked up."""
    return tuple(pin for pin in pins if re.fullmatch(r"~?\d?(Y\d?|Q[A-H]?\d?|OUT)", pin.upper()))


def real_pin(asked: str, pins: Sequence[str]) -> str:
    """The pin somebody means: `CLR` for `~CLR`, `A` for `1A` of the first gate in a package."""
    def plain_name(pin: str) -> str:
        return re.sub(r"[~/!'_\s]", "", pin.upper())

    if asked in pins:
        return asked
    if asked.upper() in {"Q'", "QN", "/Q", "!Q", "QBAR", "NQ"}:
        asked = "~Q"
    low = [pin for pin in pins if pin.startswith("~")]
    same = [pin for pin in ([*low, *pins] if asked[:1] in "~/!" else pins) if plain_name(pin) == plain_name(asked)]
    first = [pin for pin in pins if plain_name(pin) == f"1{plain_name(asked)}" and pin.startswith("~") == (asked[:1] in "~/!")]
    first = first or [pin for pin in pins if plain_name(pin) == f"1{plain_name(asked)}"]
    exact = [pin for pin in pins if pin.upper() == asked.upper()]
    return next(iter([*exact, *same, *first]), asked)


def basic_place(name: str) -> tuple[str, str, str]:
    return (*_BASIC, name)


__all__: Sequence[str] = ["BASIC_LOGIC", "CHIP", "CLOCK", "LOGIC", "LOOKERS", "MODELS", "POWER_PINS", "basic_place", "gate_name", "is_basic_name",
                          "is_logic", "is_supply_name", "kind_of_basic", "output_pins", "outputs_of", "places_for", "real_pin", "guessed_outputs", "without_power"]
