# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Switch and potentiometer positions.

Multisim keeps them in the drawing. Its netlist always shows an open switch
and a potentiometer without resistance, so the netlist has to be completed.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import replace

from .template import PartError, Sheet, Template

SETTINGS = {"switch": "closed", "two-way switch": "position", "potentiometer": "position"}
SETTING_DEFAULTS = {"switch": 0.0, "two-way switch": 1.0, "potentiometer": 50.0}
_PERCENT = re.compile(r"&ASC\s*([\d.]+)\s*%")
_START = re.compile(r"(\*\s+)[\d.]+(\s+VARIABLE\s+setting\b)")
_STATE = re.compile(r"(&amp;ASC[\d.]+;)[\d.]+;(?=\")")
_LEAST = 1e-7  # Multisim never turns a potentiometer all the way.
_RESISTANCE = 5  # Which numbered value of a potentiometer that is.
_CLOSED_VOLTS = 2


def with_setting(template: Template, kind: str, value: float) -> Template:
    symbol = ET.fromstring(template.symbol)
    if kind == "potentiometer":
        if not 0 <= value <= 100:
            raise PartError("The position of a potentiometer is a percentage from 0 to 100.")
        text = next((item for item in symbol.iter() if _PERCENT.fullmatch(item.get("Output", ""))), None)
        if text is None:
            raise PartError("This potentiometer does not show its position.")
        text.set("Output", f"&ASC{value:g} %")
        # Multisim itself uses two more copies: the start in the part's own program, and the state it was saved in.
        records = tuple(_STATE.sub(rf"\g<1>{value:.6f};", _START.sub(rf"\g<1>{value:.1f}\g<2>", record)) for record in template.records)
        template = replace(template, records=records)
    else:
        states = (0, 1) if kind == "switch" else (1, 3)
        if value not in states:
            hint = "0 (open) or 1 (closed)" if kind == "switch" else "1 or 3, the pin that is joined to pin 2"
            raise PartError(f"The setting of a {kind} is {hint}.")
        _show_frame(symbol[0], states.index(value))
    return replace(template, symbol=ET.tostring(symbol, encoding="unicode"))


def _show_frame(symbol: ET.Element, index: int) -> None:
    """Multisim draws the lines at the top of the symbol. The index alone changes nothing on the sheet."""
    symbol.set("CurIndex", str(index))
    frames = list(symbol.find("AnimationLayers").iter("CIITAnimationLayerComp"))
    if index >= len(frames):
        raise PartError("This switch has no drawing for that setting.")
    shown, wanted = (list(where.iterfind("Objects/Item/CODLineComp")) for where in (symbol, frames[index]))
    if not shown or len(shown) != len(wanted):
        raise PartError("The drawing of this switch cannot be changed.")
    for old, new in zip(shown, wanted):
        for key in ("pt0X", "pt0Y", "pt1X", "pt1Y"):
            old.set(key, new.get(key, "0"))


def read_settings(design: ET.Element) -> dict[str, tuple[float, ...]]:
    """By part name in small letters: a switch state, or both halves of a potentiometer in ohms."""
    sheet = Sheet(design)
    found: dict[str, tuple[float, ...]] = {}
    for name, component in sheet.components().items():
        symbol = sheet.symbol(component)
        if symbol is None:
            continue
        text = next((m for item in symbol.iter() if (m := _PERCENT.fullmatch(item.get("Output", "")))), None)
        if text:
            values = component.findall("CiComponent/Attributes/Item/CiaParamList/doubles/Item")
            if len(values) > _RESISTANCE:
                total = float(values[_RESISTANCE].get("Value", "0"))
                share = min(max(float(text[1]) / 100, _LEAST), 1 - _LEAST)
                found[name.lower()] = (total * share, total * (1 - share))
        elif symbol[0].get("CurIndex") is not None:
            found[name.lower()] = (float(symbol[0].get("CurIndex", "0")),)
    return found


def needs_settings(listing: str) -> bool:
    return re.search(r"^\.subckt (switch|potentiometer)", listing, re.I | re.M) is not None


def set_block(text: str, setting: tuple[float, ...]) -> str:
    """Put a setting into the block that Multisim exports."""
    if len(setting) == 2:
        for number, ohms in enumerate(setting, 1):
            text = re.sub(rf"^(r{number}\s+\S+\s+\S+)\s+\S+", rf"\g<1> {ohms!r}", text, flags=re.I | re.M)
        return text
    # The simulator fails on the smooth switch of the one-way symbol. Use the plain one, as in the two-way symbol.
    text = re.sub(r"iswitch\s*\(\s*ion=(\S+)\s+ioff=(\S+)", r"csw (it=\1 ih=\2", text, flags=re.I)
    volts = _CLOSED_VOLTS if setting[0] else 0
    return re.sub(r"^(v2 5 0 dc)\s+\S+", rf"\g<1> {volts}", text, flags=re.I | re.M)


def read_block(text: str) -> Mapping[str, float]:
    """The setting that `set_block` put there."""
    if closed := re.search(r"^v2 5 0 dc\s+(\S+)", text, re.I | re.M):
        return {"closed": float(float(closed[1]) != 0)}
    halves = [float(ohms) for ohms in re.findall(r"^r[12]\s+\S+\s+\S+\s+(\S+)", text, re.I | re.M)]
    if len(halves) != 2:
        return {}
    return {"resistance": sum(halves), "position": round(100 * halves[0] / sum(halves), 4)}


__all__ = ["SETTINGS", "SETTING_DEFAULTS", "needs_settings", "read_block", "read_settings", "set_block", "with_setting"]
