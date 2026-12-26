# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Buses: one thick line for several nets, with a tap for every place that uses it."""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from math import ceil
from typing import NamedTuple

from ..parts.template import Sheet
from .arrange import Placed
from .request import GROUND, RequestError, Wanted
from .shape import GRID, Box, Point, text_width
from .wires import FLAGS, HERE, WIRE_COLOR, Group, Pin, connect_groups, font, make_item, refer

ROOM = 9 * GRID  # Between the circuit and the bus, for the wires.
NEAR = 6 * GRID  # Pins of one net at most this far apart are wired directly.
NAME_ROOM = 3 * GRID  # The straight end of a wire, beside which the net name stands.
APART = 3 * GRID  # From one tap to the next.
CLOSEST = 2 * GRID  # Where the pins themselves are this close. The name still fits between the wires.
_MARK = "\t"  # Joins a net and a tap number into one name for the router.
_NAME_SIZE = 12


@dataclass(frozen=True)
class Tap:
    net: str
    pins: tuple[Pin, ...]  # Pins close together share a tap.
    leads: tuple[tuple[Point, Point], ...]  # Where each pin is, and how its wire leaves.
    spot: Point  # Where the wire meets the tap. The other end lies on the bus.
    from_below: bool = False  # The pins stand under the bus.

    @property
    def way(self) -> int:
        """Which way the wire leaves the bus: up is negative."""
        return 1 if self.from_below else -1

    @property
    def end(self) -> Point:
        return self.spot[0] + GRID, self.spot[1] - self.way * GRID

    @property
    def start(self) -> Point:
        """The far end of the straight piece with the net name."""
        return self.spot[0], self.spot[1] + self.way * NAME_ROOM

    @property
    def text(self) -> Box:
        x, y = self.spot
        return (x + 3, min(y, self.start[1]), x + 13, max(y, self.start[1]))


@dataclass(frozen=True)
class BusLine:
    name: str
    nets: tuple[str, ...]
    taps: tuple[Tap, ...]
    left: float
    right: float
    y: float

    @property
    def box(self) -> Box:
        return (self.left, self.y - 1, self.right, self.y + 1)


def check_buses(buses: Mapping[str, Sequence[str]], parts: Sequence[Wanted], rails: Mapping[str, float]) -> None:
    nets = {net for part in parts for net in part.nets.values()}
    seen: set[str] = set()
    for name, lines in buses.items():
        if not name.strip() or name in nets:
            raise RequestError(f"'{name}' cannot be the name of a bus. Use a name that no net has.")
        if len(lines) < 2:
            raise RequestError(f"Bus {name} needs at least two nets.")
        for net in lines:
            if net not in nets:
                raise RequestError(f"Bus {name}: there is no net {net}. Nets: {', '.join(sorted(nets))}.")
            if net == GROUND or net in rails:
                raise RequestError(f"Bus {name}: {net} is a supply or ground. Those get their own symbols.")
            if net in seen:
                raise RequestError(f"Net {net} is listed twice in the buses.")
            seen.add(net)


def lay_out(buses: Mapping[str, Sequence[str]], parts: Sequence[Wanted], placed: Sequence[Placed], bottom: float,
            below: Collection[int] = ()) -> list[BusLine]:
    """One bus under the other, each tap as near as possible to its pin. The parts in `below` stand under the bus."""
    found = []
    y = bottom
    for name, nets in buses.items():
        y = height_under(y)
        taps: list[Tap] = []
        for from_below in (False, True):
            ends = [_End(net, (part.name, pin), (x + where.x, y0 + where.y), way) for number, (part, where) in enumerate(zip(parts, placed))
                    if (number in below) == from_below for net, pin, (x, y0), way in where.block.pins if net in nets]
            taps += _taps(nets, ends, y, from_below)
        left = min(tap.spot[0] for tap in taps) - GRID
        if any(tap.from_below for tap in taps):  # The name stands under the end of the bus.
            left -= GRID * ceil(text_width(name) / GRID)
        found.append(BusLine(name, tuple(nets), tuple(taps), left, max(tap.end[0] for tap in taps) + 2 * GRID, y))
    return found


