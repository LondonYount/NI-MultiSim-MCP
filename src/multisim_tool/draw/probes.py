# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Voltage probes on the wires, for somebody who runs the simulation inside Multisim.

Our own measuring needs none. A probe belongs to the wire its tip touches.
"""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Sequence
from typing import NamedTuple

from ..parts.template import PartError, Sheet
from .block import overlaps
from .shape import GRID, Box, Point

SHOWN = ("V", "V(p-p)", "V(dc)")  # What a probe shows while the simulation runs.
QUANTITIES = ("V", "V(p-p)", "V(dc)", "V(rms)", "V(freq)", "V(period)", "I", "I(p-p)", "I(dc)", "I(rms)", "I(freq)", "I(period)",
              "V(gain_DC)", "V(gain_AC)", "V(phase)", "I(gain_DC)", "I(gain_AC)", "I(phase)", "P", "P(avg)", "D", "D(freq)")
ANALYSES, IN_ANALYSES, YES = 23, {0, 1, 2, 3, 5, 6, 7, 8, 12, 13, 22}, 0x10000  # Which values other analyses may ask for.
WIDE, LINE = 85, 12  # Of the box with the values.
HIGH = LINE * len(SHOWN) + 6
ICON = (2, -25, 25, -2)  # The round sign, seen from the tip.
CENTER = (13, -15)
FONT = {"Height": "-9", "Width": "0", "Escapement": "0", "Orientation": "0", "Weight": "400", "Italic": "0", "Underline": "0",
        "StrikeOut": "0", "CharSet": "0", "OutPrecision": "0", "ClipPrecision": "0", "Quality": "0", "PitchAndFamily": "0",
        "FaceName": "&ASCArial"}


class Spot(NamedTuple):
    tip: Point
    box: Point | None  # Place of the box, counted from the round sign. Without room it is hidden.


def probe_spot(paths: Sequence[Sequence[Point]], busy: Sequence[Box]) -> Spot | None:
    """A place on these wires where the probe covers nothing: at a junction or corner if possible, else along a wire."""
    nodes = _nodes(paths)
    along = [tip for path in paths for ends in zip(path, path[1:]) for tip in _along(*ends)]
    free = [[tip for tip in tips if tip[1] + ICON[1] > 0 and not _covers(_icon(tip), busy)] for tips in (nodes, along)]
    offsets = [(x, y) for y in (10, 25, 40, -HIGH - 25) for x in (6, -WIDE - 32, -WIDE // 2, 30)]
    for pointer_too in (True, False):
        for tip, box in ((tip, box) for tips in free for box in offsets for tip in tips):
            place = box_at(tip, box)
            is_free = place[0] > 0 and place[1] > 0 and not _covers(place, busy)
            if is_free and not (pointer_too and _covers_any(_pointer(tip, place), busy)):
                return Spot(tip, box)
    return next((Spot(tips[0], None) for tips in free if tips), None)


def _nodes(paths: Sequence[Sequence[Point]]) -> list[Point]:
    """Junctions first, then corners."""
    ends = Counter(end for path in paths for end in (path[0], path[-1]))
    junctions = [end for end, wires in ends.items() if wires > 1]
    return [*junctions, *(corner for path in paths for corner in path[1:-1])]


def covered(spot: Spot) -> list[Box]:
    return [_icon(spot.tip), *([box_at(spot.tip, spot.box)] if spot.box else [])]


def box_at(tip: Point, offset: Point) -> Box:
    left, bottom = tip[0] + CENTER[0] + offset[0], tip[1] + CENTER[1] - offset[1]
    return (left, bottom - HIGH, left + WIDE, bottom)


def _icon(tip: Point) -> Box:
    return (tip[0] + ICON[0], tip[1] + ICON[1], tip[0] + ICON[2], tip[1] + ICON[3])


def _pointer(tip: Point, box: Box) -> list[Box]:
    """The thin line from the round sign to the nearest corner of the box, as small squares."""
    start = (tip[0] + CENTER[0], tip[1] + CENTER[1])
    corner = min(((x, y) for x in (box[0], box[2]) for y in (box[1], box[3])), key=lambda c: abs(c[0] - start[0]) + abs(c[1] - start[1]))
    steps = [i / 10 for i in range(3, 10)]
    dots = [(start[0] + (corner[0] - start[0]) * s, start[1] + (corner[1] - start[1]) * s) for s in steps]
    return [(x - 1, y - 1, x + 1, y + 1) for x, y in dots]


def _covers_any(boxes: Sequence[Box], busy: Sequence[Box]) -> bool:
    return any(_covers(box, busy) for box in boxes)


def _covers(box: Box, busy: Sequence[Box]) -> bool:
    return any(overlaps(box, other) for other in busy)


def _along(first: Point, last: Point) -> list[Point]:
    """Grid points inside a straight wire, the middle first."""
    steps = int(max(abs(last[0] - first[0]), abs(last[1] - first[1])) // GRID)
    points = [(first[0] + (last[0] - first[0]) * i / steps, first[1] + (last[1] - first[1]) * i / steps) for i in range(1, steps)]
    return sorted(points, key=lambda p: abs(p[0] - (first[0] + last[0]) / 2) + abs(p[1] - (first[1] + last[1]) / 2))


def write_probe(design: ET.Element, number: int, spot: Spot) -> None:
    """Put probe PR<number> on a wire."""
    sheet = Sheet(design)
    listed = sheet.circuit.find("CiCircuit/ProbeExts")
    if listed is None:
        raise PartError("This sheet cannot hold probes.")
    symbol = sheet.next_number() + 1
    record = str(symbol + 1)
    sheet.objects.append(_symbol(str(symbol), record, number, spot))
    sheet.records.append(_record(record, str(symbol), number, sheet.circuit.get("CiID", "")))
    ET.SubElement(listed, "Item", CiID=record)


def _symbol(symbol: str, record: str, number: int, spot: Spot) -> ET.Element:
    kind = "CIITProbeExtComponent"
    tip, (x, y) = spot.tip, spot.box or (0, 0)
    item = ET.Element("Item", ID=symbol, Class=kind)
    inner = ET.SubElement(item, kind, {
        "Class": kind, "instID": "0", "Stretchable": "1", "Moveable": "1", "LabelSelectable": "1", "Selectable": "1",
        "LockedPenColor": "0", "LockedBrushColor": "0", "Layer": "24", "PenColor": "0", "FgColor": "0", "BgColor": "11862015",
        "Transformer-M00": "1", "Transformer-M01": "0", "Transformer-M10": "0", "Transformer-M11": "1",
        "Transformer-M20": f"{tip[0]:g}", "Transformer-M21": f"{tip[1]:g}", "Hidden": "0", "UniqueID": str(number + 1),
        "Direction_perfer_H": "2", "Direction_perfer_V": "4", "Direction": "0", "Direction_original": "0", "Direction_latest": "3",
        "Position": "1", "InfoBoxText": "&ASC " + "  ".join(f"{name}: --" for name in SHOWN) + " ", "ShowInfo": "1" if spot.box else "0", "AutoResize": "1",
        "InfoBoxOffsetX": f"{x:g}", "InfoBoxOffsetY": f"{y:g}", **{f"Font-{name}": value for name, value in FONT.items()},
        "CiProbeExtComp": record,
    })
    settings = ET.SubElement(ET.SubElement(ET.SubElement(inner, "DefaultInstrumentProperties"), "CDataElementMap", Class="CDataElementMap"), "MapData")
    for key, kind_, value in (("NI_EWB_SIMULATION_ALLOW", "2", "1"), ("NI_EWB_DATABASEDATA_EXT", "5", _shown_values()),
                              ("NI_EWB_COMPHANDLE_EXT", "1", symbol),
                              ("IgnorAnalysisSettingDataFlag", "2", "4294967295"), ("AnalysisSettingDataFlag_DefaultInUnselected", "2", "0"),
                              ("NI_EWB_REALTED_ANALYSIS_DATA", "5", _analyses()),
                              ("InfoBoxSizeX", "1", str(WIDE)), ("InfoBoxSizeY", "1", str(HIGH))):
        ET.SubElement(ET.SubElement(settings, "Element", Key=f"&ASC{key}"), "CDataElement", Class="CDataElement", Type=kind_, Data=value)
    return item


def _analyses() -> str:
    return "&ASC" + "".join(f"{number | YES if number in IN_ANALYSES else number}[]_" for number in range(ANALYSES))


def _shown_values() -> str:
    """The list of quantities a probe knows, each with: shown, allowed, least, most, digits."""
    rows = []
    for name in QUANTITIES:
        shown, allowed = str(int(name in SHOWN)), str(int(name.startswith("V") and name != "V(period)"))
        least, most, digits = ("2.500000e+00", "2.500000e+00", "0") if name == "D" else ("1.000000e-03" if name.endswith("(freq)") and name != "D(freq)" else "1.000000e-12", "1.000000e+12", "3")
        rows.append("[]]_".join((f" {name}", shown, allowed, least, most, digits)))
    return "&ASC" + "[]_".join(("V2.0", str(len(rows)), *rows, "1", "1", "0", "0", "0", "0", ""))


def _record(record: str, symbol: str, number: int, circuit: str) -> ET.Element:
    kind = "CiProbeExtComp"
    item = ET.Element("Item", CiID=record, Class=kind)
    inner = ET.SubElement(item, kind, Class=kind, LocalName=f"&ASCPR{number}", SymCompID=symbol,
                          InstanceID="{" + str(uuid.uuid4()).upper() + "}", Circuit=circuit)
    attributes = ET.SubElement(inner, "Attributes")
    for _ in range(4):
        ET.SubElement(attributes, "Item")
    for values in ([""] * 7, [""] * 4 + ["&ASCPR%d"]):
        texts = ET.SubElement(ET.SubElement(ET.SubElement(attributes, "Item"), "CiaCollString", Class="CiaCollString"), "strings")
        for value in values:
            ET.SubElement(texts, "Item", Value=value)
    ET.SubElement(inner, "Ports")
    return item
