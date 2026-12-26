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
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass

from ..parts.logic import MODELS, outputs_of

LOGIC = "logic_"  # Starts the name of every such block.
CLOCK = "logic_clock"
HALF = 2.5  # Volts. Multisim's own limit between low and high for 5 V logic.
USUAL = ((HALF, HALF), 0.0, 5.0)
OPEN_OHM = "1g"  # To ground at every input, because Multisim counts an open input as low.
_CONVERTER = re.compile(r"(rcv|drv)__", re.I)
_CLOCK_BLOCK = "digital_clock__"
_PROBE = "probe_dig"
_CONSTANT = "digital_source"
# Multisim's own clock: high from the start, or low until its delay is over.
_CLOCK_TEXT = f""".subckt {CLOCK} out params: frequency=1000 duty=50 delay=0
a1 d0 ticks
.model ticks d_clock(frequency={{frequency}} duty={{duty/100}} delay={{delay}})
a3 [d0] [out] drives
.model drives dac_bridge(out_low=0 out_high=5 out_undef=2.5)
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

    @property
    def echoes(self) -> frozenset[int]:
        """`ru3.oa` beside the output `du3.oa` of U3: Multisim's own copy of an open-collector output, not a pin of the chip."""
        own = f"r{self.name[1:].split('_')[0]}.".lower()
        return frozenset(i for i, pin in enumerate(self.pins) if pin.lower().startswith(own))


def with_logic_blocks(lines: Sequence[str]) -> list[str]:
    """The lines of a listing, with a block for every logic part. Other circuits stay as they are."""
    statements = list(_statements(lines))
    models = {words[1].lower(): (words[2].lower(), text) for text in statements if len(words := _head(text)) > 2 and words[0].lower() == ".model"}
    devices = {text: device for text in statements if text[0] in "aA" and (device := _device(text)) and models.get(device.model.lower(), ("",))[0] in MODELS}
    if not devices and not any(mark in text.lower() for text in statements for mark in (_CLOCK_BLOCK, _PROBE, _CONSTANT)):
        return list(lines)
    levels, special = _levels(statements), _special_drivers(statements)
    outside, level_at, driver_at = {}, {}, {}
    for words in (text.split() for text in statements if text[0] in "xX"):
        if found := next((_CONVERTER.search(word) for word in words[-1:]), None):
            reads = found[1].lower() == "rcv"
            net, inner = (words[1], words[2]) if reads else (words[2], words[1])
            outside[inner.lower()] = net
            level_at[inner.lower()] = levels.get(words[-1].lower(), USUAL)
        elif words[-1].lower() in special:
            outside[words[1].lower()] = words[2]
            driver_at[words[1].lower()] = words[-1]
    # The same chip can be there twice, with other pins in use, and shares its block.
    drivers: dict[str, dict[int, str]] = {}
    for device in devices.values():
        drivers.setdefault(device.model.lower(), {}).update({i: driver_at[pin.lower()] for i, pin in enumerate(device.pins) if pin.lower() in driver_at})
    done, blocks = [], {}
    constants: dict[str, tuple[float, float, float]] = {}  # The levels each digital constant needs.
    held: dict[int, tuple[str, bool]] = {}  # Where the block of each comes, and whether it is high.
    for text in statements:
        low = text.lower()
        if device := devices.get(text):
            model = models[device.model.lower()][1]
            known = [level_at[pin.lower()] for pin in device.pins if pin.lower() in level_at]
            level = _joined(known)
            name = f"{LOGIC}{device.model}{_levels_name(level)}"
            blocks.setdefault(name.lower(), _block(name, device, model, level, {i: (its, special[its.lower()]) for i, its in drivers[device.model.lower()].items()}))
            done.append(" ".join(["x" + device.name[1:], *(outside.get(pin.lower(), pin) for i, pin in enumerate(device.pins) if i not in device.echoes), name]))
        elif text[0] in "xX" and (_CONVERTER.search(text.split()[-1]) or f" {_CLOCK_BLOCK}" in low):
            if f" {_CLOCK_BLOCK}" in low:
                name, pin, rest = re.sub(rf"\s{_CLOCK_BLOCK}\S+", f" {CLOCK}", text, flags=re.I).split(maxsplit=2)
                done.append(f"{name} {outside.get(pin.lower(), pin)} {rest}")  # Behind a converter it drives an ordinary net.
                blocks[CLOCK] = _CLOCK_TEXT
        elif text[0] in "xX" and text.split()[-1].lower().startswith(_PROBE):  # Beside a gate input it has a converter of its own.
            name, *pins, kind = text.split()
            done.append(" ".join([name, *(outside.get(pin.lower(), pin) for pin in pins), kind]))
        elif text[0] in "xX" and low.split()[-1] in special:
            continue  # Inside the block of its chip now.
        elif text[0] in "xX" and low.split()[-1].startswith(_CONSTANT):
            name, pin, kind = text.split()
            constants[kind.lower()] = _level_at(pin, devices.values(), level_at)
            done.append(f"{name} {outside.get(pin.lower(), pin)} {kind}")
        elif low.startswith(f".subckt {_CONSTANT}") and (state := re.search(r"d_constsource\s*\(\s*state\s*=\s*([01])", text, re.I)):
            held[len(done)] = (text.split()[1], state[1] == "1")
            done.append("")
        elif low.startswith(f".subckt {_PROBE}"):  # Inside it is digital, and it only looks.
            done.append(f".subckt {text.split()[1]} 1\nr1 1 0 1e12\n.ends")
        elif not _is_helper(text, {device.model.lower() for device in devices.values()}):
            done.append(text)
    for place, (name, high) in held.items():
        _, off, on = constants.get(name.lower(), USUAL)
        done[place] = f".subckt {name} out\nv1 out 0 dc {on if high else off:g}\n.ends"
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
    depth = 0  # Blocks can hold blocks.
    for line in lines:
        low = line.lstrip().lower()
        if depth:
            held.append(line)
            depth += low.startswith(".subckt") - low.startswith(".ends")
            if not depth:
                yield "\n".join(held)
                held = []
        elif line.startswith("+") and held:
            held.append(line)
        else:
            yield from _finished(held)
            held, depth = [line], int(low.startswith(".subckt"))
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


