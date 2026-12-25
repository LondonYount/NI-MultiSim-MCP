# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Save a result as a table, as data or as a plot."""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Mapping, Sequence
from html import escape
from io import StringIO
from pathlib import Path

from .excel import write_workbook
from .figure import HEIGHT, WIDTH, Line, figure
from .measure import decibels
from .result import Result


def save(result: Result, path: str | Path, names: Sequence[str] = (), overwrite: bool = False) -> Path:
    """The file ending picks the format: .csv, .json, .svg or .xlsx."""
    file = Path(path)
    ending, texts, others = file.suffix.lower(), {".csv": _csv, ".json": _json, ".svg": _svg}, {".xlsx": _xlsx}
    if ending not in {**texts, **others}:
        raise ValueError(f"Cannot save '{file.name}'. Use one of: {', '.join((*texts, *others))}.")
    if file.exists() and not overwrite:
        raise FileExistsError(f"{file} already exists.")
    chosen = {name: result[name] for name in names} if names else dict(result.traces)
    file.parent.mkdir(parents=True, exist_ok=True)
    if ending in others:
        others[ending](result, chosen, file)
    else:
        file.write_text(texts[ending](result, chosen), "utf-8", newline="")
    return file


def columns_of(result: Result, traces: Mapping[str, Sequence]) -> dict[str, list[float]]:
    """AC values become a size in dB and a phase in degrees."""
    columns: dict[str, list[float]] = {result.axis: list(result.points)} if result.axis else {}
    for name, trace in traces.items():
        if trace and isinstance(trace[0], complex):
            columns[f"{name} [dB]"] = [decibels(abs(value)) for value in trace]
            columns[f"{name} [deg]"] = [math.degrees(math.atan2(v.imag, v.real)) for v in trace]
        else:
            columns[name] = list(trace)
    return columns


def curves_of(result: Result, traces: Mapping[str, Sequence]) -> dict[str, list[float]]:
    return {name: values for name, values in columns_of(result, traces).items() if name != result.axis}


def _csv(result: Result, traces: dict[str, Sequence]) -> str:
    text = StringIO()
    csv.writer(text).writerows(rows_of(result, traces))
    return text.getvalue()


def _json(result: Result, traces: dict[str, Sequence]) -> str:
    columns = {
        name: [value if math.isfinite(value) else None for value in values]
        for name, values in columns_of(result, traces).items()
    }
    return json.dumps({"analysis": result.plot, "axis": result.axis, "columns": columns}, indent=1)


def _svg(result: Result, traces: dict[str, Sequence]) -> str:
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        'font-family="sans-serif" font-size="12" fill="#333">',
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#fff"/>',
    ]
    for item in figure(result, curves_of(result, traces)):
        if isinstance(item, Line) and item.width == 1:  # The grid.
            (x1, y1), (x2, y2) = item.points
            out.append(f'<path d="M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}" stroke="{item.colour}"/>')
        elif isinstance(item, Line):
            dots = " ".join(f"{x:.1f},{y:.1f}" for x, y in item.points)
            dash = ' stroke-dasharray="6 3"' if item.is_dashed else ""
            out.append(f'<polyline points="{dots}" fill="none" stroke="{item.colour}" stroke-width="{item.width}"{dash}/>')
        else:
            out.append(f'<text x="{item.x:.1f}" y="{item.y:.1f}" text-anchor="{item.side}" fill="{item.colour}">{escape(item.text)}</text>')
    return "\n".join([*out, "</svg>", ""])


def rows_of(result: Result, traces: Mapping[str, Sequence]) -> list[list[object]]:
    """A table with headings: one row per point, or one per value."""
    columns = columns_of(result, traces)
    if result.axis:
        return [list(columns), *map(list, zip(*columns.values(), strict=True))]
    return [["name", "value"], *([name, values[0]] for name, values in columns.items())]


def _xlsx(result: Result, traces: Mapping[str, Sequence], file: Path) -> None:
    write_workbook(file, {"Results": rows_of(result, traces)}, {"Results": result.axis})
