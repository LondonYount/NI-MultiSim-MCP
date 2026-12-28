# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""How results of the tools look: short answers, and files."""

from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..draw import Drawing, Wanted
from ..draw.request import GROUND
from ..files import read_design
from ..netlist import Circuit
from ..parts import Sheet
from ..parts.template import plain
from ..simulate import Result, decibels, save, wave
from ..study import Study

DIGITS = 4
MOST_VALUES = 40  # In an answer. Files hold everything.

_INSTRUMENT = re.compile(r"X[A-Z]{2}\d+")
_KIND, _FIRST = 17, 5000  # The attribute that tells what an instrument is. Lower numbers are ladder parts, whose names also start with X.
_SIZE_TEXT = re.compile(r"[WL]=[\d.]+[a-zA-Z]?")  # Written beside a MOSFET with every drawing.


def sheet_texts(file: Path) -> list[str]:
    """Free text on the first sheet, such as a title."""
    if file.suffix.lower() != ".ms14":
        return []
    texts = (item[0].get("Output", "").removeprefix("&ASC").strip() for item in Sheet(read_design(file)).objects
             if item.get("Class") == "CODTextComp" and len(item))
    return [text for text in texts if text and not _SIZE_TEXT.fullmatch(text)]


def instruments_on(file: Path) -> list[str]:
    """Names of the oscilloscopes, meters and other instruments, which Multisim's netlist report leaves out."""
    if file.suffix.lower() != ".ms14":
        return []
    return [name for name, component in Sheet(read_design(file)).components().items() if _INSTRUMENT.fullmatch(name) and _kind_number(component) >= _FIRST]


def _kind_number(component: ET.Element) -> int:
    attributes = component.findall("CiComponent/Attributes/Item")
    number = attributes[_KIND].find("CiaDOUBLE") if len(attributes) > _KIND else None
    return 0 if number is None else int(float(number.get("Double", "0")))


def named_connectors(file: Path, nets: Collection[str]) -> list[str]:
    """Nets that a sheet joins by connectors of the same name instead of a wire."""
    if file.suffix.lower() != ".ms14":
        return []
    seen = Counter(plain(item[0].get("LocalName", "")).lower() for item in read_design(file).iter("Item")
                   if item.get("Class") == "CiComponent" and len(item))
    return [net for net in sorted(nets) if net != GROUND and seen[net.lower()] > 1]


def tidy_numbers(value: Any) -> Any:
    """Four digits are plenty to read, and cost far less than sixteen."""
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None  # JSON has no infinity.
        return float(f"{value:.{DIGITS}g}")
    if isinstance(value, Mapping):
        return {key: tidy_numbers(item) for key, item in value.items()}
    return [tidy_numbers(item) for item in value]


def with_sheet_names(value: Any, circuit: Circuit) -> Any:
    """`QT1` -> `T1` wherever a part is named, also inside sentences."""
    if not circuit.sheet_names:
        return value
    listed = {part.name: circuit.on_sheet(part.name) for part in circuit.parts if part.name.lower() in circuit.sheet_names}
    pattern = re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, sorted(listed, key=len, reverse=True))) + r")(?!\w)")

    def renamed(item: Any) -> Any:
        if isinstance(item, str):
            return pattern.sub(lambda found: listed[found[0]], item)
        if isinstance(item, Mapping):
            return {renamed(key): renamed(its) for key, its in item.items()}
        return [renamed(each) for each in item] if isinstance(item, (list, tuple)) else item

    return renamed(value)


NOT_A_FLAW = ("crossings", "out_of_row")  # Often the better choice for a small circuit.


def layout_of(drawing: Drawing) -> dict[str, Any]:
    found = {"clean": not drawing.problems, "crossings": drawing.routes.crossings, "problems": list(drawing.problems)}
    if could := {name: list(parts) for name, parts in drawing.habits.items() if parts and name not in NOT_A_FLAW}:
        found["could_be_better"] = {name: len(parts) if name == "short_steps" else parts for name, parts in could.items()}
    if drawing.page.name != "A":
        found["sheet"] = drawing.page.name
    return found


def bias_of(result: Result) -> dict[str, float]:
    return {name[2:-1]: trace[0] for name, trace in result.traces.items() if name.startswith("V(")}


def by_pin(circuit: Circuit, volts: Mapping[str, float], parts: Sequence[Wanted]) -> dict[str, float]:
    """The rough drawing has Multisim's net names. Bring the voltages back to the names of the request."""
    lower = {net.lower(): value for net, value in volts.items()}
    drawn = {(part.name[1:] if part.kind == "X" else part.name).lower(): part for part in circuit.parts}
    found = {}
    for part, again in ((p, drawn.get(p.name.lower())) for p in parts):
        if again is None:
            continue
        for net, node in zip(from_netlist_order(part, again), again.nodes):
            if net and node.lower() in lower:
                found[net] = lower[node.lower()]
    return found


def from_netlist_order(part: Wanted, drawn: Any) -> list[str]:
    """The nets of a part in the order in which a netlist lists its pins."""
    if part.kind.endswith("current"):
        order: Sequence[str] = ("2", "1")
    elif drawn.kind in "RCLVD" and len(part.nets) == 2:
        order = tuple(part.nets) if drawn.kind == "D" else ("1", "2")
        order = ("A", "K") if "A" in part.nets else order
    else:
        order = {"Q": "CBE", "M": "DGS", "J": "DGS"}.get(drawn.kind, ())
    return [part.nets.get(pin, "") for pin in order]


