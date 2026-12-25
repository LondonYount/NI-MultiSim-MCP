# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Write wires and nets into a design. Paths decide the look, nets the circuit."""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from ..parts.template import PartError, Sheet, move, plain

Point = tuple[float, float]
Pin = tuple[str, str]  # Part name, pin name.
Path = Sequence[Point]

WIRE_COLOR = "255"
_NODE_ITEMS = 32  # Multisim's own net records hold this many slots, mostly empty.


class WireError(ValueError):
    """The paths do not join the pins of a net."""


@dataclass(frozen=True)
class SheetPin:
    spot: Point
    connector: ET.Element  # Item of the drawn pin.
    port: ET.Element  # Item of the electrical pin.


def sheet_pins(sheet: Sheet) -> dict[Pin, SheetPin]:
    """Every pin on the sheet, with its position."""
    found = {}
    ports = {item.get("CiID"): item for item in sheet.records if item.get("Class") == "CiPort"}
    for name, component in sheet.components().items():
        symbol = sheet.symbol(component)
        if symbol is None:
            continue
        for pin in symbol.iter("CIITPinSymbolComp"):
            holder = next((i for i in pin.iter("Item") if i.get("Class") == "CIITPinConnectorComp" and len(i)), None)
            port = ports.get(pin.get("PortID"))
            if holder is None or port is None:
                continue
            center = (float(holder[0].get("ptCenterX", 0)), float(holder[0].get("ptCenterY", 0)))
            spot = move(symbol[0], move(pin, move(holder[0], center)))
            # A switch draws its pins again for each position. Only the first ones connect.
            found.setdefault((name, plain(pin.get("PinName", ""))), SheetPin(spot, holder, port))
    return found


@dataclass(frozen=True)
class Group:
    """Wires that touch each other. `taps` are the ends that lie on a bus."""

    pins: Sequence[Pin]
    paths: Sequence[Path]
    taps: Mapping[Point, ET.Element] = field(default_factory=dict)


def connect(design: ET.Element, net: str, pins: Iterable[Pin], paths: Sequence[Path], name_at: Point | None = None) -> None:
    """Draw one group of joined wires and make it a net.

    Paths must meet at their ends. Every pin must be at the end of a path.
    With `name_at` the name of the net is shown there.
    """
    connect_groups(design, net, [Group(list(pins), paths)], name_at)


def connect_groups(design: ET.Element, net: str, groups: Sequence[Group], name_at: Point | None = None) -> None:
    """Make one net of several groups of wires, which a bus joins."""
    sheet = Sheet(design)
    known = sheet_pins(sheet)
    members = {}
    for pin in (pin for group in groups for pin in group.pins):
        if pin not in known:
            raise PartError(f"{pin[0]} has no pin {pin[1]} on this sheet.")
        if len(known[pin].port.findall("CiPort/Nodes/Item")):
            raise WireError(f"{pin[0]} pin {pin[1]} is already connected.")
        members[pin] = known[pin]
    tidied = []
    for group in groups:
        paths = [_tidy(path) for path in group.paths]
        mine = {pin: members[pin] for pin in group.pins}
        _check_joined(net, mine, paths)
        at_pin = {place.spot: place.connector for place in mine.values()}
        tidied.append((paths, at_pin | {spot: holder for spot, holder in group.taps.items()}))
    _Writer(sheet, net, name_at).write(members, tidied)


def _tidy(path: Path) -> list[Point]:
    """Drop repeated points and points in the middle of a straight line."""
    points: list[Point] = []
    for point in path:
        if points and point == points[-1]:
            continue
        if points and point[0] != points[-1][0] and point[1] != points[-1][1]:
            raise WireError(f"A wire runs diagonally from {points[-1]} to {point}.")
        if len(points) > 1 and (points[-2][0] == points[-1][0] == point[0] or points[-2][1] == points[-1][1] == point[1]):
            points[-1] = point
        else:
            points.append(point)
    if len(points) < 2:
        raise WireError("A wire needs two different ends.")
    return points


