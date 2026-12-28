# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Every circuit that can be built by name."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from . import biasing, bjt, diodes, filters, mos, opamps, oscillators, passive, testbeds
from .draft import VALUE_OF, DesignError, Draft, check_type, quantity

CIRCUITS: dict[str, Callable[[Draft], None]] = {
    "rc low pass": passive.rc_low_pass, "rc high pass": passive.rc_high_pass, "rc band pass": passive.rc_band_pass,
    "second-order rc low pass": passive.rc_low_pass_2, "second-order rc high pass": passive.rc_high_pass_2,
    "rlc low pass": passive.rlc_low_pass, "rlc high pass": passive.rlc_high_pass, "rlc band pass": passive.rlc_band_pass,
    "half-wave rectifier": passive.half_wave, "center-tap rectifier": passive.center_tap, "bridge rectifier": passive.bridge,
    "common emitter": bjt.common_emitter, "common collector": bjt.common_collector, "common base": bjt.common_base,
    "common source": mos.common_source, "common drain": mos.common_drain,
    "inverting amplifier": opamps.inverting, "non-inverting amplifier": opamps.non_inverting, "buffer": opamps.buffer,
    "summing amplifier": opamps.summing, "difference amplifier": opamps.difference,
    "instrumentation amplifier": opamps.instrumentation, "integrator": opamps.integrator, "differentiator": opamps.differentiator,
    "active low pass": filters.active_low_pass, "active high pass": filters.active_high_pass, "active band pass": filters.active_band_pass,
    "wien bridge oscillator": oscillators.wien_bridge, "relaxation oscillator": oscillators.relaxation,
    "555 oscillator": oscillators.timer_555, "schmitt trigger": oscillators.schmitt_trigger,
    "zener regulator": diodes.zener_regulator, "series regulator": diodes.series_regulator,
    "clipper": diodes.clipper, "clamper": diodes.clamper, "voltage doubler": diodes.voltage_doubler,
    "ideal integrator": opamps.ideal_integrator, "lossy integrator": opamps.lossy_integrator,
    "ideal differentiator": opamps.ideal_differentiator, "pseudo differentiator": opamps.pseudo_differentiator,
    "center-tap rectifier with transformer": passive.center_tap_transformer, "bridge rectifier with transformer": passive.bridge_transformer,
    "two-stage bjt amplifier": bjt.two_stage, "two-stage mosfet amplifier": mos.two_stage_ideal,
    "two-stage mosfet amplifier with transistor current source": mos.two_stage_sink,
    "bjt voltage divider bias": biasing.divider_bias, "bjt current source bias": biasing.current_source_bias,
    "bjt transistor current source bias": biasing.transistor_source_bias, "bjt current mirror bias": biasing.mirror_bias,
    "transistor current source": biasing.transistor_source, "mosfet voltage divider bias": biasing.mosfet_bias,
    "diode test circuit": testbeds.diode_curve, "bjt characterization": testbeds.bjt_curves, "mosfet characterization": testbeds.mosfet_curves,
    "offset current test": testbeds.offset_current, "offset voltage test": testbeds.offset_voltage,
    "offset voltage compensation": testbeds.offset_compensation,
    "current mirror": bjt.current_mirror, "differential pair": bjt.differential_pair,
}
_ALSO = {
    "emitter follower": "common collector", "source follower": "common drain", "voltage follower": "buffer",
    "unity gain buffer": "buffer", "full-wave rectifier": "bridge rectifier", "full-wave bridge rectifier": "bridge rectifier",
    "center-tapped rectifier": "center-tap rectifier", "summer": "summing amplifier", "adder": "summing amplifier",
    "sallen-key low pass": "active low pass", "sallen-key high pass": "active high pass", "sallen-key": "active low pass",
    "multiple feedback band pass": "active band pass", "second-order low pass": "active low pass", "second-order high pass": "active high pass",
    "wien bridge": "wien bridge oscillator", "wien oscillator": "wien bridge oscillator", "sine oscillator": "wien bridge oscillator",
    "square oscillator": "relaxation oscillator", "astable multivibrator": "relaxation oscillator",
    "555 timer": "555 oscillator", "555 astable": "555 oscillator", "555": "555 oscillator", "555 timer oscillator": "555 oscillator",
    "comparator with hysteresis": "schmitt trigger", "zener voltage regulator": "zener regulator", "shunt regulator": "zener regulator",
    "voltage regulator": "series regulator", "linear regulator": "series regulator", "transistor regulator": "series regulator",
    "series voltage regulator": "series regulator", "limiter": "clipper", "diode clipper": "clipper", "diode limiter": "clipper",
    "diode clamper": "clamper", "dc restorer": "clamper", "clamp": "clamper",
    "subtractor": "difference amplifier", "differential amplifier": "difference amplifier",
    "bjt differential amplifier": "differential pair", "transistor differential amplifier": "differential pair",
    "inverting integrator": "ideal integrator", "lossless integrator": "ideal integrator", "inverting differentiator": "ideal differentiator",
    "two-stage rc low pass": "second-order rc low pass", "two-stage rc high pass": "second-order rc high pass",
    "second-order rc band pass": "rc band pass", "full-wave center-tap rectifier": "center-tap rectifier",
    "full-wave center-tapped rectifier": "center-tap rectifier",
    "first-order low pass": "rc low pass", "first-order high pass": "rc high pass", "second-order band pass": "rlc band pass",
    "dc power supply": "bridge rectifier with transformer", "power supply": "bridge rectifier with transformer", "ac adapter": "bridge rectifier with transformer",
    "bridge rectifier with a transformer": "bridge rectifier with transformer",
    "center-tapped transformer rectifier": "center-tap rectifier with transformer",
    "center-tapped rectifier with transformer": "center-tap rectifier with transformer",
    "bjt bias": "bjt voltage divider bias", "bjt resistive bias": "bjt voltage divider bias", "voltage divider bias": "bjt voltage divider bias",
    "resistive bias": "bjt voltage divider bias", "mosfet bias": "mosfet voltage divider bias", "mosfet resistive bias": "mosfet voltage divider bias",
    "current source bias": "bjt current source bias", "transistor current source bias": "bjt transistor current source bias",
    "current mirror bias": "bjt current mirror bias", "bjt current source": "transistor current source", "current source": "transistor current source",
    "diode characterization": "diode test circuit", "diode iv curve": "diode test circuit", "bjt curve tracer": "bjt characterization",
    "mosfet curve tracer": "mosfet characterization", "transistor characterization": "bjt characterization",
    "offset compensation": "offset voltage compensation",
    "offset null": "offset voltage compensation", "input offset current": "offset current test", "input offset voltage": "offset voltage test",
    "offset current measurement": "offset current test", "offset voltage measurement": "offset voltage test",
    "two-stage amplifier": "two-stage bjt amplifier", "in-amp": "instrumentation amplifier",
}
_FILLER = re.compile(r"\b(filter|circuit|configuration|amplifier|op[- ]?amp|bjt|mosfet|a|an|the|wave|npn|pnp|nmos|pmos)\b")


