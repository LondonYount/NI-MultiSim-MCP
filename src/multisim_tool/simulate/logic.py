# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Logic parts in Multisim's netlist.

Multisim writes a gate as a digital device plus a separate converter at each pin that touches an
ordinary net. Here every logic part becomes one block between the nets of the sheet, with its
converters inside. Then a gate is read, measured and compared like any other part.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass

from ..parts.logic import MODELS, outputs_of

LOGIC = "logic_"  # Starts the name of every such block.
CLOCK = "logic_clock"
HALF = 2.5  # Volts. Multisim's own limit between low and high for 5 V logic.
USUAL = (HALF, 0.0, 5.0)
OPEN_OHM = "1g"  # To ground at every input, because Multisim counts an open input as low.
_CONVERTER = re.compile(r"(rcv|drv)__", re.I)
_CLOCK_BLOCK = "digital_clock__"
_PROBE = "probe_dig"
_CLOCK_TEXT = f""".subckt {CLOCK} out params: frequency=1000 duty=50 delay=0
v1 out 0 dc 0 pulse(0 5 {{delay}} 1n 1n {{duty/100/frequency-1n}} {{1/frequency}})
.ends"""


@dataclass(frozen=True)
class _Device:
    name: str
    groups: tuple[tuple[str, ...], ...]  # Pins as the simulator groups them.
    grouped: tuple[bool, ...]
    model: str

    @property
    def pins(self) -> tuple[str, ...]:
        return tuple(pin for group in self.groups for pin in group)


def with_logic_blocks(lines: Sequence[str]) -> list[str]:
    """The lines of a listing, with a block for every logic part. Other circuits stay as they are."""
    statements = list(_statements(lines))
    models = {words[1].lower(): (words[2].lower(), text) for text in statements if len(words := _head(text)) > 2 and words[0].lower() == ".model"}
    devices = {text: device for text in statements if text[0] in "aA" and (device := _device(text)) and models.get(device.model.lower(), ("",))[0] in MODELS}
    if not devices and not any(mark in text.lower() for text in statements for mark in (_CLOCK_BLOCK, _PROBE)):
        return list(lines)
    levels = _levels(statements)
    outside, level_at = {}, {}
    for words in (text.split() for text in statements if text[0] in "xX"):
        if found := next((_CONVERTER.search(word) for word in words[-1:]), None):
            reads = found[1].lower() == "rcv"
            net, inner = (words[1], words[2]) if reads else (words[2], words[1])
            outside[inner.lower()] = net
            level_at[inner.lower()] = levels.get(words[-1].lower(), USUAL)
    done, blocks = [], {}
    for text in statements:
        low = text.lower()
        if device := devices.get(text):
            model = models[device.model.lower()][1]
            known = [level_at[pin.lower()] for pin in device.pins if pin.lower() in level_at]
            level = _joined(known)
            name = f"{LOGIC}{device.model}" + ("" if level == USUAL else f"_{level[2]:g}v".replace(".", "p"))
            blocks.setdefault(name.lower(), _block(name, device, model, level))
            done.append(" ".join(["x" + device.name[1:], *(outside.get(pin.lower(), pin) for pin in device.pins), name]))
        elif text[0] in "xX" and (_CONVERTER.search(text.split()[-1]) or f" {_CLOCK_BLOCK}" in low):
            if f" {_CLOCK_BLOCK}" in low:
                done.append(re.sub(rf"\s{_CLOCK_BLOCK}\S+", f" {CLOCK}", text, flags=re.I))
                blocks[CLOCK] = _CLOCK_TEXT
        elif text[0] in "xX" and text.split()[-1].lower().startswith(_PROBE):  # Beside a gate input it has a converter of its own.
            name, *pins, kind = text.split()
            done.append(" ".join([name, *(outside.get(pin.lower(), pin) for pin in pins), kind]))
        elif low.startswith(f".subckt {_PROBE}"):  # Inside it is digital, and it only looks.
            done.append(f".subckt {text.split()[1]} 1\nr1 1 0 1e12\n.ends")
        elif not _is_helper(text, {device.model.lower() for device in devices.values()}):
            done.append(text)
    end = next((i for i, text in enumerate(done) if text.lower().strip() == ".end"), len(done))
    return [line for text in (*done[:end], *blocks.values(), *done[end:]) for line in text.split("\n")]


