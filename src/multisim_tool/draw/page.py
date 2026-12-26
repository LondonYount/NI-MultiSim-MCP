# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""The sheet: how large it has to be, and how its size is written into the design."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

_BORDER = (90, 100)  # Frame, title and the free space at the top left.
_PER_INCH = 96


@dataclass(frozen=True)
class Page:
    name: str
    width: int
    height: int

    @property
    def room(self) -> tuple[int, int]:
        """What a circuit can fill."""
        return self.width - _BORDER[0], self.height - _BORDER[1]


PAGES = (Page("A", 960, 720), Page("B", 1536, 960), Page("C", 2016, 1536), Page("D", 3168, 2016))


def page_for(width: float, height: float) -> Page:
    """The smallest sheet that holds the drawing, or else the largest there is."""
    return next((page for page in PAGES if width <= page.room[0] and height <= page.room[1]), PAGES[-1])


def set_page(design: ET.Element, page: Page) -> None:
    settings = {
        "Sheet Size": page.name, "Sheet Orientation": "Landscape", "Sheet Width": str(page.width), "Sheet Height": str(page.height),
        "Sheet Width In Inch": f"{page.width / _PER_INCH:g}", "Sheet Height In Inch": f"{page.height / _PER_INCH:g}"}
    for element in design.iter("Element"):
        name = element.get("Key", "").removeprefix("&ASC")
        if name in settings:
            element[0].set("Value", f"&ASC{settings[name]}")