def shown_part(part: Any, names_: Mapping[str, str]) -> dict[str, Any]:
    text = " ".join([part.value, *(f"{key}={value}" for key, value in part.parameters.items())])
    return {"nets": [names_.get(node, node) for node in part.nodes], "value": text}


def interesting(result: Result, roles: Any, nodes: Sequence[str]) -> dict[str, Sequence]:
    """Inputs and outputs of a sweep. For single values, everything outside the models."""
    on_sheet = {f"V({net})" for net in nodes}
    result = replace(result, traces={name: trace for name, trace in result.traces.items()
                                     if name in on_sheet or not name.startswith("V(")})
    if result.axis:
        wanted_nets = [f"V({net})" for net in dict.fromkeys([*roles.inputs, *roles.outputs])]
        found = {name: result.traces[name] for name in wanted_nets if name in result.traces}
        # Noise has no voltages of nets, only its own results.
        return found or {name: trace for name, trace in result.traces.items() if name.startswith("V(")} or dict(result.traces)
    return {name: trace for name, trace in result.traces.items() if "#" not in name}


def silent_ac(result: Result) -> list[str]:
    """Zeros everywhere look like a result."""
    is_silent = result.axis == "frequency" and all(isinstance(value, complex) and value == 0 for trace in result.traces.values() for value in trace)
    return ["No source has an AC size, so every result is 0. Give the input source one, such as `V1 in 0 ac 1`."] if is_silent else []


def trace_name(result: Result, net: str) -> str:
    result[net]  # Tells which names exist when this one does not.
    return next(name for name in result.traces if name.lower() in {net.lower(), f"v({net.lower()})"})


def without_gaps(value: Any) -> Any:
    """A missing number is no answer: JSON does not know NaN."""
    if isinstance(value, float) and value != value:
        return None
    if isinstance(value, dict):
        return {key: without_gaps(item) for key, item in value.items()}
    return [without_gaps(item) for item in value] if isinstance(value, list) else value


def digest(result: Result, shown: Mapping[str, Sequence], most: int = 0) -> dict[str, Any]:
    if not result.axis:
        sized = sorted(shown.items(), key=lambda item: -abs(item[1][0])) if len(shown) > MOST_VALUES * 3 else shown.items()
        return {name: abs(trace[0]) if isinstance(trace[0], complex) else trace[0] for name, trace in list(sized)[:MOST_VALUES * 3]}
    span = [result.points[0], result.points[-1]]
    found: dict[str, Any] = {result.axis: {"from": span[0], "to": span[1], "points": len(result.points)}}
    for name, trace in list(shown.items())[:most or MOST_VALUES]:
        if isinstance(trace[0], complex):
            sizes = [abs(value) for value in trace]
            top = max(range(len(sizes)), key=sizes.__getitem__)
            found[name] = {"peak": sizes[top], "peak_db": decibels(sizes[top]) if sizes[top] else None, "peak_at": result.points[top]}
        elif result.axis == "time":
            w = wave(result.points, trace)
            found[name] = {"lowest": w.lowest, "highest": w.highest, "peak_to_peak": w.peak_to_peak, "mean": w.mean, "rms": w.rms}
        else:
            found[name] = {"first": trace[0], "last": trace[-1], "lowest": min(trace), "highest": max(trace)}
    return found


# Files

def study_files(folder: Path, title: str, overwrite: bool) -> dict[str, Path]:
    base = re.sub(r'[<>:"/\\|?*]+', "_", title).strip() or "circuit"
    files = {kind: folder / f"{base}{ending}" for kind, ending in (
        ("report", ".measured.json"), ("netlist", ".cir"), ("ac", ".ac.csv"), ("ac_plot", ".ac.svg"),
        ("transient", ".transient.csv"), ("transient_plot", ".transient.svg"),
        ("ac_pdf", ".ac.pdf"), ("transient_pdf", ".transient.pdf"), ("excel", ".report.xlsx"))}
    if not overwrite and (there := next((file for file in files.values() if file.exists()), None)):
        raise FileExistsError(f"{there} already exists.")
    return files


def save_study(study: Study, files: Mapping[str, Path], overwrite: bool) -> dict[str, str]:
    write_text(files["report"], json.dumps(study.summary, indent=1, ensure_ascii=False), overwrite)
    write_text(files["netlist"], study.circuit.text, overwrite)
    written = ["report", "netlist"]
    ends = [f"V({net})" for net in dict.fromkeys([*study.roles.inputs, *study.roles.outputs])]
    for kind in ("ac", "transient"):
        if kind in study.results:
            result = study.results[kind]
            save(result, files[kind], [name for name in result.traces if name.startswith("V(")], overwrite)
            save(result, files[f"{kind}_plot"], ends, overwrite)
            written += [kind, f"{kind}_plot"]
    return {kind: str(files[kind]) for kind in written}


def write_text(target: Path, text: str, overwrite: bool) -> None:
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} already exists.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, "utf-8")
