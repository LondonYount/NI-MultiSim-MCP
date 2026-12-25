# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""How far the output of an amplifier can move before it is distorted or cut off."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..connection import Multisim
from ..draw.request import Wanted
from ..netlist import Circuit
from ..simulate import SimulationError, Transient, Wave, distortion, last_periods, simulate, wave
from .measure import Study
from .roles import SignalPath, source_frequencies

PERIODS, STEPS = 5, 200
LESS_GAIN, MOST_THD = 0.05, 5.0  # Clean means: at most 5% gain lost and 5% distortion.
TRIES = 9
BEYOND = 1.5  # First try, compared with the whole supply.
SMALLEST = 1e-3
OPAMP_SPAN = 30.0  # An op-amp without supply pins stops at +/-15 V or so.
LOPSIDED = 0.9
_SINE = re.compile(r"(\bsin\s*\(\s*[^\s,()]+[\s,]+)([^\s,()]+)", re.I)


@dataclass(frozen=True)
class _Try:
    into: Wave
    out: Wave
    thd: float


def clean_swing(multisim: Multisim, study: Study, parts: Sequence[Wanted]) -> dict[str, Any] | None:
    """None for circuits where the question makes no sense: no amplifier, or not exactly one sine."""
    hertz = source_frequencies(parts)
    if not study.roles.has_amplifier or len(hertz) != 1 or len(study.roles.paths) != 1 or not study.summary["gain"]:
        return None
    path = study.roles.paths[0]
    source = study.circuit.part(path.source)
    small = next(iter(study.summary["gain"].values()))["v_per_v"]
    if not _SINE.search(source.value) or not small:
        return None

    def attempt(peak: float) -> _Try | None:
        try:
            return _run(multisim, study.circuit, path, peak, hertz[0])
        except (SimulationError, ValueError):
            return None

    def is_clean(seen: _Try | None) -> bool:
        return seen is not None and seen.thd <= MOST_THD and abs(seen.out.peak_to_peak / seen.into.peak_to_peak / small - 1) <= LESS_GAIN

    levels = [0.0, *study.roles.supplies.values()]
    span = max(max(levels) - min(levels), OPAMP_SPAN if any(part.kind == "op-amp" for part in parts) else 0.0)
    high = BEYOND * span / small
    if not span or is_clean(attempt(high)):
        return None
    low, best = high * SMALLEST, None
    for _ in range(TRIES):
        middle = (low * high) ** 0.5
        if is_clean(seen := attempt(middle)):
            low, best = middle, seen
        else:
            high = middle
    if best is None:
        return None
    return {"output_peak_v": best.out.peak_to_peak / 2, "at_input_peak_v": best.into.peak_to_peak / 2, "thd_percent": best.thd,
            "beyond_that": _side(attempt(3 * low), study.results["dc"][f"V({path.end})"][0])}


def _run(multisim: Multisim, circuit: Circuit, path: SignalPath, peak: float, hertz: float) -> _Try:
    driven = replace(circuit, parts=tuple(
        replace(part, value=_SINE.sub(lambda found: f"{found[1]}{peak!r}", part.value)) if part.name == path.source else part for part in circuit.parts))
    seen = simulate(multisim, driven, Transient(PERIODS / hertz, 1 / hertz / STEPS))
    into, out = (wave(*last_periods(seen.points, seen[f"V({net})"], hertz)) for net in (path.start, path.end))
    if not into.peak_to_peak:
        raise ValueError("The input does not move.")
    return _Try(into, out, distortion(seen.points, seen[f"V({path.end})"], hertz).thd)


def _side(driven: _Try | None, rest: float) -> str:
    if driven is None:
        return "distorted"
    up, down = driven.out.highest - rest, rest - driven.out.lowest
    if min(up, down) > LOPSIDED * max(up, down):
        return "both peaks are cut off"
    return "the top is cut off first" if up < down else "the bottom is cut off first"
