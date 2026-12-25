# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Change the data of a transistor or diode in a circuit: W, L, beta, threshold and the like."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from ..design.draft import DesignError, quantity
from ..netlist import Circuit, Model, Part

# What people write -> the SPICE name.
_BJT = {"beta": "BF", "hfe": "BF", "va": "VAF", "early": "VAF", "early_voltage": "VAF"}
_MOS = {"width": "W", "length": "L", "vt": "VTO", "v_t": "VTO", "vth": "VTO", "threshold": "VTO", "k": "KP", "k'": "KP", "kn": "KP", "kp": "KP"}
_JFET = {"vp": "VTO", "pinch_off": "VTO", "k": "BETA"}
_DIODE = {"breakdown": "BV", "vz": "BV"}
WORDS = {"Q": _BJT, "M": _MOS, "J": _JFET, "D": _DIODE}
SIZES = ("W", "L")
MAGNITUDES = {"vt", "v_t", "vth", "threshold"}  # Said without a sign; a PMOS gets its minus here.
ABOVE_ZERO = {"W", "L", "BF", "KP", "IS", "VAF", "BV", "N"}
_MODEL = re.compile(r"\.model\s+(\S+)\s+([a-z]+)\s*\(?(.*?)\)?\s*$", re.I | re.S)
OLD_LEVELS = 3  # Later MOSFET models do not know VTO and KP.


def with_device_data(circuit: Circuit, name: str, data: Mapping[str, Any]) -> Circuit:
    """Only this part changes. Others that shared its model keep the old one."""
    part = _part(circuit, name)
    if part.kind not in WORDS:
        raise DesignError(f"{part.name} has no such data. Only transistors and diodes with an open model do; a maker's closed model "
                          "cannot be changed. Use a basic transistor instead and give it the data.")
    if not data:
        raise DesignError(f"Say what to change in {part.name}, such as {{'beta': 200}} or {{'W': '20u', 'L': '1u'}}.")
    model = next((model for model in circuit.models if model.name.lower() == part.value.split()[0].lower()), None)
    is_p = bool(model and model.kind.lower().startswith("p"))
    wanted = dict(_read(part, key, value, is_p) for key, value in data.items())
    sizes = {key: value for key, value in wanted.items() if part.kind == "M" and key in SIZES}
    others = {key: value for key, value in wanted.items() if key not in sizes}
    changed = _resized(part, sizes)
    models = circuit.models
    if others:
        if model is None:
            raise DesignError(f"The model of {part.name} is not in the circuit, so its data cannot be changed.")
        own = _own_model(model, part, others)
        changed = replace(changed, value=" ".join([own.name, *part.value.split()[1:]]))
        models = (*(known for known in models if known.name.lower() != own.name.lower()), own)
    parts = tuple(changed if each is part else each for each in circuit.parts)
    numbers = circuit.numbers if not others else {key: value for key, value in circuit.numbers.items() if key != circuit.on_sheet(part.name).lower()}
    return replace(circuit, parts=parts, models=models, numbers=numbers)


def _part(circuit: Circuit, name: str) -> Part:
    for written in (name, f"X{name}"):  # A block has an X in front.
        try:
            return circuit.part(written)
        except KeyError:
            continue
    raise DesignError(f"There is no part '{name}' in the circuit. Parts: {', '.join(circuit.on_sheet(p.name) for p in circuit.parts)}.")


def _read(part: Part, key: str, value: Any, is_p: bool) -> tuple[str, float]:
    word = str(key).strip().lower().replace(" ", "_")
    if not re.fullmatch(r"[a-z][\w']*", word):
        raise DesignError(f"'{key}' is not a parameter of {part.name}.")
    size = quantity(value, f"{part.name} {key}")
    name = WORDS[part.kind].get(word, word.upper())
    if word in MAGNITUDES:
        size = -abs(size) if is_p else size
    if name in ABOVE_ZERO and size <= 0:
        raise DesignError(f"{part.name} {key} must be above zero.")
    return name, size


def _resized(part: Part, sizes: Mapping[str, float]) -> Part:
    kept = {key: value for key, value in part.parameters.items() if key.upper() not in sizes}
    return replace(part, parameters={**kept, **{key.lower(): f"{size:.6g}" for key, size in sizes.items()}})


def _own_model(model: Model, part: Part, data: Mapping[str, float]) -> Model:
    flat = re.sub(r"\n\s*\+", " ", "\n".join(line for line in model.text.splitlines() if not line.lstrip().startswith("*")))
    found = _MODEL.match(flat.strip())
    if found is None:
        raise DesignError(f"The model of {part.name} cannot be read.")
    body = " ".join(found[3].split())
    level = re.search(r"\blevel\s*=\s*(\d+)", body, re.I)
    if part.kind == "M" and level and int(level[1]) > OLD_LEVELS:
        raise DesignError(f"{part.name} has a level {level[1]} model, which does not use {' and '.join(data)}. Its W and L can be changed.")
    for key, size in data.items():
        text = f"{key}={size:.6g}"
        body, count = re.subn(rf"\b{key}\s*=\s*[^\s,)]+", text, body, count=1, flags=re.I)
        body = body if count else f"{body} {text}".strip()
    base = re.sub(r"\W", "_", re.split(r"__", found[1])[0])
    ending = f"_{part.name}"
    name = base if base.lower().endswith(ending.lower()) else base + ending
    return Model(name, model.kind, f".model {name} {found[2]}({body})")
