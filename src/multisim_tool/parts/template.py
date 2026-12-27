# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Take a part out of one design and put it into another."""

from __future__ import annotations

import re
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import asdict, dataclass

CIRCUIT = "@circuit"
_TOKEN = re.compile(r"@\d+")
_ID_NAMES = ("ID", "CiID")


class PartError(ValueError):
    """A part cannot be read or placed."""


@dataclass(frozen=True)
class Template:
    """A part with neutral ID numbers, so it fits on any sheet."""

    symbol: str
    records: tuple[str, ...]  # The component first, then its pins and its model.
    pins: Mapping[str, tuple[float, float]]  # Where wires connect, from the first pin's corner.
    origin: tuple[float, float]  # That corner, in the symbol's own drawing.

    def as_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Template:
        return cls(
            str(data["symbol"]),
            tuple(data["records"]),
            {name: (float(x), float(y)) for name, (x, y) in dict(data["pins"]).items()},
            tuple(map(float, data["origin"])),
        )


class Sheet:
    """The first sheet of a design, with quick access to its records."""

    def __init__(self, design: ET.Element) -> None:
        diagram = next(design.iter("CIITDiagram"), None)
        objects = diagram.find("Components/CODComposite/Objects") if diagram is not None else None
        records = diagram.find("Elements") if diagram is not None else None
        if objects is None or records is None:
            raise PartError("The design has no sheet.")
        self.objects, self.records = objects, records
        self.referenced = diagram.find("Components/CODComposite/ReferencedComponents")
        circuit = next((item for item in records if item.get("Class") == "CiCircuit"), None)
        if circuit is None:
            raise PartError("The design has no circuit record.")
        self.circuit = circuit

    def record(self, number: str | None) -> ET.Element | None:
        return next((item for item in self.records if item.get("CiID") == number), None)

    def components(self) -> dict[str, ET.Element]:
        """Part records by their name on the sheet. The second gate of chip U1 is `U1B`, the first is `U1`."""
        drawn = {item[0].get("CiComponent"): item[0] for item in self.objects if len(item) and item[0].get("CiComponent")}
        found = {}
        for item in sorted(self.records, key=lambda its: its.get("CiID") not in drawn):  # What is drawn has the first right to a name.
            if item.get("Class") == "CiComponent":
                symbol = drawn.get(item.get("CiID"), {})
                # After parts were renumbered, the record still has the old name.
                name = plain(symbol.get("InstanceRefDes", "")) or plain(item[0].get("LocalName", ""))
                name += plain(symbol.get("IRSection", "")) if symbol.get("IRSectionID", "0") != "0" else ""
                while name in found:  # An old name that another part has now.
                    name += "'"
                found[name] = item
        return found

    def by_record(self) -> dict[str, ET.Element]:
        """Part records by the name in the record. Of several with the same name, the last one is current."""
        return {plain(item[0].get("LocalName", "")): item for item in self.records if item.get("Class") == "CiComponent"}

    def symbol(self, component: ET.Element) -> ET.Element | None:
        number = component.get("CiID")
        return next((item for item in self.objects if len(item) and item[0].get("CiComponent") == number), None)

    def next_number(self) -> int:
        used = (item.get(name, "0") for item in (*self.objects.iter(), *self.records.iter()) for name in _ID_NAMES)
        return max((int(number) for number in used if number.isdigit()), default=0) + 1


def plain(value: str) -> str:
    """`&ASCQ1` -> `Q1`."""
    return value[4:] if value.startswith("&ASC") else value


def database_name(component: ET.Element) -> str:
    """The part's name in Multisim's database, such as `2N3904`."""
    items = component.findall("CiComponent/Attributes/Item/CiaCollString/strings/Item")
    return plain(items[1].get("Value", "")) if len(items) > 1 else ""


def part_numbers(design: ET.Element) -> dict[str, str]:
    """The database name of every part on the sheet. The netlist only knows the model, which several parts share."""
    return {name.lower(): number for name, item in Sheet(design).components().items() if (number := database_name(item))}


def part_models(design: ET.Element) -> dict[str, tuple[str, str]]:
    """The name of each part's model, and the part's name in the database."""
    sheet = Sheet(design)
    found = {}
    for name, item in sheet.components().items():
        model = sheet.record(item[0].get("Model"))
        if model is not None and (number := database_name(item)):
            found[name.lower()] = plain(model[0].get("LocalName", "")).lower(), number
    return found


def read_buses(design: ET.Element) -> dict[str, tuple[str, ...]]:
    """The nets on each bus of a design. Pieces with the same name are one bus."""
    found: dict[str, dict[str, None]] = {}
    for bus in design.iter("CIITBusCompV8"):
        name = next((item.get("Value", "") for item in bus.iterfind("ElectricalObject/ModifierInfo/Element/Item")), "")
        lines = found.setdefault(plain(name), {})
        for element in bus.iterfind("MapBusLine2NetName/Element"):
            value = next((item.get("Value", "") for item in element), "")
            lines[plain(value) or plain(element.get("Key", ""))] = None
    return {name: tuple(lines) for name, lines in found.items() if lines}


