# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Write tables to an Excel workbook, with a chart of the curves."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.styles import Font

from .figure import UNITS, COLOURS

MOST_ROWS = 100_000
MOST_CURVES = 20
Row = Sequence[object]


def write_workbook(path: Path, sheets: Mapping[str, Sequence[Row]], chart_axes: Mapping[str, str] | None = None) -> None:
    """Every sheet starts with a row of headings. `chart_axes` names the axis of each sheet that gets a chart."""
    book = Workbook(write_only=True)
    for name, rows in sheets.items():
        if len(rows) > MOST_ROWS:
            raise ValueError(f"{len(rows)} rows are too many for Excel here. Use fewer points, or save as .csv.")
        sheet = book.create_sheet(name[:31])
        sheet.freeze_panes = "A2"
        for letter, heading in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", rows[0] if rows else ()):
            sheet.column_dimensions[letter].width = max(12, min(len(str(heading)) + 3, 40))
        for number, row in enumerate(rows):
            sheet.append([_cell(sheet, value, number == 0) for value in row])
        if axis := (chart_axes or {}).get(name):
            _add_chart(sheet, rows, axis)
    book.save(path)


def _cell(sheet: object, value: object, is_heading: bool) -> WriteOnlyCell:
    if isinstance(value, float) and not math.isfinite(value):
        value = None
    cell = WriteOnlyCell(sheet, value=value)
    if isinstance(value, str):
        cell.data_type = "s"  # Text that starts with "=" is text, not a formula.
    if is_heading:
        cell.font = Font(bold=True)
    return cell


def _add_chart(sheet: object, rows: Sequence[Row], axis: str) -> None:
    chart = ScatterChart(style=13, scatterStyle="lineMarker")
    chart.width, chart.height = 24, 12
    chart.x_axis.title = UNITS.get(axis, axis)
    chart.x_axis.delete = chart.y_axis.delete = False
    points = [row[0] for row in rows[1:]]
    if axis == "frequency" and min(points) > 0:
        chart.x_axis.scaling.logBase = 10
        chart.x_axis.scaling.min, chart.x_axis.scaling.max = min(points), max(points)
    chart.y_axis.crosses = chart.x_axis.crosses = "min"
    curves = [column for column, name in enumerate(rows[0], start=1) if column > 1 and not str(name).endswith("[deg]")]
    for number, column in enumerate(curves[:MOST_CURVES]):
        series = Series(Reference(sheet, min_col=column, min_row=2, max_row=len(rows)),
                        Reference(sheet, min_col=1, min_row=2, max_row=len(rows)), title=str(rows[0][column - 1]))
        series.marker.symbol, series.smooth = "none", False
        series.graphicalProperties.line.solidFill = COLOURS[number % len(COLOURS)][1:]
        series.graphicalProperties.line.width = 19050  # 1.5 point.
        chart.series.append(series)
    chart.legend.position, chart.legend.overlay = "b", False
    chart.x_axis.title.overlay = False
    last = len(rows[0])
    sheet.add_chart(chart, f"{chr(ord('A') + min(last + 1, 25))}2")