def _check_joined(net: str, members: Mapping[Pin, SheetPin], paths: Sequence[Path]) -> None:
    if not paths:
        raise WireError(f"Net {net} has no wires.")
    ends = {end for path in paths for end in (path[0], path[-1])}
    for pin, place in members.items():
        if place.spot not in ends:
            raise WireError(f"No wire of net {net} ends at {pin[0]} pin {pin[1]}.")
    reached, waiting = set(), [paths[0][0]]
    while waiting:
        spot = waiting.pop()
        if spot not in reached:
            reached.add(spot)
            waiting += [p[-1] if p[0] == spot else p[0] for p in paths if spot in (p[0], p[-1])]
    if reached != ends:
        raise WireError(f"The wires of net {net} are in separate pieces.")


class _Writer:
    def __init__(self, sheet: Sheet, net: str, name_at: Point | None) -> None:
        self._sheet, self._net, self._next = sheet, net, sheet.next_number()
        self._name_at = name_at
        self._show = "0" if name_at is None else "1"

    def write(self, members: Mapping[Pin, SheetPin], groups: Sequence[tuple[Sequence[Path], Mapping[Point, ET.Element]]]) -> None:
        node = self._number()
        for paths, at_pin in groups:
            self._group(node, paths, at_pin)
        self._node(node, members.values())

    def _group(self, node: str, paths: Sequence[Path], at_pin: Mapping[Point, ET.Element]) -> None:
        label = self._number()
        ends: dict[Point, list[ET.Element]] = defaultdict(list)
        links = []
        for path in paths:
            tips = [self._end(spot) for spot in (path[0], path[-1])]
            for spot, tip in zip((path[0], path[-1]), tips):
                ends[spot].append(tip)
            links.append(self._link(path, [tip.get("ID", "") for tip in tips], node, label))
        for spot, tips in ends.items():
            joint = at_pin.get(spot)
            if joint is None:
                joint = self._junction(spot)
            for tip in tips:
                refer(joint[0].find("ConnectList"), tip)
                refer(tip[0].find("ConnectList"), joint)
        longest = max(paths, key=_length)
        self._sheet.objects.append(self._label(label, longest, links))
        self._sheet.objects.extend(links)

    def _number(self) -> str:
        self._next += 1
        return str(self._next)

    def _end(self, spot: Point) -> ET.Element:
        item = make_item("CODPinComp", self._number(), {
            **FLAGS, "Text": "", "Internal": "0", "CenterX": f"{spot[0]:g}", "CenterY": f"{spot[1]:g}", "Mobility": "1",
            "Pen-Style": "5", "Pen-Width": "1", "Pen-Color": "0", "Hidden": "0"})
        ET.SubElement(item[0], "ConnectList")
        self._sheet.referenced.append(item)
        return item

    def _junction(self, spot: Point) -> ET.Element:
        item = make_item("CODPinComp", self._number(), {
            **FLAGS, "Text": "", "Internal": "0", "CenterX": f"{spot[0]:g}", "CenterY": f"{spot[1]:g}", "Mobility": "0",
            "PenColor": WIRE_COLOR, **_PEN, **HERE, "Hidden": "0"})
        ET.SubElement(item[0], "ConnectList")
        self._sheet.objects.append(item)
        return item

    def _link(self, path: Path, tips: Sequence[str], node: str, label: str) -> ET.Element:
        item = make_item("CIITLinkComp", self._number(), {
            **FLAGS, "ArrowAtSource": "0", "ArrowAtTarget": "0", "LineHidden": "0", "PenColor": WIRE_COLOR,
            "FgColor": "0", "BgColor": "16777215", **_PEN, **HERE, "Hidden": "0", "ShowWhenNetSet": self._show,
            "Connect1": tips[0], "Connect2": tips[1], "IsElvisHiddenWireFlags": "0", "Node": node, "NodeText": label}, net=self._net)
        points = ET.Element("Points")
        points.extend(ET.Element("Item", X=f"{x:g}", Y=f"{y:g}") for x, y in path)
        item[0].insert(0, points)
        return item

    def _label(self, number: str, path: Path, links: Sequence[ET.Element]) -> ET.Element:
        (x1, y1), (x2, y2) = max(zip(path, path[1:]), key=_length)
        x, y = self._name_at or ((x1 + x2) / 2 + 2, (y1 + y2) / 2 - 14)
        spot = {"Transformer-M20": f"{x:g}", "Transformer-M21": f"{y:g}"}
        item = make_item("CODNodeTextComp", number, {
            **FLAGS, "Output": f"&ASC{self._net}", "PenColor": WIRE_COLOR, "FgColor": "0", "BgColor": "16777215", **font(13),
            **HERE, **spot, "Hidden": "0" if self._show == "1" else "1", "HorizontalAlign": "0", "VerticalAlign": "0", "KeepCurrentFont": "0"},
            electrical=False)
        holder = ET.SubElement(item[0], "Links")
        for link in links:
            refer(holder, link)
        return item

    def _node(self, number: str, members: Iterable[SheetPin]) -> None:
        item = ET.Element("Item", CiID=number, Class="CiNode")
        circuit = self._sheet.circuit
        node = ET.SubElement(item, "CiNode", Class="CiNode", LocalName=f"&ASC{self._net}", Circuit=circuit.get("CiID", ""))
        slots = ET.SubElement(node, "Attributes")
        slots.extend(ET.Element("Item") for _ in range(_NODE_ITEMS))
        ports = ET.SubElement(node, "Ports")
        for member in members:
            ET.SubElement(ports, "Item", CiID=member.port.get("CiID", ""))
            ET.SubElement(member.port.find("CiPort/Nodes"), "Item", CiID=number)
        records = self._sheet.records
        records.insert(list(records).index(circuit), item)
        ET.SubElement(circuit.find("CiCircuit/Nodes"), "Item", CiID=number)