def extract(sheet: Sheet, component: ET.Element) -> Template:
    record = component[0]
    symbol = sheet.symbol(component)
    if symbol is None:
        raise PartError(f"{plain(record.get('LocalName', ''))} has no symbol.")
    ports = [sheet.record(item.get("CiID")) for item in record.findall("Ports/Item")]
    model = sheet.record(record.get("Model")) if record.get("Model") else None
    # Every pin of a logic part names a second model, which joins it to ordinary nets.
    numbers = dict.fromkeys(port[0].get("Model") for port in ports if port is not None)
    of_pins = [its for number in numbers if number and (its := sheet.record(number)) is not None and its is not model]
    pieces = [_copy(piece) for piece in (symbol, component, *ports, model, *of_pins) if piece is not None]
    for piece in pieces:
        for name in ("ConnectList", "Nodes"):
            for holder in piece.iter(name):
                holder[:] = []
    _neutral_numbers(pieces, sheet.circuit.get("CiID", ""))
    texts = [ET.tostring(piece, encoding="unicode").strip() for piece in pieces]
    pins = _pins(pieces[0])
    if not pins:
        raise PartError(f"{plain(record.get('LocalName', ''))} has no pins.")
    left, top = min(x for x, _ in pins.values()), min(y for _, y in pins.values())
    return Template(
        texts[0], tuple(texts[1:]), {name: (x - left, y - top) for name, (x, y) in pins.items()}, (left, top)
    )


# How a part can be turned: the four numbers of its rotation and mirroring.
Turn = tuple[int, int, int, int]
UPRIGHT: Turn = (1, 0, 0, 1)
_BLUE = "16711680"  # Some of the source sheets draw parts in blue, others in black.


def turned_pins(template: Template, turn: Turn = UPRIGHT) -> dict[str, tuple[float, float]]:
    """Pin positions of a turned part, from their own top left corner."""
    (a, b, c, d) = turn
    spots = {name: (a * x + c * y, b * x + d * y) for name, (x, y) in template.pins.items()}
    left, top = min(x for x, _ in spots.values()), min(y for _, y in spots.values())
    return {name: (x - left, y - top) for name, (x, y) in spots.items()}


def place(design: ET.Element, template: Template, name: str, x: float, y: float,
          turn: Turn = UPRIGHT) -> ET.Element:
    """Add a part to the design. The top left corner of its turned pins lands on (x, y).

    Returns the drawn symbol.
    """
    sheet = Sheet(design)
    symbol = ET.fromstring(template.symbol)
    section = plain(symbol[0].get("IRSection", "")) if symbol[0].get("IRSectionID", "0") != "0" else ""
    if (name + section).lower() in (known.lower() for known in sheet.components()):
        raise PartError(f"There is already a part named {name}{section}.")
    records = [ET.fromstring(text) for text in template.records]
    records = _share_model(sheet, records)
    _real_numbers([symbol, *records], sheet.next_number(), sheet.circuit.get("CiID", ""))
    component = records[0][0]
    component.set("LocalName", f"&ASC{name}")
    symbol[0].set("InstanceRefDes", f"&ASC{name}")
    component.set("InstanceID", f"{{{str(uuid.uuid4()).upper()}}}")
    (a, b, c, d) = turn
    corners = [(px + template.origin[0], py + template.origin[1]) for px, py in template.pins.values()]
    shift = (x - min(a * px + c * py for px, py in corners), y - min(b * px + d * py for px, py in corners))
    for key, value in {"M00": a, "M01": b, "M10": c, "M11": d, "M20": shift[0], "M21": shift[1]}.items():
        symbol[0].set(f"Transformer-{key}", f"{value:g}")
    for label in symbol.iter("CIITSymTextCompName"):
        label.set("Output", f"&ASC{name}")
    for element in symbol.iter():
        for key in ("PenColor", "Pen-Color", "FgColor"):
            if element.get(key) == _BLUE:
                element.set(key, "0")
    sheet.objects.append(symbol)
    insert_at = list(sheet.records).index(sheet.circuit)
    for offset, record in enumerate(records):
        sheet.records.insert(insert_at + offset, record)
    if re.search(r"\d\D+$", name):
        _keep_name(design, name)
    circuit = sheet.circuit[0]
    ET.SubElement(circuit.find("Components"), "Item", CiID=records[0].get("CiID", ""))
    for record in records[1:]:
        if record.get("Class") == "CiModel":
            ET.SubElement(circuit.find("Models"), "Item", CiID=record.get("CiID", ""))
    return symbol[0]


