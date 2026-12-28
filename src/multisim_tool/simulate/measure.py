# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Turn traces into the numbers people ask for."""

from __future__ import annotations

import cmath
import math
from collections.abc import Sequence
from dataclasses import dataclass

STILL_RISES = 1.01  # In one octave.
HALF_POWER = 1 / math.sqrt(2)
FAR_ABOVE = 1e6  # Hertz.
WORTH_IT = 0.2  # A smaller gain at low frequencies is only what leaks through.
SHARP = 3.0  # A resonance ends within this ratio of frequencies. A wider peak is a band.


@dataclass(frozen=True)
class Gain:
    peak: float  # V/V
    peak_db: float
    peak_frequency: float
    phase: float  # Degrees, at the peak.
    low_edge: float | None  # -3 dB. None: not reached inside the sweep.
    high_edge: float | None
    far_peak: float | None = None  # Where the gain rises once more, far above the band of the circuit.
    goes_on: str = ""  # "below" or "above": the gain still rises where the sweep ends, so its band is not known.


@dataclass(frozen=True)
class Wave:
    lowest: float
    highest: float
    peak_to_peak: float
    mean: float
    rms: float


@dataclass(frozen=True)
class Distortion:
    fundamental: float  # Amplitude.
    harmonics: tuple[float, ...]  # Amplitudes of the 2nd, 3rd, ...
    thd: float  # Total harmonic distortion in percent.


def decibels(ratio: float) -> float:
    return 20 * math.log10(ratio) if ratio > 0 else -math.inf


def gain(
    frequency: Sequence[float], output: Sequence[complex], source: Sequence[complex],
    may_resonate: bool = False,
) -> Gain:
    """`may_resonate`: several op-amps in one loop can peak far above the band the circuit is made for."""
    ratios = [out / into for out, into in zip(output, source, strict=True) if into != 0]
    if len(ratios) != len(frequency):
        raise ValueError("The input has no AC signal. Give the source an AC value.")
    sizes = [abs(ratio) for ratio in ratios]
    top = max(range(len(sizes)), key=sizes.__getitem__)
    far_peak = None
    if may_resonate and (end := _end_of_band(frequency, sizes, top)) is not None:
        far_peak, sizes = frequency[top], sizes[:end + 1]
        top = max(range(len(sizes)), key=sizes.__getitem__)
    edge = sizes[top] * HALF_POWER
    goes_on = _goes_on(frequency, sizes, top)
    return Gain(
        peak=sizes[top],
        peak_db=decibels(sizes[top]),
        peak_frequency=frequency[top],
        phase=math.degrees(cmath.phase(ratios[top])),
        low_edge=None if goes_on else _edge(frequency, sizes, edge, range(top, 0, -1), -1),
        high_edge=None if goes_on else _edge(frequency, sizes, edge, range(top, len(sizes) - 1), 1),
        far_peak=far_peak,
        goes_on=goes_on,
    )


def _goes_on(frequency: Sequence[float], sizes: Sequence[float], top: int) -> str:
    """A highest point at the end of the sweep says little, unless the gain is flat over the last octave."""
    if top not in (0, len(sizes) - 1) or frequency[-1] < 2 * frequency[0]:
        return ""
    beside = min(range(len(sizes)), key=lambda i: abs(math.log(frequency[i] / frequency[top]) + (-1 if top == 0 else 1) * math.log(2)))
    if sizes[top] <= STILL_RISES * sizes[beside]:
        return ""
    return "below" if top == 0 else "above"


def _end_of_band(frequency: Sequence[float], sizes: Sequence[float], top: int) -> int | None:
    """Gives the lowest point between the two, or None if the highest peak belongs to the circuit.
    """
    below = [i for i in range(top) if frequency[i] < FAR_ABOVE]
    if frequency[top] < FAR_ABOVE or not below:
        return None
    edge = sizes[top] * HALF_POWER
    left = _edge(frequency, sizes, edge, range(top, 0, -1), -1)
    right = _edge(frequency, sizes, edge, range(top, len(sizes) - 1), 1)
    if left is None or right is None or right > SHARP * left:
        return None
    first = max(below, key=sizes.__getitem__)
    lowest = min(range(first, top + 1), key=sizes.__getitem__)
    apart = sizes[lowest] < HALF_POWER * sizes[first] and sizes[first] > WORTH_IT * sizes[top]
    return lowest if apart else None


