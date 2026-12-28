# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Read a SPICE netlist into parts and models, and write it back."""

from __future__ import annotations

import re
from collections.abc import Container, Iterator, Mapping
from dataclasses import dataclass, field

from .numbers import read_number

GROUND = "0"


class NetlistError(ValueError):
    """The netlist cannot be read. The message names the line."""


@dataclass(frozen=True)
class Part:
    name: str
    nodes: tuple[str, ...]
    value: str  # Everything between the nodes and the parameters.
    parameters: Mapping[str, str] = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return self.name[0].upper()

    @property
    def text(self) -> str:
        extra = [f"{key}={value}" for key, value in self.parameters.items()]
        mark = "params:" if self.kind == "X" and extra else ""
        return " ".join(filter(None, [self.name, *self.nodes, self.value, mark, *extra]))


@dataclass(frozen=True)
class Model:
    name: str
    kind: str
    text: str


@dataclass(frozen=True)
class Subcircuit:
    name: str
    text: str


@dataclass(frozen=True)
class Circuit:
    title: str
    parts: tuple[Part, ...]
    models: tuple[Model, ...] = ()
    subcircuits: tuple[Subcircuit, ...] = ()
    settings: tuple[str, ...] = ()  # .param, .ic, .options, ...
    left_out: tuple[str, ...] = ()  # Analysis lines; the caller chooses those.
    numbers: Mapping[str, str] = field(default_factory=dict)  # Part numbers from the design file, by name in small letters.
    buses: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # Nets that share a bus on the sheet.
    sheet_names: Mapping[str, str] = field(default_factory=dict)  # `qt1` -> `T1`: a netlist wants the kind's letter first.
    sheet_notes: tuple[str, ...] = ()  # Where the drawing says something else than the circuit.
    replaced: tuple[str, ...] = ()  # What is read in another form than it has on the sheet.

    @property
    def nodes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(node for part in self.parts for node in part.nodes))

    @property
    def warnings(self) -> tuple[str, ...]:
        return tuple(_warnings(self))

    def part(self, name: str) -> Part:
        for part in self.parts:
            if part.name.lower() == name.lower():
                return part
        for part in self.parts:
            if self.on_sheet(part.name).lower() == name.lower():
                return part
        raise KeyError(f"There is no part '{name}' in the circuit.")

    def on_sheet(self, name: str) -> str:
        """The name that stands on the drawing."""
        return self.sheet_names.get(name.lower(), name)

    @property
    def text(self) -> str:
        lines = [f"* {' '.join(self.title.split())}", *self.settings, *(part.text for part in self.parts)]
        lines += [item.text for item in (*self.models, *self.subcircuits)]
        return "\n".join([*lines, ".end", ""])


# How many nodes each kind of part has, and what follows them.
NODE_COUNTS = {"R": 2, "C": 2, "L": 2, "V": 2, "I": 2, "D": 2, "B": 2, "F": 2, "H": 2, "E": 4, "G": 4, "S": 4, "J": 3, "M": 4, "K": 0}
VARIABLE_NODES = {"Q": (3, 4), "X": (1, None), "A": (1, None)}
FREE_TEXT = set("VIBEGFH")  # Keep what follows the nodes exactly as written.
SETTINGS = {".param", ".ic", ".nodeset", ".options", ".option", ".temp", ".global", ".func"}
ANALYSES = {".op", ".dc", ".ac", ".tran", ".noise", ".tf", ".sens", ".disto", ".four", ".pz", ".print", ".plot", ".probe", ".save", ".meas", ".measure"}
# Everything else is refused, because the simulator also knows commands that read and write files or start programs.
# Multisim itself writes `.mergenodes`, which joins two nodes of a block.
IN_BLOCKS = {".subckt", ".ends", ".model", ".params", ".if", ".elseif", ".else", ".endif", ".save", ".print", ".plot", ".probe", ".mergenodes"}
ONLY_NAMES = {".circuitparams"}  # Multisim lists which parameters it shows in a table. Their values stand in `.param` lines.
_FILE = re.compile(r"\b(\w+_)?file\s*=", re.I)