_TYPE = re.compile(r"\b(npn|pnp|nmos|pmos)\b", re.I)
_FAMILY = {"nmos": "mosfet", "pmos": "mosfet", "npn": "bjt", "pnp": "bjt"}


def find(name: str) -> str:
    """The official name for what somebody wrote: first word for word, then without words such as 'circuit'."""
    names = {key: key for key in CIRCUITS} | _ALSO
    exact = {_letters(key): value for key, value in names.items()}
    for text in (name, _TYPE.sub(lambda found: _FAMILY[found[0].lower()], name), _TYPE.sub(" ", name)):
        bare = re.sub(r"\(.*?\)|\b(circuits?|configuration|filter|a|an|the)\b", " ", text, flags=re.I)
        for shorter in (text, bare, re.sub(r"\bop[- ]?amps?\b", " ", bare, flags=re.I)):
            if _letters(shorter) in exact:
                return exact[_letters(shorter)]
    loose: dict[str, list[str]] = {}
    for key, value in names.items():
        loose.setdefault(_plain(key), []).append(value)
    found = list(dict.fromkeys(loose.get(_plain(name), [])))
    if len(found) == 1:
        return found[0]
    if found:
        raise DesignError(f"'{name}' can mean several circuits: {', '.join(found)}. Say which one.")
    raise DesignError(f"I have no recipe for '{name}'. Known: {', '.join(CIRCUITS)}. "
                      "Anything else can be drawn from a parts list with build_schematic.")


def _plain(name: str) -> str:
    """Without filler words and in any order, for names that do not match word for word."""
    text = re.sub(r"(low|high|band)pass", r"\1 pass", re.sub(r"\(.*?\)", " ", name.lower()))
    text = re.sub(r"\bnon[- ]inverting", "noninverting", text)
    return " ".join(sorted(_letters(word) for word in re.findall(r"[a-z0-9]+", _FILLER.sub(" ", text))))


def _letters(name: str) -> str:
    text = re.sub(r"[^a-z0-9]", "", name.lower().replace("op amp", "opamp"))
    for other, usual in (("lcr", "rlc"), ("rcl", "rlc"), ("biasing", "bias")):
        text = text.replace(other, usual)
    return text


def design(name: str, targets: Mapping[str, Any] | None = None, values: Mapping[str, Any] | None = None) -> Draft:
    """Calculate a circuit. Nothing is simulated here."""
    targets = {str(key).strip().lower().replace(" ", "_"): value for key, value in (targets or {}).items()}
    fixed = {part: quantity(value, part) for part, value in (values or {}).items()}
    if bad := next((part for part, value in fixed.items() if value <= 0), None):
        raise DesignError(f"{bad} must be above zero.")
    official = find(name)
    known = known_targets(official)
    if (said := _TYPE.search(name)) and "type" in known and said[0].lower() in known["type"]:  # Such as "PNP common emitter".
        if str(targets.get("type") or said[0]).lower() != said[0].lower():
            raise DesignError(f"The name says {said[0]}, but the target `type` says {targets['type']}.")
        targets["type"] = said[0].lower()
    if unknown := [key for key in targets if key not in known]:
        raise DesignError(f"A {official} has no target '{unknown[0]}'. It has: {', '.join(known)}.")
    draft = Draft(targets, fixed)
    CIRCUITS[official](draft)
    for part in draft.parts.values():
        check_type(part.number, part.kind)
    if unknown := [part for part in fixed if part not in draft.parts]:
        raise DesignError(f"There is no part '{unknown[0]}' in this circuit. Parts: {', '.join(draft.parts)}.")
    for part, value in fixed.items():  # A recipe may set a part without asking about it.
        kind = draft.parts[part].kind
        if kind not in VALUE_OF or draft.parts[part].values[VALUE_OF[kind][0]] != value:
            raise DesignError(f"{part} cannot be given a value of its own here. Use a target instead.")
    return draft


def known_targets(official: str) -> dict[str, str]:
    """The targets of a circuit with their defaults."""
    draft = Draft()
    CIRCUITS[official](draft)
    return draft.asked