FLAGS = {"instID": "0", "Stretchable": "1", "Moveable": "1", "LabelSelectable": "1", "Selectable": "1",
          "LockedPenColor": "0", "LockedBrushColor": "0", "Layer": "511"}
_PEN = {"Pen-Style": "0", "Pen-Width": "1", "Pen-Color": WIRE_COLOR}
HERE = {"Transformer-M00": "1", "Transformer-M01": "0", "Transformer-M10": "0", "Transformer-M11": "1",
         "Transformer-M20": "0", "Transformer-M21": "0"}


def make_item(kind: str, number: str, values: Mapping[str, str], electrical: bool = True, net: str = "") -> ET.Element:
    item = ET.Element("Item", ID=number, Class=kind)
    record = ET.SubElement(item, kind, {"Class": kind, **values})
    if electrical:
        extra = ET.SubElement(ET.SubElement(record, "ElectricalObject", HiddenName="0"), "ModifierInfo")
        if kind == "CIITLinkComp":
            # A net that is only a number was named by Multisim, any other by a person.
            chosen = not net.isdigit()
            element = ET.SubElement(extra, "Element", NetModifier=f"&ASCNI_EWB_NET_{'NAME' if chosen else 'AUTONAMED'}")
            ET.SubElement(element, "Item", Value=f"&ASC{net}" if chosen else "", Guid=f"{{{str(uuid.uuid4()).upper()}}}")
    return item


def text_item(number: str, text: str, spot: Point, size: int) -> ET.Element:
    """Free text on the sheet."""
    return make_item("CODTextComp", number, {
        **FLAGS, "Layer": "26", "Output": f"&ASC{text}", "PenColor": "0", "FgColor": "0", "BgColor": "16777215",
        **font(size, "700" if size > 14 else "400"),
        **HERE, "Transformer-M20": f"{spot[0]:g}", "Transformer-M21": f"{spot[1]:g}",
        "Hidden": "0", "HorizontalAlign": "0", "VerticalAlign": "0", "KeepCurrentFont": "0"}, electrical=False)


def font(size: int, weight: str = "400") -> dict[str, str]:
    """Text without a font is not drawn at all."""
    return {
        "Font-Height": f"-{size}", "Font-Width": "0", "Font-Escapement": "0", "Font-Orientation": "0", "Font-Weight": weight, "Font-Italic": "0",
        "Font-Underline": "0", "Font-StrikeOut": "0", "Font-CharSet": "0", "Font-OutPrecision": "3", "Font-ClipPrecision": "2",
        "Font-Quality": "1", "Font-PitchAndFamily": "34", "Font-FaceName": "&ASCArial"}


def refer(holder: ET.Element, target: ET.Element) -> None:
    ET.SubElement(holder, "Item", ID=target.get("ID", ""), Class=target.get("Class", ""))


def _length(path: Path) -> float:
    return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(path, path[1:]))
