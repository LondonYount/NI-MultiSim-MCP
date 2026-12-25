# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Parts that Multisim lacks, made from the maker's SPICE model.

The symbol comes from a similar part of Multisim, the model from a text file. The text is data: it is checked line by
line, and nothing in it is ever run. Added parts stay on this computer.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, replace

from .kinds import OPAMP_ORDER
from .template import PartError, Template, plain
from .values import MODEL_KINDS, with_label, with_source

LONGEST = 200_000
# Kind -> the part whose symbol is used, its family in Multisim, and the pins in the order the symbol passes them on.
LIKE: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "npn": ("2N3904", "BJT_NPN", ("C", "B", "E")), "pnp": ("2N3906", "BJT_PNP", ("C", "B", "E")),
    "nmos": ("2N7000", "MOS_ENH_N", ("D", "G", "S")), "pmos": ("IRF9510", "MOS_ENH_P", ("D", "G", "S")),
    "diode": ("1N4148", "DIODE", ("A", "K")), "zener": ("1N4733A", "ZENER", ("A", "K")),
    "op-amp": ("LF356N", "OPAMP", OPAMP_ORDER),
}
_COMMANDS = {".model", ".subckt", ".ends", ".param"}
_ELEMENTS = set("RCLKDQMJEFGHBVIXST")
_FILES = re.compile(r"\b(file|include|lib|wavefile|input_file|output_file|shell|system)\b\s*=?", re.I)


@dataclass(frozen=True)
class MakersModel:
    name: str
    text: str
    is_block: bool


def read_model(text: str, kind: str, number: str, pins: Sequence[str] = ()) -> MakersModel:
    """Check the text and turn it into the form Multisim wants: one model or block with the pins in the usual order."""
    if kind not in LIKE:
        raise PartError(f"A {kind} cannot be added. Possible: {', '.join(LIKE)}.")
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]{1,30}", number):
        raise PartError(f"'{number}' is not a usable part number.")
    if len(text) > LONGEST:
        raise PartError("The model file is too long to be the model of one part.")
    lines = _lines(text)
    _check(lines)
    name = f"{re.sub(r'[^A-Za-z0-9]', '_', number).upper()}__{LIKE[kind][1]}__1"
    blocks = _blocks(lines)
    outside = _outside(lines, blocks)
    if blocks:
        return _from_block(blocks, outside, kind, number, name, pins)
    models = [line for line in outside if line.lower().startswith(".model")]
    chosen = _choose({line.split()[1]: line for line in models if len(line.split()) > 2}, number)
    if kind not in MODEL_KINDS and kind != "zener":
        raise PartError(f"A {kind} needs a .SUBCKT, and this file only has .MODEL lines.")
    found = re.match(r"\.model\s+\S+\s+([a-z]+)\s*(.*)$", chosen, re.I | re.S)
    expected = MODEL_KINDS.get(kind, "D")
    if found is None or found[1].upper() != expected:
        raise PartError(f"This is a {found[1].upper() if found else 'broken'} model, but a {kind} needs {expected}.")
    if kind in ("nmos", "pmos"):  # The symbol of a real MOSFET stands for a block.
        inner = f".SUBCKT {name} 1 2 3\nM1 1 2 3 3 MODEL1\n.MODEL MODEL1 {found[1]} {found[2]}\n.ENDS"
        return MakersModel(name, inner, True)
    return MakersModel(name, f".MODEL {name} {found[1]} {found[2]}", False)


def as_part(like: Template, kind: str, number: str, model: MakersModel) -> Template:
    """The similar part with another number and model."""
    old = LIKE[kind][0]
    records = []
    for text in like.records:
        record = ET.fromstring(text)
        for item in record.iter("Item"):
            value = plain(item.get("Value", ""))
            if value.upper() == old.upper():
                item.set("Value", f"&ASC{number}")
            elif re.search(r"^\s*\.(subckt|model)\b", value, re.I | re.M):
                item.set("Value", f"&ASC{model.text}")
        records.append(ET.tostring(record, encoding="unicode"))
    return with_label(with_source(replace(like, records=tuple(records)), model.name, model.text), number)


def _lines(text: str) -> list[str]:
    """Without comments, and with continued lines joined."""
    found: list[str] = []
    for line in text.replace("\r", "\n").split("\n"):
        line = re.sub(r"\s*;.*$", "", line).strip()
        if not line or line.startswith("*") or line.startswith("$"):
            continue
        if line.startswith("+") and found:
            found[-1] += " " + line[1:].strip()
        else:
            found.append(line)
    if not found:
        raise PartError("The text has no model in it.")
    return found


def _check(lines: Sequence[str]) -> None:
    for line in lines:
        word = line.split()[0]
        known = word.lower() in _COMMANDS if word.startswith(".") else word[0].upper() in _ELEMENTS
        if not known or not line.isascii():
            raise PartError(f"The model has a line that is not allowed here: '{line[:60]}'.")
        if "`" in line:
            raise PartError(f"The model has a sign that is not allowed here: '{line[:60]}'.")
        if _FILES.search(line):
            raise PartError(f"The model refers to a file, which is not allowed: '{line[:60]}'.")


def _blocks(lines: Sequence[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in lines:
        word = line.split()[0].lower()
        if word == ".subckt":
            if current is not None or len(line.split()) < 3:
                raise PartError("The blocks of this model are nested or broken.")
            current = found[line.split()[1]] = [line]
        elif current is not None:
            current.append(line)
            current = None if word == ".ends" else current
    if current is not None:
        raise PartError("A .SUBCKT has no .ENDS.")
    return found


def _outside(lines: Sequence[str], blocks: dict[str, list[str]]) -> list[str]:
    inside = {id(line) for block in blocks.values() for line in block}
    return [line for line in lines if id(line) not in inside]


def _choose(found: dict[str, str] | dict[str, list[str]], number: str):
    if len(found) == 1:
        return next(iter(found.values()))
    match = [value for name, value in found.items() if name.lower() == number.lower()]
    if not match:
        raise PartError(f"The file has several models: {', '.join(found)}. None is named {number}." if found else "The file has no model.")
    return match[0]


def _from_block(blocks: dict[str, list[str]], outside: list[str], kind: str, number: str, name: str, pins: Sequence[str]) -> MakersModel:
    usual = LIKE[kind][2]
    main = _choose(blocks, number)
    words = re.split(r"\s+(?=params:|\w+\s*=)", main[0], maxsplit=1, flags=re.I)
    nodes = words[0].split()[2:]
    if len(nodes) != len(usual):
        raise PartError(f"The block has {len(nodes)} pins, but a {kind} here has {len(usual)}: {', '.join(usual)}.")
    given = [str(pin).strip().upper() for pin in pins]
    if sorted(given) != sorted(usual):
        raise PartError(f"Say which pin each of {' '.join(nodes)} is, in that order, using {', '.join(usual)}. The file usually says so in a comment.")
    ordered = [nodes[given.index(pin)] for pin in usual]
    others = [line for block in blocks.values() if block is not main for line in block]
    header = " ".join([".SUBCKT", name, *ordered, *words[1:]])
    return MakersModel(name, "\n".join([header, *outside, *others, *main[1:-1], ".ENDS"]), True)