def _is_helper(text: str, inside: Iterable[str]) -> bool:
    words = _head(text)
    first = words[0].lower()
    if first == ".model":
        return words[1].lower() in inside
    if first == ".subckt":
        return bool(_CONVERTER.search(words[1])) or words[1].lower().startswith(_CLOCK_BLOCK)
    return first.startswith("v_dummy_alg")


def _head(text: str) -> list[str]:
    return re.sub(r"\(", " ( ", text.split("\n", 1)[0]).split()[:4]


def _statements(lines: Sequence[str]) -> Iterator[str]:
    """Whole statements; a subcircuit is one. Behaviour texts and subcircuits keep their lines."""
    held: list[str] = []
    in_block = False
    for line in lines:
        low = line.lstrip().lower()
        if in_block:
            held.append(line)
            if low.startswith(".ends"):
                yield "\n".join(held)
                held, in_block = [], False
        elif line.startswith("+") and held:
            held.append(line)
        else:
            yield from _finished(held)
            held, in_block = [line], low.startswith(".subckt")
    yield from _finished(held)


def _finished(held: Sequence[str]) -> Iterator[str]:
    if held:
        yield "\n".join(held)


def _device(text: str) -> _Device | None:
    words = re.findall(r"[\[\]]|[^\s\[\]]+", re.sub(r"\n\+", " ", text))
    if len(words) < 3:
        return None
    groups, grouped, open_group = [], [], None
    for word in words[1:-1]:
        if word == "[":
            open_group = []
        elif word == "]":
            groups.append(tuple(open_group or ()))
            grouped.append(True)
            open_group = None
        elif open_group is not None:
            open_group.append(word)
        else:
            groups.append((word,))
            grouped.append(False)
    return _Device(words[0], tuple(groups), tuple(grouped), words[-1])


def _levels(statements: Iterable[str]) -> dict[str, tuple[float, float, float]]:
    """Input limit, low and high output of every converter block."""
    found = {}
    for text in statements:
        words = _head(text)
        if words[0].lower() != ".subckt" or not _CONVERTER.search(words[1]):
            continue
        given = {key.lower(): float(value) for key, value in re.findall(r"\b(in_low|in_high|out_low|out_high)\s*=\s*([\d.eE+-]+)", text, re.I)}
        limit = (given["in_low"] + given["in_high"]) / 2 if {"in_low", "in_high"} <= given.keys() else None
        found[words[1].lower()] = (limit, given.get("out_low"), given.get("out_high"))
    return found


def _joined(levels: Sequence[tuple[float | None, float | None, float | None]]) -> tuple[float, float, float]:
    """A part between other logic parts has no converters, so it gets the usual levels."""
    limit, low, high = (next((level[i] for level in levels if level[i] is not None), None) for i in range(3))
    if high is None:
        high = 2 * limit if limit is not None else USUAL[2]
    return limit if limit is not None else high / 2, low if low is not None else USUAL[1], high


def _block(name: str, device: _Device, model: str, level: tuple[float, float, float]) -> str:
    count = len(device.pins)
    first_out = count - outputs_of(model, count)
    limit, low, high = level
    inside, number = [], 0
    for group, grouped in zip(device.groups, device.grouped):
        pins = " ".join(f"d{number + i}" for i in range(len(group)))
        inside.append(f"[{pins}]" if grouped else pins)
        number += len(group)
    inputs, outputs = range(first_out), range(first_out, count)
    lines = [f".subckt {name} {' '.join(f'p{i}' for i in range(count))}", f"a1 {' '.join(inside)} {device.model}"]
    if inputs:
        lines += [f"a2 [{' '.join(f'p{i}' for i in inputs)}] [{' '.join(f'd{i}' for i in inputs)}] reads",
                  f".model reads adc_bridge(in_low={limit:g} in_high={limit:g})",
                  *(f"r{i} p{i} 0 {OPEN_OHM}" for i in inputs)]
    lines += [f"a3 [{' '.join(f'd{i}' for i in outputs)}] [{' '.join(f'p{i}' for i in outputs)}] drives",
              f".model drives dac_bridge(out_low={low:g} out_high={high:g} out_undef={(low + high) / 2:g})", model, ".ends"]
    return "\n".join(lines)