def read_netlist(text: str, real_parts: Container[str] = ()) -> Circuit:
    """`real_parts` are part numbers in capitals that need no model in the netlist."""
    lines = list(_whole_lines(text))
    title = "circuit"
    if lines and lines[0][0] == 1 and not lines[0][1].startswith("."):
        title = lines.pop(0)[1].lstrip("* ").strip() or title
    parts: list[tuple[int, str]] = []
    models, subcircuits, settings, left_out = [], [], [], []
    block: list[str] = []
    depth = 0  # A block can hold blocks of its own.
    for number, line in lines:
        if line.startswith("*"):
            continue
        if _FILE.search(line):
            raise NetlistError(f"Line {number}: a model or source that reads or writes a file is not supported.")
        word = line.split()[0].lower()
        if block or word == ".subckt":
            block.append(line)
            depth += (word == ".subckt") - (word == ".ends")
            if word.startswith(".") and word not in IN_BLOCKS | SETTINGS:
                raise NetlistError(f"Line {number}: {word} is not supported.")
            if depth == 0:
                subcircuits.append(Subcircuit(block[0].split()[1], "\n".join(block)))
                block = []
        elif not word.startswith("."):
            parts.append((number, line))
        elif word == ".end":
            break
        elif word == ".model":
            models.append(_model(number, line))
        elif word in SETTINGS:
            settings.append(line)
        elif word in ANALYSES:
            left_out.append(line)
        elif word in ONLY_NAMES:
            continue
        else:
            raise NetlistError(f"Line {number}: {word} is not supported.")
    if block:
        raise NetlistError(f"The subcircuit '{block[0].split()[1]}' has no .ends line.")
    names = {model.name.lower() for model in models}
    circuit = Circuit(
        title, tuple(_part(number, line, names) for number, line in parts),
        tuple(models), tuple(subcircuits), tuple(settings), tuple(left_out),
    )
    _check(circuit, real_parts)
    return circuit


def check_commands(text: str) -> None:
    """The last look before a netlist goes to the simulator, wherever its texts came from."""
    for line in text.splitlines():
        word = (line.split() or [""])[0].lower()
        if word.startswith("*#") or word.startswith(".") and word not in IN_BLOCKS | SETTINGS | {".end"}:
            raise NetlistError(f"The circuit holds a line that is not allowed in a netlist: '{line.strip()[:60]}'.")


_CHIP_MODEL = re.compile(r"\.model\s+\S+\s+d_chip\b", re.I)


def _whole_lines(text: str) -> Iterator[tuple[int, str]]:
    """Join `+` lines to the line they continue, and drop comments after `;`.

    The behaviour of a logic chip stands in quotes and keeps its lines. Anywhere else a quote mark means nothing.
    """
    held: tuple[int, str] | None = None
    in_block = False
    for number, raw in enumerate(text.splitlines(), 1):
        if in_block and held and _CHIP_MODEL.match(held[1]) and held[1].count('"') % 2:
            if raw.lstrip().startswith("."):
                raise NetlistError(f"Line {number}: {raw.split()[0]} is not supported.")
            held = (held[0], f"{held[1]}\n{raw}")
            continue
        line = raw if raw.lstrip().startswith("*") else raw.split(";")[0]
        line = line.strip()
        if line.startswith("+"):
            if held is None:
                raise NetlistError(f"Line {number}: there is no line to continue.")
            held = (held[0], f"{held[1]} {line[1:].strip()}")
        elif line and not (line.startswith("*") and number > 1):
            if held:
                yield held
            held = (number, line)
            low = line.lower()
            in_block = low.startswith(".subckt") or in_block and not low.startswith(".ends")
    if held:
        yield held


def _model(number: int, line: str) -> Model:
    match = re.match(r"\.model\s+(\S+)\s+(\w+)", line, re.I)
    if match is None:
        raise NetlistError(f"Line {number}: a .model line needs a name and a type.")
    return Model(match[1], match[2].upper(), line)


def _part(number: int, line: str, models: set[str]) -> Part:
    name, *rest = line.split()
    kind = name[0].upper()
    if kind not in NODE_COUNTS and kind not in VARIABLE_NODES:
        raise NetlistError(f"Line {number}: '{name}' is not a known kind of part.")
    if kind in FREE_TEXT:
        count = NODE_COUNTS[kind]
        if kind in "EG" and len(rest) > 2 and re.match(r"(poly|value|table|laplace)\b", rest[2], re.I):
            count = 2
        words, parameters = rest, {}
    else:
        tail = re.sub(r"\s*=\s*", "=", " ".join(rest)).split()
        words = [word for word in tail if "=" not in word and word.lower() != "params:"]
        parameters = dict(word.split("=", 1) for word in tail if "=" in word)
        count = _node_count(kind, words, models)
    if kind == "A" and any(mark in word for word in words for mark in "[]%~"):
        raise NetlistError(f"Line {number}: '{name}' uses grouped connections, which cannot be read yet.")
    needed = count + (0 if kind in "XVI" else 1)
    if len(words) < needed or count < 0:
        raise NetlistError(f"Line {number}: '{name}' has too few connections or no value.")
    return Part(name, tuple(words[:count]), " ".join(words[count:]), parameters)


