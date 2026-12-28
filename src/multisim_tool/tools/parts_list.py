# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Read a parts list as somebody wrote it."""

from __future__ import annotations

import re
import zlib
from collections.abc import Mapping
from typing import Any

from ..draw.request import RequestError, Wanted
from ..netlist import not_a_peak, read_number, read_words
from ..parts.logic import gate_name
from ..parts.values import MODEL_KINDS

NOT_NUMBERS = {"expression", "points"}
ENDLESS = 0.01  # Farad. Nearly a short from a few Hz on, and the simulator can still handle it.
CONTROLLED = ("voltage-controlled voltage", "voltage-controlled current", "current-controlled voltage", "current-controlled current")
CONTROLLED_PINS = {"OUT+": "4", "OUT-": "3", "IN+": "2", "IN-": "1"}
USUAL_IS = 3.2e-15  # Ampere. Gives VBE = 0.7 V at 2 mA.
LONGEST_MODEL_NAME = 18  # It stands on the sheet.


def wanted(part: Mapping[str, Any]) -> Wanted:
    """One part from a request, such as
    `{"name": "R1", "kind": "resistor", "nets": {"1": "in", "2": "out"}, "values": {"resistance": "4.7k"}}`."""
    unknown = part.keys() - {"name", "kind", "nets", "number", "values", "model"}
    name = str(part.get("name", "")).strip()
    if unknown:
        raise RequestError(f"{name or 'A part'} has an unknown entry '{sorted(unknown)[0]}'.")
    if name and not re.fullmatch(r"[A-Za-z]\w*", name):
        raise RequestError(f"'{name}' is not a usable part name. Start with a letter and use letters, digits and _.")
    kind, nets = str(part.get("kind", "")).strip().lower(), part.get("nets")
    if not isinstance(nets, Mapping) or not nets:
        raise RequestError(f"{name or 'A part'} needs its nets, such as {{'1': 'in', '2': '0'}}.")
    given = part.get("values") or {}
    if wrong := not_a_peak(given.get("amplitude", "")):
        raise RequestError(f"{name or kind} amplitude: {wrong}")
    values = {key: value if key in NOT_NUMBERS else ENDLESS if is_endless(key, value) else number(value, f"{name or kind} {key}")
              for key, value in given.items()}
    if kind in CONTROLLED:
        nets = {CONTROLLED_PINS.get(str(pin).strip().upper(), pin): net for pin, net in nets.items()}
    ground = {"gnd", "ground", "0"}
    joined = {str(pin): "0" if str(net).strip().lower() in ground else str(net).strip() for pin, net in nets.items()}
    number_ = str(part.get("number") or "").strip() or gate_name(kind, len(joined) - 1)
    return Wanted(name, kind, joined, number_, values, _own_model(name, kind, part))


def is_endless(key: str, value: Any) -> bool:
    """Hand calculations often call a coupling capacitor infinite."""
    return key == "capacitance" and str(value).strip().lower() in {"infinite", "infinity", "inf", "\u221e"}


def _own_model(name: str, kind: str, part: Mapping[str, Any]) -> tuple[str, dict[str, float]] | None:
    """Data of a transistor or diode that has no part number, such as {"BF": 100}."""
    given = part.get("model")
    if not given:
        return None
    if kind not in MODEL_KINDS:
        raise RequestError(f"{name or kind} cannot have a model. Only these can: {', '.join(MODEL_KINDS)}.")
    if part.get("number"):
        raise RequestError(f"{name or kind} has a part number, which brings its own model. Give either number or model.")
    if not isinstance(given, Mapping) or not all(re.fullmatch(r"[A-Za-z]\w*", str(key)) for key in given):
        raise RequestError(f"The model of {name or kind} must be a list of SPICE parameters, such as {{'BF': 100}} or {{'VTO': 1.2, 'KP': 0.002}}.")
    extra: dict[str, float] = {}
    values = {str(key).upper(): number(value, f"{name or kind} {key}") for key, value in sorted(given.items())}
    if kind in ("npn", "pnp") and "BF" in values and "IS" not in values:
        extra = {"IS": USUAL_IS}  # Without it VBE would be near 0.8 V instead of the 0.7 V of every hand calculation.
    text = "_".join(f"{key}{value:.4g}" for key, value in values.items())  # Equal data, equal name.
    short = re.sub(r"\W", "", text.replace(".", "p").replace("-", "m"))
    label = re.sub(r"\W", "_", kind.upper())
    return f"{label}_{short if len(short) <= LONGEST_MODEL_NAME else f'{zlib.crc32(text.encode()):08X}'}", {**values, **extra}


# IEC 60062: the letter stands where the decimal point would be, so 4M7 is 4.7 million and 4m7 is 4.7 thousandths.
_CODED = {"R": 1.0, "F": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "m": 1e-3, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "n": 1e-9, "p": 1e-12}
_LETTER_AS_POINT = re.compile(rf"([-+]?\d+)([{''.join(_CODED)}])(\d+)\s*(?:Ω|[oO]hms?|F|H)?")


def number(value: Any, what: str) -> float:
    """People write 1M for a million, unlike SPICE."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip()
    if (spoken := read_words(text)) is not None:
        return spoken
    if coded := _LETTER_AS_POINT.fullmatch(text):
        return float(f"{coded[1]}.{coded[3]}") * _CODED[coded[2]]
    if mega := re.fullmatch(r"([-+]?[\d.]+)\s*M(?!eg|il)[^\W\d]*Ω?", text):
        return float(mega[1]) * 1e6
    if farad := re.fullmatch(r"([-+]?[\d.]+)\s*F", text):  # In SPICE this would be femto.
        return float(farad[1])
    try:
        return read_number(text.replace(" ", ""))
    except ValueError:
        raise RequestError(f"{what}: '{value}' is not a number.") from None
