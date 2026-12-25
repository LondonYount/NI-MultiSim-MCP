# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""A measured circuit as an Excel workbook."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..netlist import Circuit
from ..simulate.excel import write_workbook
from ..simulate.save import rows_of
from .measure import Study

KINDS = {"R": "resistor", "C": "capacitor", "L": "inductor", "V": "voltage source", "I": "current source", "Q": "BJT", "M": "MOSFET",
         "J": "JFET", "D": "diode", "X": "block", "E": "controlled source", "G": "controlled source", "F": "controlled source", "H": "controlled source",
         "B": "formula source", "S": "switch", "A": "block"}
WORDS = {"v_per_v": "gain (V/V)", "db": "gain (dB)", "peak_v_per_v": "highest gain (V/V)", "peak_db": "highest gain (dB)", "at_hz": "measured at (Hz)", "phase_deg": "phase (degrees)", "low_3db_hz": "low cutoff (Hz)", "high_3db_hz": "high cutoff (Hz)", "peak_at_hz": "peak at (Hz)",
         "input_ohm": "input resistance (ohm)", "output_ohm": "output resistance (ohm)", "thd_percent": "distortion, THD (%)",
         "waveform_v_per_v": "gain of the waveform (V/V)"}
MOST_POINTS = 2000  # Of a curve in a workbook.


def _tables(study: Study) -> dict[str, list[list[Any]]]:
    its = study.summary
    tables = {
        "Gain": [["path", "quantity", "value"], *([path, WORDS.get(key, key), value] for path, numbers in its["gain"].items() for key, value in numbers.items() if isinstance(value, (int, float)))],
        "DC voltages": [["net", "V"], *([net, volts] for net, volts in its["dc_volts"].items())],
        "Currents": [["part", "A", "W"], *([name, found.get("a"), found.get("w")] for name, found in its["currents"].items())],
        "Transistors": _of_dicts("transistor", its["transistors"]),
        "Waveforms": _of_dicts("net", its.get("waveforms", {})),
        "Parts": parts_list(study.circuit),
    }
    return {name: rows for name, rows in tables.items() if len(rows) > 1}


def _of_dicts(name: str, items: Mapping[str, Mapping[str, Any]]) -> list[list[Any]]:
    keys = list(dict.fromkeys(key for its in items.values() for key, value in its.items() if not isinstance(value, (dict, list))))
    return [[name, *keys], *([item, *(its.get(key) for key in keys)] for item, its in items.items())]


def parts_list(circuit: Circuit) -> list[list[Any]]:
    """Equal parts share a row."""
    found: dict[tuple[str, str], list[str]] = {}
    for part in circuit.parts:
        value = " ".join([part.value.split("__")[0] if part.kind in "QMJD" else part.value, *(f"{key}={size}" for key, size in part.parameters.items() if key.upper() in "WL")])
        found.setdefault((KINDS.get(part.kind, part.kind), value.strip()), []).append(part.name)
    return [["parts", "kind", "value", "count"], *([", ".join(names), kind, value, len(names)] for (kind, value), names in found.items())]


def write_excel(study: Study, file: Path) -> None:
    sheets: dict[str, Sequence[Sequence[Any]]] = dict(_tables(study))
    axes = {}
    for kind, name in (("ac", "AC"), ("transient", "Transient")):
        if result := study.results.get(kind):
            rows = rows_of(result, _ends(study, result))
            step = -(-len(rows) // MOST_POINTS)
            sheets[name], axes[name] = [rows[0], *rows[1::step]], result.axis
    write_workbook(file, sheets, axes)


def _ends(study: Study, result: Any) -> dict[str, Sequence]:
    names = (f"V({net})" for net in dict.fromkeys([*study.roles.inputs, *study.roles.outputs]))
    return {name: result.traces[name] for name in names if name in result.traces} or {n: t for n, t in result.traces.items() if n.startswith("V(")}
