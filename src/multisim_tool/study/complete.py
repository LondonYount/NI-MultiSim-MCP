# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Everything the netlist says about a part, in one form, so that two circuits can be compared without a simulation.

It finds what equal voltages can hide: an initial condition, a temperature coefficient, the shape of a source, a model parameter.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import replace
from types import MappingProxyType

from ..netlist import Circuit, Part, read_number

DIGITS = 5
_NUMBERED = re.compile(r"(__\w+?)__\d+")  # Multisim numbers the models of a sheet: `74ls08__74ls__2`.
MODEL = "<model>"
LONG = 60
PLAIN = 3  # `.model <model> r`
_WAVE = re.compile(r"([a-z]\w*)\s*\(([^()]*)\)")
_NET = re.compile(r"(\bv\()([^()]+)")
# Written out or left out, these mean the same. A start at 0 V is what a simulation from the initial conditions takes anyway.
_USUAL = {"m=1", "ic=0", "temp=27", "tnom=27", "tc1=0", "tc2=0"}
_SAME = MappingProxyType({})
Text = tuple[str, ...]


def text_differences(first: Circuit, second: Circuit, nets: Mapping[str, str] = _SAME, renamed: Mapping[str, str] = _SAME) -> list[str]:
    """Parts and settings that differ in any way. `nets` and `renamed` give the names of the first circuit in the second."""
    others = {_name(part): part for part in second.parts}
    found = []
    for part in first.parts:
        other = others.get(renamed.get(_name(part), _name(part)))
        if other is not None and (mine := complete(part, first, nets)) != (its := complete(other, second)):
            found.append(f"{part.name.removeprefix('X')}: {_shown(mine, its)} in one, {_shown(its, mine)} in the other.")
    settings, theirs = _settings(first, nets), _settings(second)  # A parameter shows in the values that use it.
    return found + [f"Only one of the two has the setting '{line if len(line) < LONG else line[:LONG] + ' ...'}'." for line in sorted(settings ^ theirs)]


def lost_texts(first: Circuit, second: Circuit, nets: Mapping[str, str] = _SAME, renamed: Mapping[str, str] = _SAME) -> list[str]:
    """The same for circuits with equal voltages. Blocks that Multisim writes for one adjustable part are left out: they changed between versions."""
    own = {part.name for part in first.parts if part.kind in "XA" and "__" not in part.value}
    return text_differences(replace(first, parts=tuple(part for part in first.parts if part.name not in own)), second, nets, renamed)


def small_print(circuit: Circuit) -> list[str]:
    """What a netlist says about R, C and L beside their size. A drawing has only the size."""
    return [f"{part.name}: {' '.join(more)[:80]}" for part in circuit.parts if part.kind in "RCL" and (more := complete(part, circuit)[1:])]


def complete(part: Part, circuit: Circuit, nets: Mapping[str, str] = _SAME) -> Text:
    texts = {item.name.lower(): item.text.lower() for item in (*circuit.models, *circuit.subcircuits)}
    value = _with_nets(part.value.lower(), nets)
    words = list(_source(value)) if part.kind in "VI" else [_number(word) for word in value.split()]
    extra = [text for key, given in sorted(part.parameters.items()) if (text := f"{key.lower()}={_number(given.lower())}") not in _USUAL]
    models = [text for word in words if word in texts for text in _models(word, texts, set())]
    if part.kind in "RCL":  # Multisim gives a plain resistor a model that says nothing.
        models = [text for text in models if len(text.split()) > PLAIN]
        words = [word for word in words if word not in texts]
    return *(MODEL if word in texts else word for word in words), *extra, *models


def _models(name: str, texts: Mapping[str, str], seen: set[str]) -> Iterator[str]:
    """The text of a model and of all models it uses, without their names: Multisim numbers those itself."""
    if name in seen:
        return
    seen.add(name)
    lines = [line for line in texts[name].splitlines() if line.strip() and not line.lstrip().startswith("*")]
    words = [word for word in re.sub(r"[\s+(),]+", " ", re.sub(r"\s*=\s*", "=", " ".join(lines))).split()]
    yield " ".join(text for word in words if (text := MODEL if word in texts else _number(word)) not in _USUAL)
    for word in dict.fromkeys(words):
        if word in texts:
            yield from _models(word, texts, seen)


def _source(value: str) -> Iterator[str]:
    """The parts of a source that are not zero: DC value, AC value and phase, waves, and everything else as it is."""
    waves = [f"{name}({' '.join(_without_zeros(text.replace(',', ' ').split()))})" for name, text in _WAVE.findall(value)]
    words = _WAVE.sub(" ", value).split()
    if "ac" in words:
        at = words.index("ac")
        numbers = [word for word in words[at + 1: at + 3] if _is_number(word)]
        size = _without_zeros(numbers or ["1"])
        if size and read_number((numbers or ["1"])[0]):
            yield f"ac {' '.join(size)}"
        del words[at: at + 1 + len(numbers)]
    for word in words:
        if word != "dc" and not (_is_number(word) and read_number(word) == 0):
            yield _number(word)
    yield from waves


def _without_zeros(words: list[str]) -> list[str]:
    found = [_number(word) for word in words]
    while found and found[-1] == "0":
        found.pop()
    return found


def _settings(circuit: Circuit, nets: Mapping[str, str] = _SAME) -> set[str]:
    return {" ".join(_number(word) for word in _with_nets(line.lower(), nets).split()) for line in circuit.settings if not line.lower().startswith(".param")}


def _with_nets(text: str, nets: Mapping[str, str]) -> str:
    return _NET.sub(lambda m: m[1] + ",".join(nets.get(net.strip(), net.strip()) for net in m[2].split(",")), text)


def _number(word: str) -> str:
    """`15k`, `15000` and `1.5e4` are the same."""
    key, mark, number = word.rpartition("=")
    word = _NUMBERED.sub(r"\1", word)
    return f"{key}{mark}{read_number(number):.{DIGITS}g}" if _is_number(number) else word


def _is_number(word: str) -> bool:
    try:
        read_number(word)
    except ValueError:
        return False
    return True


def _name(part: Part) -> str:
    return (part.name[1:] if part.kind == "X" else part.name).lower()


def _shown(mine: Text, other: Text) -> str:
    """The first thing that differs, short enough to read."""
    left = [text for text in mine if text not in other]
    if not left:
        return "nothing more"
    if len(left[0]) < 60:
        return " ".join(left)[:80]
    theirs = next((text for text in other if text not in mine), "").split()
    words = [word for word, its in zip(left[0].split(), [*theirs, *[""] * len(left[0].split())]) if word != its]
    return f"a model with {' '.join(words[:3])}"[:80]
