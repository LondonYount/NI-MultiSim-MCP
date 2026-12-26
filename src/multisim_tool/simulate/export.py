# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Get a clean netlist out of a Multisim design file."""

from __future__ import annotations

import re
import shutil
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from pathlib import Path

from ..connection import Multisim, MultisimError, MultisimLost, workspace
from ..files import DesignFileError, read_design
from ..netlist import Circuit, NetlistError, Part, Subcircuit, read_netlist, read_number, write_number
from ..parts.settings import ADJUSTABLE, changed_by_program, needs_settings, read_settings, set_block, with_states
from ..parts.shown import shown_values, wrong_labels
from ..parts.template import part_models, part_numbers, read_buses
from .logic import LOGIC, with_logic_blocks
from .unwrap import body, unwrapped, with_parameter_values

LOAD_SECONDS = 45  # Large designs need several seconds, more on a busy computer.
HUGE = 1e29  # Multisim puts 1e30 ohms across each capacitor.
_HALF = re.compile(r"r1 1 3 (\S+)/2 pwres temp=27\n\.model pwres r\(tc1=0 tc2=0 tnom=27\)\nr2 3 2 (\S+)/2", re.I)
_CAPACITOR = re.compile(r"r1 1 2 (\S+)\nc1 1 2 (\S+)(?:\s+ic=0)?", re.I)
_CURRENT_OF = re.compile(r"(\bi\(\s*)([^()\s,]+)", re.I)
_NO_DISTORTION = re.compile(r"\s+distof[12] 0 0(?=\s|$)", re.I)


def export_netlist(multisim: Multisim, design: str | Path) -> Circuit:
    """Read the parts, nets, values and models of any design Multisim can open.

    Works on a copy, so the design itself is never touched.
    """
    source = Path(design)
    if not source.is_file():
        raise FileNotFoundError(f"There is no file {source}.")
    _refuse_programmable_logic(source)
    with workspace() as folder:
        # A short name keeps Multisim's report in straight columns.
        copy = Path(folder, f"d{source.suffix}")
        shutil.copyfile(source, copy)
        multisim.ask("open", path=str(copy))
        try:
            nets, parts = read_report(multisim.ask("netlist_report"))
            parts += multisim.ask("parts")  # The report leaves out unconnected parts.
            listing = _listing(multisim, Path(folder))
            current = copy
            if source.suffix.lower() != ".ms14":  # Only the newest format can be read directly.
                current = Path(folder, "now.ms14")
                multisim.ask("save", path=str(current))
            file = read_design(current)
            settings = read_settings(file) if needs_settings(listing) else {}
        finally:
            multisim.ask("new")  # Let go of the copy.
    circuit = replace(clean_listing(with_states(listing, settings), source.stem, nets, parts), buses=read_buses(file))
    circuit = replace(circuit, numbers=part_numbers(file) | _chip_numbers(circuit, part_models(file)))
    circuit = replace(circuit, sheet_notes=wrong_labels(circuit.parts, shown_values(file), circuit.sheet_names))
    return _with_settings(circuit, settings, changed_by_program(file))


def _chip_numbers(circuit: Circuit, models: Mapping[str, tuple[str, str]]) -> dict[str, str]:
    """After parts were renumbered, a file can still hold old names, so a name may belong to another part. The model tells."""
    number_of = {model: number for model, number in models.values()}
    found = {}
    for part in circuit.parts:
        if part.kind != "X" or not (value := part.value.split()[0].lower()).startswith("logic_"):
            continue
        name, model = part.name[1:].lower(), value.removeprefix("logic_")
        its = models.get(name) or models.get(name[:-1])
        if model in number_of and (its is None or its[0] != model):
            found[name] = number_of[model]
    return found


def _refuse_programmable_logic(source: Path) -> None:
    """Multisim closes when its automation interface opens such a design."""
    if source.suffix.lower() == ".ms14" and any(item.get("Class") == "CPLDConnector" for item in read_design(source).iter("Item")):
        raise DesignFileError(f"{source.name} is a programmable logic (PLD) design. Multisim can only open those by hand, not through a tool.")


@dataclass(frozen=True)
class Connections:
    """What is joined to what. Works for every circuit, also for logic parts that have no readable netlist."""

    numbers: Mapping[str, str]
    nets: Mapping[str, tuple[str, ...]]  # Each net with its pins, such as `U1.CLK`.
    buses: Mapping[str, tuple[str, ...]]


def read_connections(multisim: Multisim, design: str | Path) -> Connections:
    source = Path(design)
    _refuse_programmable_logic(source)
    with workspace() as folder:
        copy, current = Path(folder, f"d{source.suffix}"), Path(folder, "now.ms14")
        shutil.copyfile(source, copy)
        multisim.ask("open", path=str(copy))
        try:
            rows = report_rows(multisim.ask("netlist_report"))
            multisim.ask("save", path=str(current))
        finally:
            multisim.ask("new")
        file = read_design(current)
    nets: dict[str, list[str]] = {}
    for net, part, pin in rows:
        nets.setdefault(net, []).append(f"{part}.{pin}")
    return Connections(part_numbers(file), {net: tuple(pins) for net, pins in nets.items()}, read_buses(file))