def _node_count(kind: str, words: list[str], models: set[str]) -> int:
    if kind in "XA":
        return len(words) - 1  # The subcircuit or model comes last.
    if kind == "Q":  # The fourth connection, the substrate, is optional.
        named = [i for i in VARIABLE_NODES["Q"] if i < len(words) and words[i].lower() in models]
        return named[0] if named else 3
    return NODE_COUNTS[kind]


def _check(circuit: Circuit, real_parts: Container[str]) -> None:
    if not circuit.parts:
        raise NetlistError("The netlist has no parts.")
    seen: set[str] = set()
    for part in circuit.parts:
        if part.name.lower() in seen:
            raise NetlistError(f"The name '{part.name}' is used twice.")
        seen.add(part.name.lower())
    if GROUND not in circuit.nodes and not any(part.kind == "X" and part.value.lower().startswith("logic_") for part in circuit.parts):
        raise NetlistError("The circuit has no ground. Name one node 0.")
    for part in circuit.parts:
        if part.value.split()[:1] and part.value.split()[0].upper() in real_parts:
            continue
        _check_value(part, circuit)


# The simulator says nothing about a missing model and uses made-up values.
MODEL_KINDS = {"D": {"D"}, "Q": {"NPN", "PNP"}, "M": {"NMOS", "PMOS"}, "J": {"NJF", "PJF"}, "S": {"SW", "VSWITCH"}}


def _check_value(part: Part, circuit: Circuit) -> None:
    first = part.value.split()[0] if part.value else ""
    if part.kind == "X":
        if first.lower() not in {item.name.lower() for item in circuit.subcircuits}:
            raise NetlistError(f"{part.name} uses the subcircuit '{first}', which is not in the netlist.")
    elif part.kind in MODEL_KINDS or part.kind == "A":
        model = next((m for m in circuit.models if m.name.lower() == first.lower()), None)
        if model is None:
            raise NetlistError(f"{part.name} uses the model '{first}', which is not in the netlist.")
        if part.kind != "A" and model.kind not in MODEL_KINDS[part.kind]:
            raise NetlistError(f"{part.name} cannot use '{first}', which is a {model.kind} model.")
    elif part.kind in "RCL" and not first.startswith(("{", "'")):
        try:
            read_number(first)
        except ValueError:
            raise NetlistError(f"{part.name} has the value '{first}', which is not a number.") from None


def _is_zero(text: str) -> bool:
    try:
        return read_number(text) == 0
    except ValueError:
        return False


def _warnings(circuit: Circuit) -> Iterator[str]:
    yield from circuit.sheet_notes
    yield from circuit.replaced
    for part in circuit.parts:
        for node in part.nodes:
            if "_open_" in node.lower():  # Multisim's name for a pin without a wire.
                yield f"A pin of {part.name} is not connected ({node})."
    for part in circuit.parts:
        if part.kind == "I" and re.fullmatch(r"[\d.]+[munpf]?f?", part.value, re.I) and re.match(r"i(nf|c)", part.name, re.I):
            yield f"{part.name} is read as a current source. If it is a capacitor, its name must start with C."
    for part in circuit.parts:
        if part.kind == "R" and re.fullmatch(r"[\d.]+M(ohm|Ω)?", part.value):
            yield f"{part.name} = {part.value} means milliohm in a netlist. Write Meg for megaohm."
    for part in circuit.parts:
        start = part.parameters.get("ic", part.parameters.get("IC", ""))
        if part.kind in "CL" and start and not _is_zero(start):
            instead = f" Add a line `.ic v({part.nodes[0]})={start}` to start from there." if part.kind == "C" and part.nodes[1] == "0" else ""
            yield f"The start value of {part.name} (ic={start}) is not used: a transient starts from the DC operating point.{instead}"
    for model in circuit.models:
        if model.kind in ("NMOS", "PMOS"):
            missing = [key for key in ("VTO", "KP") if not re.search(rf"\b{key}\s*=", model.text, re.I)]
            level = re.search(r"\blevel\s*=\s*(\d+)", model.text, re.I)
            if missing and (level is None or int(level[1]) <= 3):
                yield f"Model {model.name} has no {' or '.join(missing)}, so the simulator's default is used."
