# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""The settings of adjustable parts: switches, potentiometers, variable sources, capacitors and inductors, digital constants.

Multisim keeps them in the drawing. Its netlist always shows a placeholder, such as an open switch, a potentiometer
without resistance or a variable source with 10 V, so the netlist has to be completed.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import replace

from ..netlist import read_number
from .template import PartError, Sheet, Template, plain

SETTINGS = {"switch": "closed", "two-way switch": "position", "potentiometer": "position"}
SETTING_DEFAULTS = {"switch": 0.0, "two-way switch": 1.0, "potentiometer": 50.0}
_PERCENT = re.compile(r"&ASC\s*([\d.]+)\s*%")
_START = re.compile(r"(\*\s+)[\d.]+(\s+VARIABLE\s+setting\b)")
_STATE = re.compile(r"(&amp;ASC[\d.]+;)[\d.]+;(?=\")")
_LEAST = 1e-7  # Multisim never turns a potentiometer all the way.
_RESISTANCE = 5  # Which numbered value of a potentiometer that is. Of a variable capacitor or inductor, it is the largest value.
_MOST, _LEAST_VOLTS = 3, 5  # The same for a variable source.
_KEPT = re.compile(r"&ASC([\d.eE+-]+);([\d.]+);")  # The state a part was saved in: its value and its setting in percent.
ADJUSTABLE = ("switch", "potentiometer", "variabledcvoltage", "variablecapacitor", "variableinductor", "digital_source", "elvisleft7")
_WAVES = ("vsine", "vtriangle", "vsquare")  # Of the ELVIS function generator; 5 V turns one on.
_WAVE = 1  # Which numbered value of it says which.
_KEEPS = ("ammeter", "voltmeter", "virtual_resistance", "bulb", "buzzer")  # Their programs set the value that the netlist has already.
_TOTAL = re.compile(r"^\*\s+([\d.e+]+)\s+constant\s+tresistance\b", re.M)
_WORD = re.compile(r":\s*(\S+)(.*)")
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
    """By part name in small letters: a state, a value, or both halves of a potentiometer in ohms."""
    sheet = Sheet(design)
    renamed = _new_names(design)
    found: dict[str, tuple[float, ...]] = {}
    for name, component in sheet.components().items():
        symbol = sheet.symbol(component)
        if symbol is None:
            continue
        if setting := _setting(component, symbol):
            for its in renamed.get(plain(component[0].get("LocalName", "")), (name,)):
                found[its.lower()] = setting
    return found


def _setting(component: ET.Element, symbol: ET.Element) -> tuple[float, ...]:
    program = next((item.get("String", "") for item in component.iter("CiaSpiceTmpltExprt")), "").lower()
    values = _numbers(component)
    if ".subckt elvisleft7" in program:
        return (values[_WAVE],) if len(values) > _WAVE else ()
    if ".subckt variabledcvoltage" in program:
        kept = next((m for item in component.iter() for text in item.attrib.values() if (m := _KEPT.fullmatch(text))), None)
        if kept is None or len(values) <= _LEAST_VOLTS:
            return ()
        return (values[_LEAST_VOLTS] + (values[_MOST] - values[_LEAST_VOLTS]) * float(kept[2]) / 100,)
    text = next((m for item in symbol.iter() if (m := _PERCENT.fullmatch(item.get("Output", "")))), None)
    if text:
        fixed = _TOTAL.search(program)  # The potentiometer of the 3D parts has its resistance in its program.
        if len(values) <= _RESISTANCE and not fixed:
            return ()
        total, share = float(fixed[1]) if fixed else values[_RESISTANCE], float(text[1]) / 100
        if ".subckt variable" in program:
            return (total * share,)
        return _halves(total, share)
    return (float(symbol[0].get("CurIndex", "0")),) if symbol[0].get("CurIndex") is not None else ()


def _halves(total: float, share: float) -> tuple[float, float]:
    share = min(max(share, _LEAST), 1 - _LEAST)
    return total * share, total * (1 - share)


def _numbers(component: ET.Element) -> list[float]:
    """The numbered values of a part. Older files hold them as text, such as `50k`."""
    place = "CiComponent/Attributes/Item/CiaParamList"
    if numbers := component.findall(f"{place}/doubles/Item"):
        return [float(item.get("Value", "0")) for item in numbers]
    try:  # Nobody uses a potentiometer or a source of a few milliohm or millivolt: a capital M is mega.
        return [read_number(re.sub(r"M$", "Meg", plain(item.get("Value", "")))) for item in component.findall(f"{place}/parameters/Item")]
    except ValueError:
        return []