def _with_settings(circuit: Circuit, settings: Mapping[str, tuple[float, ...]], changing: Sequence[str]) -> Circuit:
    """Multisim's netlist leaves out how adjustable parts are set."""
    blocks = {f"{kind}{name}": setting for name, setting in settings.items() for kind in ADJUSTABLE}
    done = tuple(
        replace(block, text=set_block(block.text, blocks[its])) if (its := block.name.lower()) in blocks and not its.startswith("digital_source") else block
        for block in circuit.subcircuits)
    own = {f"{kind}{part.name[1:].lower()}": part.name[1:] for part in circuit.parts if part.kind == "X" for kind in ADJUSTABLE}
    unknown = [own[its] for block in circuit.subcircuits if (its := block.name.lower()) in own and its not in blocks]
    notes = [f"The setting of {', '.join(unknown)} could not be read from the file, so results that depend on it are wrong."] if unknown else []
    names = {part.name[1:].lower() for part in circuit.parts if part.kind == "X"}
    if moving := [name for name in changing if name.lower() in names]:
        notes.append(f"Multisim changes {', '.join(moving)} by a program of its own while it runs. Here they stay as they start, so results that depend on them can differ.")
    return replace(circuit, subcircuits=done, replaced=(*circuit.replaced, *notes))


def _listing(multisim: Multisim, folder: Path) -> str:
    script, log = folder / "list.txt", folder / "list.log"
    script.write_text("listing deck\n", "utf-8")
    trouble: MultisimError | None = None
    for _ in range(2):  # Listing fails once in a while without a reason. The second time it works.
        try:  # The simulator loads a design only when an analysis is started.
            multisim.ask("dc", outputs=["none"], seconds=LOAD_SECONDS)
        except MultisimLost:
            raise
        except MultisimError:
            pass  # Expected: there is no such output. The design is loaded now.
        try:
            text = multisim.ask("commands", file=str(script), log=str(log), seconds=LOAD_SECONDS)
        except MultisimLost:
            raise
        except MultisimError as error:
            trouble = error
            continue
        if ".end" in text:
            return text
    raise NetlistError("Multisim could not turn this design into a netlist.") from trouble


def read_report(report: str) -> tuple[list[str], list[str]]:
    """Net and part names, spelled as on the sheet."""
    rows = report_rows(report)
    return list(dict.fromkeys(net for net, _, _ in rows)), list(dict.fromkeys(part for _, part, _ in rows))


def report_rows(report: str) -> list[tuple[str, str, str]]:
    """Net, part and pin of every line in Multisim's netlist report."""
    if not report.strip():
        return []  # Nothing is connected yet.
    lines = report.splitlines()
    head = next((i for i, line in enumerate(lines) if re.match(r"Net\s+Sheet\s+Component", line)), None)
    if head is None:
        raise NetlistError("Multisim's netlist report could not be read.")
    sheet, component, pin = (lines[head].index(word) for word in ("Sheet", "Component", "Pin"))
    rows: list[tuple[str, str, str]] = []
    for line in lines[head + 1 :]:
        if not line.strip() or line.startswith("---"):
            continue
        cells = (line[:sheet].strip(), line[component:pin].strip(), line[pin:].strip())
        if cells[2] or not rows:
            rows.append(cells)
        else:  # A long name goes on in the next line, which has no pin.
            rows[-1] = (rows[-1][0] + cells[0], rows[-1][1] + cells[1], rows[-1][2])
    return rows


def clean_listing(text: str, title: str, nets: Iterable[str], parts: Iterable[str]) -> Circuit:
    lines = [line for line in _once(text.splitlines()) if line.strip() and not line.startswith("*")]
    start = next((i + 1 for i, line in enumerate(lines) if line.strip() == "listing deck"), 0)
    circuit = read_netlist("\n".join([f"* {title}", *with_logic_blocks(lines[start:])]))
    net_names = {name.lower(): name for name in nets}
    part_names = {name.lower(): name for name in parts}
    circuit, new_names = unwrapped(with_parameter_values(circuit), net_names, part_names)
    part_names |= new_names
    simple = {item.name.lower(): found for item in circuit.subcircuits if (found := _simple(item))}
    empty = {model.name.lower() for model in circuit.models if re.search(r"\sr\((\s*tc[12]=0)*\s*\)$", model.text, re.I)}
    merged = _without_chip_supplies(_without_helpers(circuit.parts))
    gone = {"0", *(node for part in circuit.parts for node in part.nodes)} - {node for part in merged for node in part.nodes if node != "0"}
    cleaned = tuple(_part(part, simple, empty, net_names, part_names) for part in merged)
    cleaned = _with_new_names(cleaned, {old.name.lower(): new.name for old, new in zip(merged, cleaned) if old.name.lower() != new.name.lower()})
    used = {part.value.lower() for part in cleaned if part.kind == "X"}
    known = set(part_names.values())
    sheet_names = {part.name.lower(): part.name[1:] for part in cleaned if part.kind != "X" and part.name not in known and part.name[1:] in known}
    return replace(
        circuit,
        parts=cleaned,
        settings=tuple(line for line in (_without_starts(line, gone) for line in circuit.settings) if line),
        sheet_names=sheet_names,
        models=tuple(model for model in circuit.models if model.name.lower() not in empty),
        subcircuits=tuple(s for s in circuit.subcircuits if s.name.lower() in used or s.name.lower() not in simple),
    )


