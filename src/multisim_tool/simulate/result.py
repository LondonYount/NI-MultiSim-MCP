# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""One analysis result: an axis and named traces."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Result:
    plot: str
    axis: str  # "time", "frequency", the swept source, or "" for single values.
    points: Sequence[float]
    traces: Mapping[str, Sequence[float] | Sequence[complex]]

    def __getitem__(self, name: str) -> Sequence:
        """Find a trace by name. Case does not matter; `out` also finds `V(out)`."""
        wanted = {name.lower(), f"v({name.lower()})"}
        for key, trace in self.traces.items():
            if key.lower() in wanted:
                return trace
        raise KeyError(f"There is no '{name}'. Available: {', '.join(self.traces)}.")


def read_result(path: Path) -> Result:
    """Read the simulator's text result file."""
    head, _, body = path.read_text("utf-8", errors="replace").partition("Values:\n")
    body = body.partition("\nPlotname:")[0]  # Logic parts add a second, digital plot.
    facts, names, kinds = {}, [], []
    for line in head.splitlines():
        if line.startswith("\t"):
            _, _, kind, name = line.strip().split("\t", 3)
            kinds.append(kind)
            names.append(name)
        elif ":" in line:
            key, value = line.split(":", 1)
            facts[key] = value.strip()
    if not names:
        raise ValueError("The simulator returned no values.")
    is_complex = "complex" in facts.get("Flags", "")
    numbers = _numbers(body, len(names), is_complex)
    count = len(numbers) // len(names)
    if count != int(facts["No. Points"]):
        raise ValueError("The simulator's result file is incomplete.")
    columns = [numbers[i :: len(names)] for i in range(len(names))]
    if count == 1 and kinds[0] not in ("time", "frequency"):
        return Result(facts["Plotname"], "", (), dict(zip(names, columns, strict=True)))
    axis = names[0].split()[0]
    points = [value.real for value in columns[0]]
    return Result(facts["Plotname"], axis, points, dict(zip(names[1:], columns[1:], strict=True)))


def _numbers(body: str, width: int, is_complex: bool) -> list[float] | list[complex]:
    words = body.split()
    del words[:: width + 1]  # Each point starts with its number.
    if not is_complex:
        return [float(word) for word in words]
    return [complex(*map(float, word.split(","))) for word in words]
