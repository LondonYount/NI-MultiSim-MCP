# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""How much room a part needs, where its wires leave, and where its text goes."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache

from ..parts.template import Template, Turn, UPRIGHT, move, turned_pins

GRID = 9
LINE_HEIGHT = 14
FONT_SIZE = 12
_GAP = 4  # Between a part and its text.
_WIDE = {**dict.fromkeys("mwMW@%Ω", 11), **dict.fromkeys("iljtf.,:;'!|() I", 4), **dict.fromkeys("-r", 5)}

LONGEST_PIN = 6  # Grid steps.
LARGE, PIN_NUMBER = 60, 14  # Large parts such as op-amps show a pin number under the pin.

Box = tuple[float, float, float, float]  # Left, top, right, bottom.
Point = tuple[float, float]


@dataclass(frozen=True)
class Shape:
    """One part in one orientation, measured from the corner of its pins."""

    pins: Mapping[str, Point]
    ways: Mapping[str, Point]  # The direction in which a wire leaves each pin.
    body: Box
    text: Box | None
    turn: Turn
    side: str
    width: float
    height: float

    @property
    def upright(self) -> bool:
        return self.height >= self.width


def text_width(text: str) -> float:
    return max((sum(_WIDE.get(c, 8 if c.isupper() else 7) for c in line) for line in text.split("\n")), default=0)


@lru_cache(maxsize=512)
def _drawn(symbol: str) -> Box:
    """The outline of a symbol without its pins and text, in its own drawing."""
    root = ET.fromstring(symbol)
    spots: list[Point] = []

    def visit(item: ET.Element, path: tuple[ET.Element, ...]) -> None:
        for child in item.findall("Objects/Item"):
            for shape in child:
                if "Text" in shape.tag or shape.tag == "CIITPinSymbolComp" or shape.get("Hidden") == "1":
                    continue
                if shape.get("pt0X") is not None and shape.get("pt1X") is not None:
                    x0, y0, x1, y1 = (float(shape.get(k, 0)) for k in ("pt0X", "pt0Y", "pt1X", "pt1Y"))
                    for corner in ((x0, y0), (x1, y1), (x0, y1), (x1, y0)):
                        spot = _moved(shape, corner)
                        for parent in reversed(path):
                            spot = _moved(parent, spot)
                        spots.append(spot)
                visit(shape, (*path, shape))

    visit(root[0], ())
    if not spots:
        return (0, 0, 0, 0)
    return (min(x for x, _ in spots), min(y for _, y in spots), max(x for x, _ in spots), max(y for _, y in spots))


def _moved(element: ET.Element, spot: Point) -> Point:
    return move(element, spot) if element.get("Transformer-M00") is not None else spot


def shape_of(template: Template, label: str, turn: Turn = UPRIGHT, side: str = "right") -> Shape:
    a, b, c, d = turn
    pins = turned_pins(template, turn)
    raw = [(a * (x + template.origin[0]) + c * (y + template.origin[1]),
            b * (x + template.origin[0]) + d * (y + template.origin[1])) for x, y in template.pins.values()]
    left, top = min(x for x, _ in raw), min(y for _, y in raw)
    x0, y0, x1, y1 = _drawn(template.symbol)
    corners = [(a * x + c * y - left, b * x + d * y - top) for x in (x0, x1) for y in (y0, y1)]
    body = (min(x for x, _ in corners), min(y for _, y in corners), max(x for x, _ in corners), max(y for _, y in corners))
    width, height = max(x for x, _ in pins.values()), max(y for _, y in pins.values())
    return Shape(pins, {name: _way(spot, body) for name, spot in pins.items()}, body,
                 _text_box(label, body, side), turn, side, width, height)


def _way(pin: Point, body: Box) -> Point:
    distance = {(-1, 0): body[0] - pin[0], (1, 0): pin[0] - body[2], (0, -1): body[1] - pin[1], (0, 1): pin[1] - body[3]}
    return max(distance, key=distance.get)  # type: ignore[arg-type]


def _text_box(label: str, body: Box, side: str) -> Box | None:
    if not label:
        return None
    wide, high = text_width(label), LINE_HEIGHT * len(label.split("\n"))
    middle_x, middle_y = (body[0] + body[2]) / 2, (body[1] + body[3]) / 2
    under = middle_y + _GAP + (PIN_NUMBER if body[3] - body[1] >= LARGE else 0)
    left, top = {
        "right": (body[2] + _GAP, middle_y - high / 2),
        "left": (body[0] - _GAP - wide, middle_y - high / 2),
        "above": (middle_x - wide / 2, body[1] - _GAP / 2 - high),
        "below": (middle_x - wide / 2, body[3] + _GAP / 2),
        "upper right": (body[2] + _GAP, body[1] - LINE_HEIGHT / 2),
        "upper left": (body[0] - _GAP - wide, body[1] - LINE_HEIGHT / 2),
        "lower right": (body[2] + _GAP, under),  # Under a pin in the middle.
        "lower left": (body[0] - _GAP - wide, under),
    }[side]
    return (left, top, left + wide, top + high)


def pin_lines(shape: Shape) -> dict[str, list[Point]]:
    """Grid points on each pin, from its tip to the outline of the part."""
    left, top, right, bottom = shape.body
    found = {}
    for pin, (x, y) in shape.pins.items():
        dx, dy = shape.ways[pin]
        cells = []
        while not (left <= x <= right and top <= y <= bottom) and len(cells) < LONGEST_PIN:
            cells.append((x, y))
            x, y = x - dx * GRID, y - dy * GRID
        found[pin] = cells
    return found


def label_lines(name: str, value: str | None) -> list[str]:
    return [line for line in (name, *(value or "").split("\n")) if line]


def write_labels(symbol: ET.Element, shape: Shape, corner: Point, name: str, value: str | None) -> None:
    """Put the name and value upright beside the turned part."""
    a, b, c, d = shape.turn
    shift = float(symbol.get("Transformer-M20", 0)), float(symbol.get("Transformer-M21", 0))
    text = shape.text or (0, 0, 0, 0)
    align = {"left": "2", "upper left": "2", "lower left": "2", "above": "1", "below": "1"}.get(shape.side, "0")
    x = corner[0] + {"0": text[0], "1": (text[0] + text[2]) / 2, "2": text[2]}[align]
    y = corner[1] + text[1]
    for kind, words, line in (("CIITSymTextCompName", name, 0), ("CIITSymTextCompValue", value, 1 if name else 0),
                              ("CIITVariableSymText", value, len(label_lines(name, value)) - 1)):
        found = next(symbol.iter(kind), None)
        if found is None:
            continue
        if words == "" or words is None:
            found.set("Hidden", "1")
        dx, dy = x - shift[0], y + line * LINE_HEIGHT - shift[1]
        # A turn is its own transpose undone: rows become columns.
        spot = (a * dx + b * dy, c * dx + d * dy)
        settings = {"M00": a, "M01": c, "M10": b, "M11": d, "M20": spot[0], "M21": spot[1]}
        for key, number in settings.items():
            found.set(f"Transformer-{key}", f"{number:g}")
        found.set("HorizontalAlign", align)
        found.set("VerticalAlign", "0")
        found.set("Font-Height", f"-{FONT_SIZE}")
        found.set("Font-Weight", "400")
        found.set("Font-FaceName", "&ASCArial")
