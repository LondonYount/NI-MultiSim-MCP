# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""A circuit while it is being designed: its targets, parts, calculation and checks."""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ..draw.request import GROUND, Wanted
from ..netlist import not_a_peak, read_number, read_words
from ..parts.kinds import REAL_PARTS
from .sums import engineering, filled_in, standard, work_out

VALUE_OF = {"resistor": ("resistance", "ohm", "E24"), "capacitor": ("capacitance", "F", "E12"),
            "inductor": ("inductance", "H", "E12")}
_LETTER = {"R": "resistor", "C": "capacitor", "L": "inductor"}
_UNITS = re.compile(r"\s*(rad/s|V/V|V/s|(?<![\d.])1/V|A/V(\^2|²)?|(s|ohm|Ω)\^2|volts?|amps?|ohms?|watts?|hz|x|%|v|a|w|s|(?-i:F)|h|Ω|Ω)$", re.I)
_PEAK = re.compile(r"\s*(peak|pk|rms)$", re.I)
PEAKS = {"swing", "amplitude"}  # Targets that are the size of a sine.


class DesignError(ValueError):
    """The request does not make sense for this circuit."""


class NotPossible(DesignError):
    """The equations say that this circuit cannot do it. `reach` tells how close it came, up to 1."""

    def __init__(self, text: str, reach: float = 0.0) -> None:
        super().__init__(text)
        self.reach = reach


@dataclass(frozen=True)
class Check:
    """What the simulation must show."""

    what: str
    target: float
    rule: str = "about"  # "about", "near" (`within` is a distance, for targets around 0), "at least" or "at most".
    within: float = 0.05
    unit: str = ""


@dataclass(frozen=True)
class Knob:
    """A part that may change until `what` is right."""

    what: str
    part: str


@dataclass
class Draft:
    given: Mapping[str, Any] = field(default_factory=dict)
    fixed: Mapping[str, float] = field(default_factory=dict)
    parts: dict[str, Wanted] = field(default_factory=dict)
    steps: list[dict[str, str]] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    knobs: list[Knob] = field(default_factory=list)
    asked: dict[str, str] = field(default_factory=dict)  # Every target this circuit knows, with its default.
    assumed: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    output: str = "out"
    connectors: dict[str, str] = field(default_factory=dict)  # Nets drawn as two connectors with this name, between separate circuits.
    kind: str = "signal"  # "signal", "dc", "rectifier", "wave" or "regulator": how to measure it.
    hertz: float = 0.0  # Of a "wave", to know how long to look.
    settle: int = 0  # Periods before the wave is steady.
    input_change: float = 0.0  # Of a "regulator": how far the input may move, as a part of it.
    nudge: dict[str, float] = field(default_factory=dict)  # Nets that start away from balance, so an oscillator starts.

    # Targets

    def target(self, name: str, default: float | None, unit: str = "", lowest: float = 0.0) -> float | None:
        self.asked[name] = "optional" if default is None else engineering(default, unit)
        if self.given.get(name) in (None, ""):
            if default is not None:
                self.assumed[name] = engineering(default, unit)
            return default
        value = (peak_of if name in PEAKS else quantity)(self.given[name], name)
        if not value > lowest:
            raise DesignError(f"{name} must be above {lowest:g}.")
        return value

    def gain(self, default: float | None, sign: int = 0, name: str = "gain") -> float | None:
        """The size of a gain. `sign` is the sign this circuit always has."""
        self.asked[name] = "optional" if default is None else f"{default:g} V/V"
        if self.given.get(name) in (None, ""):
            if default is not None:
                self.assumed[name] = f"{default:g} V/V"
            return default
        value = gain_value(self.given[name], name)
        if value < 0 < sign:
            raise DesignError("This circuit does not invert, so its gain cannot be negative. Use the inverting version.")
        return abs(value)

    def word(self, name: str, default: str, choices: Iterable[str] = ()) -> str:
        choices = tuple(choices)
        self.asked[name] = " or ".join(choices) if choices else default or "optional"
        value = str(self.given.get(name) or "").strip()
        if not value:
            if default:
                self.assumed[name] = default
            return default
        if choices and value.lower() not in choices:
            raise DesignError(f"{name} must be {' or '.join(choices)}, not '{value}'.")
        return value.lower() if choices else value.upper()

    def was_given(self, name: str) -> bool:
        return self.given.get(name) not in (None, "")

    # Calculation

    def calc(self, what: str, formula: str, unit: str = "", why: str = "", **values: float) -> float:
        """Work out a formula and keep it for the student. `what` may be 'RC: collector resistor'."""
        result = work_out(formula, values)
        numbers = filled_in(formula, values)
        step = {"find": what, "formula": formula, "numbers": f"{numbers} = {engineering(result, unit)}"}
        self.steps.append({**step, "why": why} if why else step)
        return result

    def pick(self, name: str, formula: str, why: str = "", series: str = "", up: bool = False, **values: float) -> float:
        """Calculate a part and take the nearest standard value, unless the user fixed it."""
        _, unit, usual = VALUE_OF[_LETTER[name[0]]]
        if name in self.fixed:
            self.steps.append({"find": name, "numbers": f"{engineering(self.fixed[name], unit)}, as you asked"})
            return self.fixed[name]
        exact = self.calc(name, formula, unit, why, **values)
        if not (exact > 0 and math.isfinite(exact)):
            raise NotPossible(f"{name} would have to be {engineering(exact, unit)}, which does not exist. The targets do not fit together.")
        chosen = standard(exact, series or usual, up)
        self.steps[-1]["use"] = engineering(chosen, unit)
        return chosen

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    # Parts

    def two(self, name: str, first: str, second: str, value: float) -> None:
        """A resistor, capacitor or coil. The first letter of the name says which."""
        kind = _LETTER[name[0]]
        self.add(name, kind, {"1": first, "2": second}, **{VALUE_OF[kind][0]: value})

    def add(self, name: str, kind: str, nets: Mapping[str, str], number: str = "", model: Any = None, **values: Any) -> None:
        self.parts[name] = Wanted(name, kind, dict(nets), number, values, model)

    def supply(self, name: str, net: str, volts: float) -> None:
        self.add(name, "dc voltage", {"1": net, "2": GROUND}, voltage=volts)

    def signal(self, name: str, net: str, amplitude: float, frequency: float, other: str = GROUND) -> None:
        self.add(name, "ac voltage", {"1": net, "2": other}, amplitude=float(f"{amplitude:.2g}"), frequency=frequency)

    # Checks

    def check(self, what: str, target: float, rule: str = "about", within: float = 0.05, unit: str = "") -> None:
        self.checks.append(Check(what, target, rule, within, unit))

    def knob(self, what: str, part: str) -> None:
        if part not in self.fixed:
            self.knobs.append(Knob(what, part))

    def first_that_works(self, options: Iterable[Any], design: Callable[[Draft, Any], None]) -> Any:
        """Try options until one is possible. Failed attempts leave no trace, except the reason of the closest one."""
        reason: NotPossible | None = None
        for option in options:
            attempt = copy.deepcopy(self)
            try:
                design(attempt, option)
            except NotPossible as error:
                reason = error if reason is None or error.reach > reason.reach else reason
                continue
            self.__dict__.update(attempt.__dict__)
            return option
        raise reason or NotPossible("There is no option left to try.")


