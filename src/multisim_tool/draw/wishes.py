# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Small corrections to a finished drawing, such as "R3 above U1"."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..parts.template import UPRIGHT, Turn
from .request import RequestError, Wanted
from .shape import GRID, Shape

BESIDE = ("left of", "right of", "above", "below", "level with", "in line with", "near")
TURNED = ("upright", "flat")
ROTATED = {  # How a part's (a, b, c, d) changes. The sheet's y axis points down.
    "flipped left to right": lambda a, b, c, d: (-a, b, -c, d), "flipped top to bottom": lambda a, b, c, d: (a, -b, c, -d),
    "rotated right": lambda a, b, c, d: (-b, a, -d, c), "rotated left": lambda a, b, c, d: (b, -a, d, -c),
    "rotated 180": lambda a, b, c, d: (-a, -b, -c, -d),
}
_SHORT = {"flipped": "flipped left to right", "flipped horizontally": "flipped left to right", "mirrored": "flipped left to right",
          "flipped vertically": "flipped top to bottom", "upside down": "flipped top to bottom",
          "rotated 90": "rotated right", "rotated clockwise": "rotated right", "rotated counterclockwise": "rotated left"}
APART = 4 * GRID  # Between the middles, for "left of" and the like.
NEAR = 14 * GRID
UNMET, PER_UNIT = 150.0, 0.6  # Price in the search.


@dataclass(frozen=True)
class Wish:
    part: str
    place: str
    other: str = ""
    turn: Turn | None = None  # For a flip or a rotation: how the part must stand in the end.

    @property
    def text(self) -> str:
        return " ".join(filter(None, (self.part, self.place, self.other)))


def read_wishes(moves: Sequence[Mapping[str, str]], parts: Sequence[Wanted], turns: Mapping[str, Turn] | None = None) -> list[Wish]:
    """`turns` says how each part stands now, because a flip or rotation starts from there."""
    now = dict(turns or {})
    names = {part.name.lower(): part for part in parts}

    def known(name: str) -> str:
        if name.strip().lower() not in names:
            raise RequestError(f"There is no part '{name}'. Parts: {', '.join(sorted(part.name for part in parts))}.")
        return names[name.strip().lower()].name

    found = []
    for move in moves:
        place = " ".join(str(move.get("place", "")).lower().replace("_", " ").split())
        place = _SHORT.get(place, place)
        if place not in (*BESIDE, *TURNED, *ROTATED):
            raise RequestError(f"Unknown place '{place}'. Use one of: {', '.join((*BESIDE, *TURNED, *ROTATED))}.")
        part = known(str(move.get("part", "")))
        other = known(str(move.get("other", ""))) if place in BESIDE else ""
        if part == other:
            raise RequestError(f"{part} cannot be placed beside itself.")
        if place in ROTATED:
            now[part] = ROTATED[place](*now.get(part, UPRIGHT))
            found = [*(wish for wish in found if wish.part != part or not wish.turn), Wish(part, place, turn=now[part])]
            continue
        if place in TURNED and len(names[part.lower()].nets) != 2:
            raise RequestError(f"Only parts with two pins can be made {place}. {part} has {len(names[part.lower()].nets)}.")
        found.append(Wish(part, place, other))
    return found


def shortfall(place: str, shape: Shape, spot: Sequence[float], other: Shape | None = None, other_spot: Sequence[float] = (0, 0)) -> float:
    """How far a wish is from being met, in drawing units. 0 when it is met."""
    if place in ROTATED:
        return 0.0  # The part is only offered that way.
    if place in TURNED:
        return 0.0 if (shape.upright if place == "upright" else not shape.upright) else APART
    (ax, ay), (bx, by) = _middle(shape, spot), _middle(other, other_spot)
    across, down = ax - bx, ay - by
    return {"left of": max(across + APART, 0.0), "right of": max(APART - across, 0.0), "above": max(down + APART, 0.0),
            "below": max(APART - down, 0.0), "level with": _more_than(GRID, down), "in line with": _more_than(GRID, across),
            "near": max(abs(across) + abs(down) - NEAR, 0.0)}[place]


def _more_than(least: float, distance: float) -> float:
    return abs(distance) if abs(distance) > least else 0.0


def _middle(shape: Shape, spot: Sequence[float]) -> tuple[float, float]:
    left, top, right, bottom = shape.body
    return spot[0] + (left + right) / 2, spot[1] + (top + bottom) / 2