def height_under(bottom: float) -> float:
    """Where the bus goes under parts that end there."""
    return GRID * round((bottom + ROOM) / GRID)


def _taps(nets: Sequence[str], ends: Sequence[_End], y: float, from_below: bool) -> list[Tap]:
    places = sorted((group for net in nets for group in _neighbours([end for end in ends if end.net == net])), key=_middle)
    taps, last = [], float("-inf")
    for group in places:
        straight = GRID * round(_middle(group) / GRID)
        last = straight if straight >= last + CLOSEST else last + APART
        spot = (last, y + GRID if from_below else y - GRID)
        taps.append(Tap(group[0].net, tuple(end.pin for end in group), tuple((end.spot, end.way) for end in group), spot, from_below))
    return taps


class _End(NamedTuple):
    net: str
    pin: Pin
    spot: Point
    way: Point


def _middle(group: Sequence[_End]) -> float:
    return sum(end.spot[0] + end.way[0] * GRID for end in group) / len(group)  # Straight below where the wire leaves.


def _neighbours(ends: Sequence[_End]) -> list[list[_End]]:
    groups: list[list[_End]] = []
    for end in ends:
        near = [g for g in groups if any(abs(end.spot[0] - o.spot[0]) + abs(end.spot[1] - o.spot[1]) <= NEAR for o in g)]
        groups = [g for g in groups if g not in near] + [[end, *(other for g in near for other in g)]]
    return groups


def wires_of(lines: Sequence[BusLine]) -> dict[str, list[tuple[Point, Point]]]:
    """What the router has to join: every tap with its pins."""
    return {f"{tap.net}{_MARK}{line.name}{number}": [*tap.leads, (tap.start, (0, tap.way))]
            for line in lines for number, tap in enumerate(line.taps)}


def is_tap_wire(net: str) -> bool:
    return _MARK in net


def write_bus(design: ET.Element, line: BusLine, paths: Mapping[str, list[list[Point]]]) -> None:
    sheet = Sheet(design)
    first = sheet.next_number() + 1
    numbers = iter(str(number) for number in range(first, first + 4 * len(line.taps) + 8))
    bus, label = next(numbers), next(numbers)
    ends = [_bus_end((x, line.y), next(numbers), bus) for x in (line.left, line.right)]
    entries = [_entry(tap, next(numbers), next(numbers), next(numbers)) for tap in line.taps]  # Last: new numbers count on from here.
    for entry in entries:
        sheet.objects.append(entry)
        refer(sheet.referenced, entry)
    sheet.referenced.extend(ends)
    text = make_item("CIITBusName", label, {
        **FLAGS, "Output": f"&ASC{line.name}", "PenColor": WIRE_COLOR, "FgColor": "0", "BgColor": "16777215", **font(_NAME_SIZE, "700"),
        **HERE, "Transformer-M20": f"{line.left:g}", "Transformer-M21": f"{line.y + 4:g}", "Hidden": "0", "HorizontalAlign": "0",
        "VerticalAlign": "0", "KeepCurrentFont": "0"}, electrical=False)
    sheet.objects.append(text)
    refer(sheet.referenced, text)
    sheet.objects.append(_bar(line, bus, label, entries, ends))

    keys = list(wires_of([line]))
    for net in line.nets:
        groups = [Group(tap.pins, _down_to(tap, paths[key]), {tap.spot: entry.find("CIITBusEntry/Objects/Item")})
                  for key, tap, entry in zip(keys, line.taps, entries) if tap.net == net]
        connect_groups(design, net, groups)


def _down_to(tap: Tap, paths: Sequence[Sequence[Point]]) -> list[list[Point]]:
    """Lengthen the wire past the net name, down to the tap."""
    ending = [path for path in paths if tap.start in (path[0], path[-1])]
    if len(ending) != 1:
        return [*map(list, paths), [tap.start, tap.spot]]
    longer = [*ending[0], tap.spot] if ending[0][-1] == tap.start else [tap.spot, *ending[0]]
    return [longer if path is ending[0] else list(path) for path in paths]