def _edge(
    frequency: Sequence[float], sizes: Sequence[float], level: float, order: range, step: int
) -> float | None:
    for i in order:
        inside, outside = sizes[i], sizes[i + step]
        if outside <= level < inside:
            part = math.log(inside / level) / math.log(inside / outside) if outside > 0 else 1.0
            return frequency[i] * (frequency[i + step] / frequency[i]) ** part
    return None


def wave(time: Sequence[float], values: Sequence[float]) -> Wave:
    if len(time) < 2 or len(time) != len(values):
        raise ValueError("A waveform needs at least two samples.")
    span = time[-1] - time[0]
    area = square = 0.0
    for i in range(1, len(time)):
        step, a, b = time[i] - time[i - 1], values[i - 1], values[i]
        area += step * (a + b) / 2
        square += step * (a * a + a * b + b * b) / 3
    low, high = min(values), max(values)
    return Wave(low, high, high - low, area / span, math.sqrt(square / span))


def last_periods(
    time: Sequence[float], values: Sequence[float], frequency: float, periods: int = 1
) -> tuple[list[float], list[float]]:
    """Cut exactly the last whole periods, when start-up effects have faded."""
    begin = time[-1] - periods / frequency
    if begin < time[0] - 1e-9 / frequency:
        raise ValueError(f"The simulation is shorter than {periods} period(s) of {frequency:g} Hz.")
    first = next(i for i, moment in enumerate(time) if moment > begin)
    if first == 0:
        return list(time), list(values)
    part = (begin - time[first - 1]) / (time[first] - time[first - 1])
    start = values[first - 1] + part * (values[first] - values[first - 1])
    return [begin, *time[first:]], [start, *values[first:]]


def distortion(
    time: Sequence[float], values: Sequence[float], frequency: float, count: int = 9
) -> Distortion:
    """Compare the harmonics of a periodic wave with its fundamental."""
    moments, cut = last_periods(time, values, frequency)
    sizes = [_harmonic(moments, cut, frequency * n) for n in range(1, count + 1)]
    if sizes[0] == 0:
        raise ValueError(f"The waveform has no {frequency:g} Hz content.")
    return Distortion(sizes[0], tuple(sizes[1:]), 100 * math.hypot(*sizes[1:]) / sizes[0])


def _harmonic(time: Sequence[float], values: Sequence[float], frequency: float) -> float:
    total = 0j
    turn = -2j * math.pi * frequency
    spun = [value * cmath.exp(turn * moment) for moment, value in zip(time, values, strict=True)]
    for i in range(1, len(time)):
        total += (time[i] - time[i - 1]) * (spun[i - 1] + spun[i]) / 2
    return 2 * abs(total) / (time[-1] - time[0])


def edges(time: Sequence[float], values: Sequence[float]) -> tuple[list[float], list[float]]:
    """When the wave passes its middle, up and down. Small wiggles do not count: it must also reach 1/4 and 3/4."""
    low, high = min(values), max(values)
    middle, quarter = (low + high) / 2, (high - low) / 4
    ups, downs, side, passed = [], [], None, None
    for i in range(1, len(values)):
        before, now = values[i - 1], values[i]
        if (before < middle) != (now < middle):
            passed = time[i - 1] + (middle - before) / (now - before) * (time[i] - time[i - 1])
        new = "high" if now > middle + quarter else "low" if now < middle - quarter else side
        if new != side:
            if side is not None and passed is not None:
                (ups if new == "high" else downs).append(passed)
            side = new
    return ups, downs