Limit = tuple[float, float]  # An input is low below the first and high above the second. They only differ at a Schmitt trigger.
Level = tuple[Limit, float, float]  # Input limit, low and high output.


def _levels(statements: Iterable[str]) -> dict[str, tuple[Limit | None, float | None, float | None]]:
    """The levels of every converter block, as far as it has them."""
    found = {}
    for text in statements:
        words = _head(text)
        if words[0].lower() != ".subckt" or not _CONVERTER.search(words[1]):
            continue
        given = {key.lower(): float(value) for key, value in re.findall(r"\b(in_low|in_high|out_low|out_high)\s*=\s*([\d.eE+-]+)", text, re.I)}
        found[words[1].lower()] = (_limit(given, re.search(r"\bschmitt\s*=\s*true\b", text, re.I) is not None), given.get("out_low"), given.get("out_high"))
    return found


def _limit(given: Mapping[str, float], is_schmitt: bool) -> Limit | None:
    if not {"in_low", "in_high"} <= given.keys():
        return None
    middle = (given["in_low"] + given["in_high"]) / 2
    return (given["in_low"], given["in_high"]) if is_schmitt else (middle, middle)


def _joined(levels: Sequence[tuple[Limit | None, float | None, float | None]]) -> Level:
    """A part between other logic parts has no converters, so it gets the usual levels."""
    limit, low, high = (next((level[i] for level in levels if level[i] is not None), None) for i in range(3))
    if high is None:
        high = sum(limit) if limit is not None else USUAL[2]
    return limit if limit is not None else (high / 2, high / 2), low if low is not None else USUAL[1], high


def _levels_name(level: Level) -> str:
    """The end of a block's name. Gates of one chip only share a block if all their levels are the same."""
    if level == USUAL:
        return ""
    (below, above), low, high = level
    limits = "" if below == above == high / 2 else f"_in{below:g}to{above:g}"
    return f"_{high:g}v{limits}{f'_low{low:g}' if low else ''}".replace(".", "p").replace("-", "m")


def _level_at(pin: str, devices: Iterable[_Device], level_at: Mapping[str, tuple]) -> Level:
    """The levels of the logic family that a digital net belongs to."""
    if pin.lower() in level_at:
        return _joined([level_at[pin.lower()]])
    beside = [level_at[its.lower()] for device in devices if pin in device.pins for its in device.pins if its.lower() in level_at]
    return _joined(beside)


def _special_drivers(statements: Iterable[str]) -> dict[str, int]:
    """Outputs that can let go of their net: tri-state and open collector. Each converter with its number of pins.

    Only those that leave their supply pins unused, because the netlist holds no supplies for chips.
    """
    found = {}
    for text in statements:
        words = text.split("\n", 1)[0].split()
        if words[0].lower() != ".subckt" or "__non__" not in words[1].lower() or _CONVERTER.search(words[1]):
            continue
        lines = [line.split() for line in text.split("\n")[1:] if not line.startswith(("*", "."))]
        used = {word for line in lines for word in re.findall(r"[^\s\[\]]+", " ".join(line[1:-1]))}
        if re.search(r"\bdac_(bridge|hiz)\b", text, re.I) and len(words) > 3 and {words[2], words[3]} <= used and not used & set(words[4:]):
            found[words[1].lower()] = len(words) - 2
    return found


def _block(name: str, device: _Device, model: str, level: Level, drivers: Mapping[int, tuple[str, int]]) -> str:
    count = len(device.pins)
    first_out = count - outputs_of(model, count)
    limit, low, high = level
    inside, number = [], 0
    for group, grouped in zip(device.groups, device.grouped):
        pins = " ".join(f"d{number + i}" for i in range(len(group)))
        inside.append(f"[{pins}]" if grouped else pins)
        number += len(group)
    inputs = [i for i in range(first_out) if i not in device.echoes]
    outputs = [i for i in range(first_out, count) if i not in drivers]
    lines = [f".subckt {name} {' '.join(f'p{i}' for i in range(count) if i not in device.echoes)}", f"a1 {' '.join(inside)} {device.model}"]
    if inputs:
        lines += [f"a2 [{' '.join(f'p{i}' for i in inputs)}] [{' '.join(f'd{i}' for i in inputs)}] reads",
                  f".model reads adc_bridge(in_low={limit[0]:g} in_high={limit[1]:g}{' schmitt=true' if limit[0] != limit[1] else ''})",
                  *(f"r{i} p{i} 0 {OPEN_OHM}" for i in inputs)]
    lines += [f"x{i} d{i} p{i}{' 0' * (pins - 2)} {driver}" for i, (driver, pins) in sorted(drivers.items())]
    if outputs:
        lines += [f"a3 [{' '.join(f'd{i}' for i in outputs)}] [{' '.join(f'p{i}' for i in outputs)}] drives",
              f".model drives dac_bridge(out_low={low:g} out_high={high:g} out_undef={(low + high) / 2:g})"]
    return "\n".join([*lines, model, ".ends"])