def _keep_name(design: ET.Element, name: str) -> None:
    """Multisim cuts `V5V` down to `V5`, unless the file says that all of it is the name."""
    names = next(design.iter("CIRToInfoMap"), None)
    if names is None:
        return
    entry = ET.SubElement(names, "CIRToInfoMapItem", CIRKey=f"&ASC{name}")
    info = ET.SubElement(entry, "RefDesInfo", Class="CIITHierRefDesInfo", IRPrefix=f"&ASC{name}", IRNumber="-1",
                         Locked="0", IRSection="", IRSectionID="-1", SpiceTemplate="")
    data = ET.SubElement(info, "RefDesInfoData", Class="CIITHierRefDes", RefDesBufSize="0", RefDesStrSize="0",
                         RefDesCount="0", RefDes="", SectionBufSize="0", SectionStrSize="0", Section="&ASC(null)",
                         Prefix=f"&ASC{name}", Number="-1")
    ET.SubElement(data, "RefDesData")
    for empty in ("PinOrderCIR", "PinOrderIR", "PinNumbersCIR", "PinNumbersIR", "SharedPins"):
        ET.SubElement(info, empty)


def _copy(element: ET.Element) -> ET.Element:
    return ET.fromstring(ET.tostring(element, encoding="unicode"))


def _neutral_numbers(pieces: list[ET.Element], circuit: str) -> None:
    own = [e.get(n) for piece in pieces for e in piece.iter("Item") if len(e) for n in _ID_NAMES if e.get(n)]
    names = {number: f"@{i}" for i, number in enumerate(dict.fromkeys(own), 1)}
    names[circuit] = CIRCUIT
    for piece in pieces:
        for element in piece.iter():
            for key, value in element.attrib.items():
                if value in names and value != "0":
                    element.set(key, names[value])


def _real_numbers(pieces: list[ET.Element], first: int, circuit: str) -> None:
    for piece in pieces:
        for element in piece.iter():
            for key, value in element.attrib.items():
                if value == CIRCUIT:
                    element.set(key, circuit)
                elif _TOKEN.fullmatch(value):
                    element.set(key, str(first + int(value[1:])))


def _share_model(sheet: Sheet, records: list[ET.Element]) -> list[ET.Element]:
    """Parts with the same model use one copy of it."""
    there = {_model_key(item): item.get("CiID", "") for item in reversed(sheet.records) if item.get("Class") == "CiModel"}
    shared = {record.get("CiID"): there[key] for record in records if record.get("Class") == "CiModel" and (key := _model_key(record)) in there}
    kept = [record for record in records if record.get("CiID") not in shared]
    for record in kept:
        if record[0].get("Model") in shared:
            record[0].set("Model", shared[record[0].get("Model")])
    return kept


def _model_key(record: ET.Element) -> tuple[str, ...]:
    """Its name and its complete text. Two parts can have different models of the same name, and Multisim numbers those itself."""
    return record[0].get("LocalName", ""), *(" ".join(text.get("String", "").split()) for text in record.iter("CiaCString"))


def _pins(symbol: ET.Element) -> dict[str, tuple[float, float]]:
    pins = {}
    for pin in symbol.iter("CIITPinSymbolComp"):
        connector = next(pin.iter("CIITPinConnectorComp"), None)
        if connector is None:
            continue
        spot = (float(connector.get("ptCenterX", 0)), float(connector.get("ptCenterY", 0)))
        pins.setdefault(plain(pin.get("PinName", "")), move(pin, move(connector, spot)))
    return pins


def move(element: ET.Element, spot: tuple[float, float]) -> tuple[float, float]:
    """Apply an element's own position, rotation and mirroring to a point."""
    m00, m01, m10, m11, m20, m21 = (float(element.get(f"Transformer-M{n}", 0)) for n in ("00", "01", "10", "11", "20", "21"))
    x, y = spot
    return round(m00 * x + m10 * y + m20, 3), round(m01 * x + m11 * y + m21, 3)


def as_connector(template: Template, net: str) -> Template:
    """A named connector. All connectors with the same name are joined."""
    old = plain(ET.fromstring(template.records[0])[0].get("LocalName", ""))
    changed = []
    for text in (template.symbol, *template.records):
        element = ET.fromstring(text)
        for item in element.iter():
            for key, value in item.attrib.items():
                if value == f"&ASC{old}":
                    item.set(key, f"&ASC{net}")
        changed.append(ET.tostring(element, encoding="unicode"))
    return Template(changed[0], tuple(changed[1:]), template.pins, template.origin)


def simulation_pins(template: Template) -> list[str]:
    """Pin names in the order in which the simulator lists them."""
    line = next(ET.fromstring(template.records[0]).iter("CiaSpiceTmpltExprt"), None)
    text = plain(line.get("String", "")) if line is not None else ""
    lines = re.sub(r"\n\+", " ", text.replace("\r", "")).splitlines()
    first = next((text for text in lines if text.strip() and not text.startswith("*")), "")  # Comments drive the animation.
    if "%t:d%t;" not in first:
        return [name for name in re.findall(r"%t(\S+)", first) if name in template.pins]
    # A pin of a logic part has a second form, `%tA?%t:d%t;A`, for a net that other parts than logic use too.
    return [name for name in re.findall(r"%t([^\s?;:\]]+)\?", first) if name in template.pins]