def _without_starts(line: str, gone: Iterable[str]) -> str:
    """The simulator stops at once if a start voltage is given for ground or for a net that is not there."""
    words = line.split()
    if words[0].lower() not in (".ic", ".nodeset"):
        return line
    lost = {f"v({net.lower()})" for net in gone}
    kept = [word for word in words[1:] if word.lower().split("=")[0] not in lost]
    return " ".join([words[0], *kept]) if kept else ""


def _once(lines: Iterable[str]) -> Iterator[str]:
    """The simulator's log holds every line twice."""
    for line, repeats in groupby(lines):
        yield from [line] * ((len(list(repeats)) + 1) // 2)


def _simple(item: Subcircuit) -> tuple[str, str] | None:
    """Multisim wraps a plain resistor or capacitor in a subcircuit. Unwrap it."""
    text = body(item)
    if (half := _HALF.fullmatch(text)) and half[1] == half[2]:
        return "R", _tidy(half[1])
    if (capacitor := _CAPACITOR.fullmatch(text)) and float(capacitor[1]) >= HUGE:
        return "C", _tidy(capacitor[2])
    return None


def _tidy(value: str) -> str:
    """`0.0001` -> `100u`, unless that would change the value."""
    if "{" in value:
        return value  # A parameter, such as `{r}`.
    number = read_number(value)
    short = write_number(number)
    return short if abs(read_number(short) - number) <= 1e-9 * abs(number) else value


def _without_helpers(parts: Iterable[Part]) -> list[Part]:
    """Multisim ties some pins through 0 V sources of its own. Join those nets."""
    parts = list(parts)
    helpers = [part for part in parts if part.kind == "V" and ".pinvoltage" in part.name.lower()]
    joined = {part.nodes[1]: part.nodes[0] for part in helpers if re.fullmatch(r"dc 0(\.0*)?", part.value, re.I)}
    return [
        replace(part, nodes=tuple(joined.get(node, node) for node in part.nodes))
        for part in parts
        if not (part in helpers and part.nodes[1] in joined)
    ]


def _without_chip_supplies(parts: Sequence[Part]) -> list[Part]:
    """Logic chips have hidden supply pins that the netlist leaves out, so what feeds only those is left out too.

    The digital ground is 0.1 ohm away from the usual one. Here both are the same net.
    """
    if not any(part.kind == "X" and part.value.lower().startswith(LOGIC) for part in parts):
        return list(parts)
    grounds = {part.nodes[0] for part in parts if part.value.lower().startswith("dgnd__")}
    joined = [replace(part, nodes=tuple("0" if node in grounds else node for node in part.nodes)) for part in parts if not part.value.lower().startswith("dgnd__")]
    uses = Counter(node for part in joined for node in part.nodes)
    return [part for part in joined if not (part.kind == "V" and "dc" in part.value.lower().split() and "(" not in part.value
                                            and all(node == "0" or uses[node] == 1 for node in part.nodes))]


def _with_new_names(parts: Sequence[Part], new: Mapping[str, str]) -> tuple[Part, ...]:
    """Parts refer to each other: `i(vsense)` in a formula, the source that F and H look at, the inductors of K."""
    def in_formula(found: re.Match[str]) -> str:
        return found[1] + new.get(found[2].lower(), found[2])

    def value(part: Part) -> str:
        if part.kind in "FHK":
            return " ".join(new.get(word.lower(), word) for word in part.value.split(" "))
        return _CURRENT_OF.sub(in_formula, part.value) if part.kind in "BEG" else part.value

    return tuple(replace(part, value=value(part)) for part in parts) if new else tuple(parts)


def _part(
    part: Part,
    simple: Mapping[str, tuple[str, str]],
    empty: Iterable[str],
    nets: Mapping[str, str],
    parts: Mapping[str, str],
) -> Part:
    kind, value = simple.get(part.value.lower(), (part.kind, part.value)) if part.kind == "X" else (part.kind, part.value)
    if kind == "R" and value.lower().split()[-1] in empty:
        value = _tidy(value.split()[0])
        part = replace(part, parameters={k: v for k, v in part.parameters.items() if k.lower() != "temp"})
    # The listing puts the kind's letter in front of the name on the sheet.
    listed = part.name[1:]
    in_package = re.sub(r"_([a-z])$", r"\1", listed.lower())  # `U1A` on the sheet is `u1_a` in the listing.
    name = parts.get(listed.lower()) or parts.get(in_package) or listed
    return Part(
        name if name[:1].upper() == kind else f"{kind}{name}",
        tuple(nets.get(node.lower(), node) for node in part.nodes),
        _NO_DISTORTION.sub("", value),
        part.parameters,
    )
