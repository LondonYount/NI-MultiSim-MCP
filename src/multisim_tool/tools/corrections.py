# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""The last look at a drawing: small corrections, and a log of them."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from ..draw import Drawing, RequestError, Wish
from ..draw.build import unmet
from ..parts.library import default_folder

FLAWS = {
    "far apart": "parts that belong together are far apart", "detour": "a wire takes a long way round",
    "unclear flow": "the signal path is hard to follow", "crossing": "wires cross without need",
    "crowded": "parts or text stand too close", "unusual": "a part does not stand where such circuits usually have it",
    "asked for": "the user wants it another way", "other": "anything else",
}
MOST_CORRECTIONS = 2  # For each drawing. After that the rest is reported, not polished.
COMES_BACK = 3  # Circuits with the same flaw before the summary points it out.


@dataclass(frozen=True)
class Made:
    """A drawing of this session with everything needed to draw it again."""

    request: Mapping[str, Any]
    drawing: Drawing
    fingerprint: str
    wishes: tuple[Wish, ...] = ()
    corrections: int = 0
    asked: bool = False  # The user asked for the next change, so it is done even if the drawing gets less tidy.


@dataclass
class Drawings:
    """The files drawn in this session. Files of the user are never in here."""

    _made: dict[str, Made] = field(default_factory=dict)

    def remember(self, file: Path, request: Mapping[str, Any], drawing: Drawing, wishes: Sequence[Wish] = (), corrections: int = 0) -> None:
        self._made[_key(file)] = Made(dict(request), drawing, fingerprint(file), tuple(wishes), corrections)

    def recall(self, file: Path, asked: bool = False) -> Made:
        made = self._made.get(_key(file))
        if made is None:
            raise RequestError(f"{file.name} was not drawn in this session. Redraw it with tidy_schematic first.")
        if not file.exists() or fingerprint(file) != made.fingerprint:
            raise RequestError(f"{file.name} was changed after it was drawn. A correction would lose that change. Redraw it with tidy_schematic instead.")
        if made.corrections >= MOST_CORRECTIONS and not asked:
            raise RequestError(f"{file.name} was corrected {MOST_CORRECTIONS} times already. Tell the user what is left.")
        return replace(made, asked=asked)

    def count_attempt(self, file: Path) -> None:
        made = self._made[_key(file)]
        self._made[_key(file)] = replace(made, corrections=made.corrections + 1)


class CorrectionLog:
    """One line of JSON for each correction. Stays on this computer."""

    def __init__(self, file: Path | None = None) -> None:
        self.file = file or default_folder().parent / "corrections.jsonl"

    def add(self, circuit: str, flaw: str, detail: str, moves: Sequence[Wish], result: str) -> None:
        line = {"when": datetime.now().isoformat(timespec="seconds"), "circuit": circuit, "flaw": flaw, "detail": detail,
                "moves": [wish.text for wish in moves], "result": result}
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with self.file.open("a", encoding="utf-8") as log:
            log.write(json.dumps(line, ensure_ascii=False) + "\n")

    def entries(self) -> list[dict[str, Any]]:
        if not self.file.exists():
            return []
        found = []
        for line in self.file.read_text(encoding="utf-8").splitlines():
            try:
                found.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # A line cut short by a crash.
        return found

    def summary(self) -> dict[str, Any]:
        entries = self.entries()
        circuits: dict[str, set[str]] = defaultdict(set)
        for entry in entries:
            circuits[entry["flaw"]].add(entry["circuit"])
        return {"log": str(self.file), "corrections": len(entries), "circuits_per_flaw": {flaw: len(names) for flaw, names in circuits.items()},
                "keeps_coming_back": sorted(flaw for flaw, names in circuits.items() if len(names) >= COMES_BACK and flaw != "asked for"),
                "latest": entries[-10:], "flaws": FLAWS}


def reason_to_refuse(old: Drawing, new: Drawing, wishes: Sequence[Wish], asked: bool = False) -> str:
    """A correction may not make the drawing worse, unless the user asked for it."""
    if missing := unmet(wishes, new.parts, new.placed):
        return f"No good drawing has {' and '.join(wish.text for wish in missing)}."
    if asked:
        return ""
    if len(new.problems) > len(old.problems):
        return f"It would cause: {' '.join(new.problems[:3])}"
    if new.routes.crossings > old.routes.crossings:
        return f"Wires would cross {new.routes.crossings} times instead of {old.routes.crossings}."
    return ""


def fingerprint(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()


def _key(file: Path) -> str:
    return str(file).lower()
