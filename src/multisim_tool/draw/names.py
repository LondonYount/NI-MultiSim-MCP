# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Text beside the circuit: net names on their wires, a title and a comment."""

from __future__ import annotations

import re
import textwrap
import xml.etree.ElementTree as ET
from collections.abc import Collection, Iterator, Mapping, Sequence

from ..parts.template import Sheet
from .block import overlaps
from .request import RequestError
from .shape import FONT_SIZE, GRID, LINE_HEIGHT, Box, Point, text_width
from .wires import text_item

NOT_CHOSEN = re.compile(r"[n$_]*\d+|(net|node|n)[-_]?\d+", re.I)  # Names that a program gave.
HIGH = 14  # Of one line of text.
WIDEST, MOST_LINES = 110, 4  # Characters and lines of a comment.
LEFT, TITLE_AT, COMMENT_AT = 6 * GRID, 12, 36
FREE_ABOVE = 1  # Comment lines that fit without moving the circuit down.


def is_chosen(net: str) -> bool:
    """Whether a person named this net."""
    return not NOT_CHOSEN.fullmatch(net)


def comment_lines(text: str) -> list[str]:
    lines = [part for line in text.strip().splitlines() for part in (textwrap.wrap(line, WIDEST) or [""])]
    if len(lines) > MOST_LINES:
        raise RequestError(f"The comment is too long for the sheet: {len(lines)} lines, at most {MOST_LINES} of {WIDEST} characters fit.")
    return lines


def lowered(comment: Sequence[str]) -> int:
    """How far the circuit moves down to make room."""
    return max(len(comment) - FREE_ABOVE, 0) * 2 * GRID


def show_names(design: ET.Element) -> None:
    """Switch net names on for the sheet; each label then says itself whether it is hidden."""
    for setting in design.iterfind(".//CIITCircuitPrefs/Settings/Element[@Key='&ASCShow Node Names']/Item"):
        setting.set("Value", "&ASC2")


def write_size(design: ET.Element, size: str, room: Box, side: str) -> None:
    """The size of a MOSFET, under its name. Multisim does not show it, so this is ordinary text."""
    sheet = Sheet(design)
    for line, text in enumerate(size.split("\n"), start=1):
        x = room[2] - text_width(text) if side.endswith("left") else (room[0] + room[2] - text_width(text)) / 2 if side in ("above", "below") else room[0]
        sheet.objects.append(text_item(str(sheet.next_number() + 1), text, (x, room[1] + line * LINE_HEIGHT), FONT_SIZE))


def write_texts(design: ET.Element, title: str, comment: Sequence[str]) -> None:
    sheet = Sheet(design)
    lines = [(title, (LEFT, TITLE_AT), 18)] if title else []
    lines += [(line, (LEFT, COMMENT_AT + number * 2 * GRID), 13) for number, line in enumerate(comment) if line]
    for number, (text, spot, size) in enumerate(lines, sheet.next_number() + 1):
        sheet.objects.append(text_item(str(number), text, spot, size))


def name_spots(paths: Mapping[str, Sequence[Sequence[Point]]], taken: Sequence[Box], hidden: Collection[str] = (),
               other_wires: Sequence[Sequence[Point]] = ()) -> dict[str, Point]:
    """A free place beside its own wire for every net with a chosen name. Nets without room are left out."""
    every = [*(path for group in paths.values() for path in group), *other_wires]
    busy = [*taken, *(line_box(*ends) for path in every for ends in zip(path, path[1:]))]
    found: dict[str, Point] = {}
    for net, group in sorted(paths.items()):
        if net in hidden or not is_chosen(net):
            continue
        for x, y in _places(net, group):
            box = (x - 2, y, x + text_width(net) + 2, y + HIGH)
            if x > 0 and y > 0 and not any(overlaps(box, other) for other in busy):
                found[net] = (x, y)
                busy.append(box)
                break
    return found


def _places(net: str, paths: Sequence[Sequence[Point]]) -> Iterator[Point]:
    wide = text_width(net)
    lines = sorted((ends for path in paths for ends in zip(path, path[1:])), key=lambda ends: -abs(ends[0][0] - ends[1][0]) - abs(ends[0][1] - ends[1][1]))
    flat = [sorted(ends) for ends in lines if ends[0][1] == ends[1][1]]
    for (x1, y), (x2, _) in flat:  # Above the wire, from its middle outwards; then below.
        middle = (x1 + x2 - wide) / 2
        for lift in (-HIGH - 2, 1):
            for step in range(int(max(x2 - x1, wide) / GRID) + 1):
                for side in (1, -1):
                    if x1 - wide / 2 <= middle + side * step * GRID / 2 <= x2 - wide / 2:
                        yield middle + side * step * GRID / 2, y + lift
    for (x, y1), (_, y2) in (sorted(ends) for ends in lines if ends[0][0] == ends[1][0]):
        for step in range(int((y2 - y1) / GRID) + 1):
            yield x + 4, y1 + step * GRID - HIGH / 2
            yield x - wide - 4, y1 + step * GRID - HIGH / 2


def line_box(a: Point, b: Point) -> Box:
    return (min(a[0], b[0]) - 1, min(a[1], b[1]) - 1, max(a[0], b[0]) + 1, max(a[1], b[1]) + 1)


__all__ = ["comment_lines", "is_chosen", "lowered", "name_spots", "show_names", "write_texts"]