def changed_by_program(design: ET.Element) -> tuple[str, ...]:
    """Parts that Multisim changes itself when an analysis begins, in a way that is not read here."""
    renamed, found = _new_names(design), []
    for name, component in Sheet(design).components().items():
        program = next((item.get("String", "") for item in component.iter("CiaSpiceTmpltExprt")), "").lower()
        kind = re.search(r"^\.subckt\s+(\w+)", program, re.M)
        if kind and not kind[1].startswith((*ADJUSTABLE, *_KEEPS)) and _changes_at_start(program):
            found += renamed.get(plain(component[0].get("LocalName", "")), (name,))
    return tuple(dict.fromkeys(found))


def _changes_at_start(program: str) -> bool:
    """Whether the words that run when an analysis begins give a part inside another value."""
    words: dict[str, str] = {}
    word = ""
    for line in program.splitlines():
        line = line.strip().lstrip("*").strip()
        if start := _WORD.match(line):
            word = start[1]
            words[word] = start[2]
        elif word:
            words[word] += f" {line}"
    waiting, seen = ["begin_analysis", "begin_plot"], set()
    while waiting:
        word = waiting.pop()
        if word in seen or word not in words:
            continue
        seen.add(word)
        if re.search(r"\bset_(model_)?instance\b", words[word]):
            return True
        waiting += words[word].split()
    return False


def _new_names(design: ET.Element) -> dict[str, tuple[str, ...]]:
    """The names on the sheet by the names in the records. A part keeps its first name in the record when it gets another."""
    found: dict[str, tuple[str, ...]] = {}
    for item in design.iter("CIRToInfoMapItem"):
        info = item.find("RefDesInfo")
        if info is not None:
            number = info.get("IRNumber", "-1")
            name = plain(info.get("IRPrefix", "")) + ("" if number == "-1" else number) + plain(info.get("IRSection", ""))
            old = plain(item.get("CIRKey", ""))
            found[old] = (*found.get(old, ()), name)
    return found


def needs_settings(listing: str) -> bool:
    return re.search(rf"^\.subckt ({'|'.join(ADJUSTABLE)})", listing, re.I | re.M) is not None


def set_block(text: str, setting: tuple[float, ...]) -> str:
    """Put a setting into the block that Multisim exports."""
    if len(setting) == 2:
        for number, ohms in enumerate(setting, 1):
            text = re.sub(rf"^(r{number}\s+\S+\s+\S+)\s+\S+", rf"\g<1> {ohms!r}", text, flags=re.I | re.M)
        return text
    if re.match(r"\.subckt elvisleft7", text, re.I):
        for number, wave in enumerate(_WAVES, 1):
            text = re.sub(rf"^({wave}\s+\S+\s+\S+\s+dc)\s+\S+", rf"\g<1> {5 if number == setting[0] else 0}", text, flags=re.I | re.M)
        return text
    if re.match(r"\.subckt variable", text, re.I):
        return re.sub(r"^([vcl]1\s+\S+\s+\S+)\s+\S+", rf"\g<1> {setting[0]!r}", text, count=1, flags=re.I | re.M)
    # The simulator fails on the smooth switch of the one-way symbol. Use the plain one, as in the two-way symbol.
    text = re.sub(r"iswitch\s*\(\s*ion=(\S+)\s+ioff=(\S+)", r"csw (it=\1 ih=\2", text, flags=re.I)
    volts = _CLOSED_VOLTS if setting[0] else 0
    return re.sub(r"^(v2 5 0 dc)\s+\S+", rf"\g<1> {volts}", text, flags=re.I | re.M)


def with_states(listing: str, settings: Mapping[str, tuple[float, ...]]) -> str:
    """Digital constants with the level that the sheet shows."""
    def one(block: re.Match[str]) -> str:
        setting = settings.get(block[1].lower())
        return re.sub(r"(\bstate\s*=\s*)[01]", rf"\g<1>{int(setting[0])}", block[0], flags=re.I) if setting else block[0]

    return re.sub(r"^\.subckt digital_source(\w+).*?^\.ends", one, listing, flags=re.I | re.M | re.S)


def read_block(text: str) -> Mapping[str, float]:
    """The setting that `set_block` put there."""
    if closed := re.search(r"^v2 5 0 dc\s+(\S+)", text, re.I | re.M):
        return {"closed": float(float(closed[1]) != 0)}
    halves = [float(ohms) for ohms in re.findall(r"^r[12]\s+\S+\s+\S+\s+(\S+)", text, re.I | re.M)]
    if len(halves) != 2:
        return {}
    return {"resistance": sum(halves), "position": round(100 * halves[0] / sum(halves), 4)}


__all__ = ["SETTINGS", "SETTING_DEFAULTS", "changed_by_program", "needs_settings", "read_block", "read_settings", "set_block", "with_setting", "with_states"]
