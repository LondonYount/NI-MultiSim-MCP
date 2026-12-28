# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Check a run on the Grapher against our own simulation of the same circuit."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

NOISE = 1e-3  # Of the largest value: two simulations of the same circuit differ by less.
SHARE = 0.1  # Of the difference to another run.


@dataclass(frozen=True)
class Run:
    vector: str  # The net in the simulator's language, such as `$out`.
    points: tuple[float, ...]
    values: tuple[complex, ...]
    limit: float  # The mean difference that is still the same curve.

    def agrees(self, points: Sequence[float], values: Sequence[complex]) -> bool:
        """The mean over all points, because the time steps next to a steep edge differ a little."""
        differences = [abs(_at(points, values, point) - value) for point, value in zip(self.points, self.values)]
        return sum(differences) / len(differences) <= self.limit


@dataclass(frozen=True)
class Written:
    stamp: str  # When the run was made, to the second.
    points: tuple[float, ...]
    values: tuple[complex, ...]


def limit_between(values: Sequence[complex], other: Sequence[complex]) -> float:
    """How far a curve may be from `values` before it could be `other`."""
    apart = sum(abs(a - b) for a, b in zip(values, other)) / len(values)
    return max(SHARE * apart, NOISE * max(map(abs, values)))


def read_written(file: Path) -> Written | None:
    """A result that the simulator wrote as text. None until every point is there."""
    try:
        text = file.read_text("utf-8", "replace")
    except OSError:  # Not there yet, or still held by Multisim.
        return None
    stamp, count, body = re.search(r"^Date: (.*)$", text, re.M), re.search(r"^No\. Points:\s*(\d+)", text, re.M), text.partition("Values:")[2]
    if not stamp or not count or not body.endswith("\n"):
        return None
    rows = body.split()
    if len(rows) != 3 * int(count[1]) or not rows:  # Number of the point, place, value.
        return None
    return Written(stamp[1].strip(), tuple(_number(word).real for word in rows[1::3]), tuple(_number(word) for word in rows[2::3]))


def _number(word: str) -> complex:
    real, _, imaginary = word.partition(",")
    return complex(float(real), float(imaginary or 0))


def _at(points: Sequence[float], values: Sequence[complex], point: float) -> complex:
    i = min(max(bisect_left(points, point), 1), len(points) - 1) if len(points) > 1 else 0
    if not i:
        return values[0]
    span = points[i] - points[i - 1]
    share = min(max((point - points[i - 1]) / span, 0.0), 1.0) if span else 0.0
    return values[i - 1] + (values[i] - values[i - 1]) * share
