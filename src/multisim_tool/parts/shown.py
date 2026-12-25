# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Compare the value written on the sheet with the value Multisim simulates. Someone may have typed over it."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence

from ..netlist import NetlistError, Part, read_number
from .template import Sheet, plain

UNITS = {"R": r"(?:Ω|ohms?)", "C": "F", "L": "H"}
PREFIXES = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}
SAME = 0.02  # The sheet rounds.


def shown_values(design: ET.Element) -> dict[str, str]:
    """The value text beside each part, by the part's name in lower case."""
    found = {}
    for symbol in Sheet(design).objects:
        texts = {kind: next((item[0].get("Output", "") for item in symbol.iter("Item") if item.get("Class") == f"CIITSymTextComp{kind}" and len(item)), "")
                 for kind in ("Name", "Value")}
        if texts["Name"] and texts["Value"]:
            found[readable(texts["Name"]).lower()] = readable(texts["Value"])
    return found


def readable(text: str) -> str:
    """`&UNI5239_uc103a9` -> `5239Ω`."""
    if not text.startswith("&UNI"):
        return plain(text)
    return re.sub(r"_uc1([0-9a-fA-F]{4})", lambda found: chr(int(found[1], 16)), text[4:])


def wrong_labels(parts: Sequence[Part], shown: Mapping[str, str], sheet_names: Mapping[str, str]) -> tuple[str, ...]:
    found = []
    for part in parts:
        name = sheet_names.get(part.name.lower(), part.name)
        says = _number(part.name[0].upper(), shown.get(name.lower(), ""))
        try:
            really = read_number(part.value)
        except (NetlistError, ValueError):
            continue
        if says is not None and abs(says - really) > SAME * abs(really):
            found.append(f"The sheet says {name} = {shown[name.lower()].strip()}, but Multisim simulates {part.value}. The simulated value is used here.")
    return tuple(found)


def _number(kind: str, text: str) -> float | None:
    if kind not in UNITS:
        return None
    match = re.fullmatch(rf"\s*([\d.]+)\s*([pnuµμmkKMGT]?)\s*{UNITS[kind]}?\s*", text)
    return float(match[1]) * PREFIXES[match[2]] if match and match[1].count(".") < 2 and match[1] != "." else None