def _entry(tap: Tap, number: str, connector: str, stroke: str) -> ET.Element:
    x, y = tap.spot
    item = make_item("CIITBusEntry", number, {
        **FLAGS, "Stretchable": "0", "PenColor": WIRE_COLOR, "FgColor": WIRE_COLOR, **font(9), "Pen-Style": "0", "Pen-Width": "1",
        "Pen-Color": WIRE_COLOR, **HERE, "Transformer-M20": f"{x:g}", "Transformer-M21": f"{y:g}", "Hidden": "0", "Container": "0",
        "Type": "", "ToolTip": "", "Prompt": "", "UserDefinedLabelPos": "1", "LabelPos": "0", "HorizLabelPos": "0",
        "ConnectorAtStartPoint": "1", "StartX": "0", "StartY": "0", "EndX": f"{GRID}", "EndY": f"{-tap.way * GRID}", "ShowLabel": "1", "ShowNetName": "0"})
    _modifier(item, "BUS_ENTRY", tap.net)
    objects = ET.Element("Objects")
    pin = make_item("CIITPinConnectorComp", connector, {
        **FLAGS, "Text": "", "Internal": "0", "ptCenterX": "0", "ptCenterY": "0", "Mobility": "1", "Hidden": "0"})
    ET.SubElement(pin[0], "ConnectList")
    objects.append(pin)
    line = ET.SubElement(objects, "Item", ID=stroke, Class="CODLineComp")
    ET.SubElement(line, "CODLineComp", {
        "Class": "CODLineComp", **FLAGS, "ArrowAtSource": "0", "ArrowAtTarget": "0", "pt0X": "0", "pt0Y": "0", "pt1X": f"{GRID}",
        "pt1Y": f"{-tap.way * GRID}", "PenColor": "0", "FgColor": "0", "BgColor": "16777215", "Pen-Style": "0", "Pen-Width": "1",
        "Pen-Color": WIRE_COLOR, "Hidden": "0"})
    item[0].insert(0, objects)
    return item


def _bus_end(spot: Point, number: str, bus: str) -> ET.Element:
    item = make_item("CIITBusConnector", number, {
        **FLAGS, "Text": "", "Internal": "0", "CenterX": f"{spot[0]:g}", "CenterY": f"{spot[1]:g}", "Mobility": "2", "Pen-Style": "5",
        "Pen-Width": "1", "Pen-Color": "0", "Hidden": "0", "BusComp": bus})
    ET.SubElement(item[0], "ConnectList")
    return item


def _bar(line: BusLine, number: str, label: str, entries: Sequence[ET.Element], ends: Sequence[ET.Element]) -> ET.Element:
    item = make_item("CIITBusCompV8", number, {
        **FLAGS, "Stretchable": "0", "ArrowAtSource": "0", "ArrowAtTarget": "0", "PenColor": WIRE_COLOR, "FgColor": WIRE_COLOR,
        "BgColor": "16777215", "Pen-Style": "0", "Pen-Width": "3", "Pen-Color": WIRE_COLOR, "Hidden": "0", "BusLineMode": "1",
        "NameForBus": label, "BusConnector1": ends[0].get("ID", ""), "BusConnector2": ends[1].get("ID", "")})
    points = ET.Element("Points")
    points.extend(ET.Element("Item", X=f"{x:g}", Y=f"{line.y:g}") for x in (line.left, line.right))
    item[0].insert(0, points)
    _modifier(item, "VIRTUAL", line.name)
    lines = ET.SubElement(item[0], "MapBusLine2NetName")
    for net in line.nets:
        ET.SubElement(ET.SubElement(lines, "Element", Key=f"&ASC{net}"), "Item", Value="")
    holder = ET.SubElement(item[0], "BusEntries")
    for entry in entries:
        refer(holder, entry)
    return item


def _modifier(item: ET.Element, kind: str, name: str) -> None:
    element = ET.SubElement(item[0].find("ElectricalObject/ModifierInfo"), "Element", NetModifier=f"&ASCNI_EWB_NET_{kind}")
    ET.SubElement(element, "Item", Value=f"&ASC{name}", Guid=f"{{{str(uuid.uuid4()).upper()}}}")
