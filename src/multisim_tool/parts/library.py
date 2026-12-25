# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Templates made from the user's own Multisim, kept for next time."""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from ..connection import Multisim, MultisimError, MultisimLost, workspace
from ..files import read_design, write_xml
from ..netlist import with_least_resistance
from .added import LIKE, MakersModel, as_part
from .kinds import FAMILIES, KINDS, START, Seed, Swap
from .logic import CHIP, basic_place, is_basic_name, places_for
from .template import PartError, Sheet, Template, database_name, extract, place, plain

FORMAT = 2  # Raise this when templates must be made again.
MIDDLE = (400, 300)
IGBTS = "IGBT"  # The family whose models need a repair.


def default_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") or Path.home()
    return Path(base, "MultiSim MCP", "parts")


def samples_folder() -> Path:
    public = Path(os.environ.get("PUBLIC", "C:/Users/Public"), "Documents", "National Instruments")
    found = sorted(public.glob("Circuit Design Suite */samples"))
    if not found:
        raise PartError("Multisim's sample circuits are not installed, so there are no parts to start from.")
    return found[-1]


class Library:
    def __init__(self, multisim: Multisim, folder: Path | None = None, samples: Path | None = None) -> None:
        self._multisim = multisim
        self._folder = folder or default_folder()
        self._samples = samples
        self._ready: dict[str, Template] = {}
        self._added: dict[tuple[str, str], Template] = {}  # On trial, not kept yet.

    @property
    def multisim(self) -> Multisim:
        return self._multisim

    def get(self, kind: str, number: str = "") -> Template:
        """A basic part (`npn`) or a real one (`npn`, `2N3904`)."""
        kind = kind.strip().lower()
        if kind not in KINDS:
            raise PartError(f"Unknown kind of part '{kind}'. Known: {', '.join(KINDS)}.")
        if not number:
            source = KINDS[kind]
            return self._cached(kind, lambda: self._make(source))
        if (added := self._added.get((kind, number.upper()))) or (added := _load(self._added_file(kind, number))):
            return added
        if kind not in FAMILIES:
            raise PartError(f"A {kind} has no part numbers here. Leave the number out.")
        return self._cached(f"{kind} {number}", lambda: self._find(kind, number))

    def has(self, kind: str, number: str) -> bool:
        try:
            self.get(kind, number)
        except PartError:
            return False
        return True

    def make_added(self, kind: str, number: str, model: MakersModel) -> Template:
        return as_part(self.get(kind, LIKE[kind][0]), kind, number, model)

    @contextmanager
    def on_trial(self, kind: str, number: str, template: Template) -> Iterator[None]:
        self._added[kind, number.upper()] = template
        try:
            yield
        finally:
            del self._added[kind, number.upper()]

    def keep_added(self, kind: str, number: str, template: Template, source: str) -> Path:
        file = self._added_file(kind, number)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({**template.as_dict(), "kind": kind, "number": number, "source": source}), "utf-8")
        return file

    def added(self) -> dict[str, str]:
        """Number -> kind of every part somebody added."""
        found = [json.loads(file.read_text("utf-8")) for file in sorted((self._folder / "added").glob("*.json"))]
        return {its["number"]: its["kind"] for its in found}

    def _added_file(self, kind: str, number: str) -> Path:
        return self._folder / "added" / f"{re.sub(r'[^a-z0-9.-]+', '_', f'{kind} {number}'.lower())}.json"

    def blank(self) -> Path:
        """An empty design, made by Multisim itself."""
        file = self._folder / f"blank-{FORMAT}.ms14"
        if not file.is_file():
            file.parent.mkdir(parents=True, exist_ok=True)
            self._multisim.ask("new")
            self._multisim.ask("save", path=str(file))
        return file

    def _cached(self, name: str, make) -> Template:
        if name in self._ready:
            return self._ready[name]
        file = self._folder / f"{re.sub(r'[^a-z0-9.-]+', '_', name.lower())}-{FORMAT}.json"
        template = _load(file)
        if template is None:
            template = make()
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(template.as_dict()), "utf-8")
        self._ready[name] = template
        return template

    def _make(self, source: Seed | Swap) -> Template:
        return self._from_sample(source) if isinstance(source, Seed) else self._from_database(source)

    def _find(self, kind: str, number: str) -> Template:
        if kind == CHIP:
            return self._find_chip(number)
        for group, family in FAMILIES[kind]:
            try:
                return self._from_database(Swap(group, family, number))
            except PartError:
                continue
        families = " or ".join(family for _, family in FAMILIES[kind])
        raise PartError(f"Multisim's database has no {kind} named '{number}' in {families}.")

    def _find_chip(self, number: str) -> Template:
        places = [basic_place(number.upper())] if is_basic_name(number) else places_for(number)
        if not places:
            raise PartError(f"'{number}' is not a logic chip that can be looked up. Use a number such as 74LS00, 74HC163 or 4011.")
        for group, family, name in places:
            try:
                return self._from_database(Swap(group, family, name))
            except PartError:
                continue
        raise PartError(f"Multisim's database has no logic chip '{number}' in {places[0][1]}.")

    def _from_sample(self, seed: Seed) -> Template:
        file = next((self._samples or samples_folder()).rglob(seed.file), None)
        if file is None:
            raise PartError(f"The sample '{seed.file}' is not installed with Multisim.")
        with workspace() as folder:
            copy, current = Path(folder, "old.ms14"), Path(folder, "new.ms14")
            shutil.copyfile(file, copy)
            self._multisim.ask("open", path=str(copy))
            self._save_and_let_go(current)
            sheet = Sheet(read_design(current))
        for component in sheet.by_record().values():
            if seed.name in (database_name(component), plain(component[0].get("LocalName", ""))):
                if sheet.symbol(component) is not None:
                    return extract(sheet, component)
        raise PartError(f"The sample '{seed.file}' has no {seed.name}.")

    def _from_database(self, swap: Swap) -> Template:
        start = self.get(START)
        design = read_design(self.blank())
        place(design, start, "Q1", *MIDDLE)
        with workspace() as folder:
            before, after = Path(folder, "before.xml"), Path(folder, "after.ms14")
            write_xml(design, before)
            self._multisim.ask("open", path=str(before))
            try:
                self._multisim.ask("replace", part="Q1", group=swap.group, family=swap.family, name=swap.name)
            except MultisimLost as error:  # Multisim closes instead of saying "not found".
                raise PartError(f"Multisim's database has no '{swap.name}' in {swap.family}.") from error
            except MultisimError as error:
                raise PartError(f"Multisim cannot use '{swap.name}' from {swap.family}: {error}") from error
            self._save_and_let_go(after)
            sheet = Sheet(read_design(after))
        parts = [part for part in sheet.components().values() if sheet.symbol(part) is not None]
        if len(parts) != 1:
            raise PartError(f"'{swap.name}' did not turn into a single part.")
        template = extract(sheet, parts[0])
        if swap.family != IGBTS:
            return template
        return replace(template, records=tuple(map(with_least_resistance, template.records)))

    def _save_and_let_go(self, file: Path) -> None:
        self._multisim.ask("save", path=str(file))
        self._multisim.ask("new")


def _load(file: Path) -> Template | None:
    try:
        return Template.from_dict(json.loads(file.read_text("utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        return None  # Missing or damaged: make it again.