EXAMPLES = {"npn": "2N3904", "pnp": "2N3906", "nmos": "2N7000", "pmos": "IRF9510"}


def check_type(number: str, kind: str) -> None:
    """A PNP does not work in the place of an NPN, nor a MOSFET in that of a bipolar transistor. Unknown numbers pass: the library finds out."""
    if kind in EXAMPLES and REAL_PARTS.get(number.strip().upper(), kind) != kind:
        raise DesignError(f"The {number} is not {'an' if kind[0] == 'n' else 'a'} {kind.upper()} transistor, which this circuit needs. "
                          f"Give one that is, such as {EXAMPLES[kind]}, or change `type` if the circuit has that target.")


def quantity(value: Any, what: str) -> float:
    """`4.7k`, `12 V`, `1 MHz`, `5%` (gives 5). A capital M is mega, a small one milli."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = _PEAK.sub("", str(value).strip())
    if (spoken := read_words(text)) is not None:
        return spoken
    text = _UNITS.sub("", text).replace(" ", "")
    if mega := re.fullmatch(r"([-+]?[\d.]+)M(eg)?", text):
        text, scale = mega[1], 1e6
    else:
        scale = 1.0
    try:
        return read_number(text) * scale
    except ValueError:
        raise DesignError(f"{what}: '{value}' is not a number.") from None


def peak_of(value: Any, what: str) -> float:
    """The size of a sine. RMS and peak to peak are refused."""
    if wrong := not_a_peak(value):
        raise DesignError(f"{what}: {wrong}")
    return quantity(value, what)


def gain_value(value: Any, what: str = "gain") -> float:
    """`-10`, `10 V/V` or `20 dB`. In dB the sign is not a phase: 20 dB is 10 V/V."""
    decibel = re.fullmatch(r"\s*([-+]?[\d.]+)\s*dB\s*", str(value), re.I)
    result = 10 ** (float(decibel[1]) / 20) if decibel else quantity(value, what)
    if result == 0:
        raise DesignError(f"{what} cannot be 0.")
    return result
