# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Run an analysis on a netlist in the hidden Multisim."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from ..connection import Multisim, MultisimError, MultisimLost, workspace
from ..netlist import Circuit, Part, check_commands, is_igbt, read_number, with_least_resistance
from .analyses import Analysis, OperatingPoint, Transient
from .joined import with_joined_chips
from .result import Result, read_result

# What to read from inside each kind of part at the operating point.
INSIDE = {
    "R": ("i", "p"),
    "D": ("id", "gd"),
    "Q": ("ic", "ib", "vbe", "vbc", "gm", "gpi", "go"),
    "M": ("id", "vgs", "vds", "vbs", "von", "vdsat", "gm", "gds"),
    "J": ("id", "vgs", "gm", "gds"),
}
PROBLEM = re.compile(r"error|no such|singular|not found|fail|abort|too small|can't|unknown|omitted", re.I)

IGNORED_TEMPERATURE = re.compile(r"^\.temp\s+(\S+).*$", re.I | re.M)  # Multisim skips this line without a word.
OWN_TEMPERATURE = re.compile(r"^(\.options?\b.*?)\btemp\s*=\s*\S+", re.I | re.M)
NOT_IN_COMMANDS = re.compile(r"[`<>|&;\"\\\s]")  # Signs that mean something else in a command.
VOLTAGE = re.compile(r"(\bv\()([^()]+)", re.I)  # `v(a)` and `v(a,b)`.
NOT_LOADED = "any circuits loaded"
REMEMBERED, LARGE = 40, 200_000  # Results, and the most numbers in one of them.
_recent: dict[tuple, Result] = {}
HUGE = 0.1  # Farad. Far above this the simulator may stop halfway.


class SimulationError(RuntimeError):
    """The simulator could not run the circuit. The message holds its reason."""


def simulate(
    multisim: Multisim,
    circuit: Circuit,
    analysis: Analysis,
    temperature: float | None = None,
    seconds: float = 60.0,
) -> Result:
    _check_names(circuit, analysis)
    commands = tuple(_with_safe_output(analysis, safe_names(circuit)).commands)
    inside = _inside(circuit) if isinstance(analysis, OperatingPoint) else []
    netlist_text, safe = prepared(circuit, temperature is None)
    if temperature is not None:
        netlist_text = with_line(netlist_text, f".options temp={temperature!r}")
    if not isinstance(analysis, OperatingPoint):
        netlist_text, commands = with_line(netlist_text, f".{commands[-1]}"), ("run",)
    same = (netlist_text, commands, tuple(inside))
    if same in _recent:
        return _with_our_names(_recent[same], circuit, safe)
    with workspace() as folder:
        netlist, script, log, raw = (Path(folder, n) for n in ("n.cir", "run.txt", "log.txt", "out.raw"))
        netlist.write_text(netlist_text, "utf-8")
        lines = [f'source "{netlist.as_posix()}"', "set filetype=ascii"]
        # Plots are numbered over the whole session, so start from none.
        lines.insert(0, "destroy all")
        lines += [f"save all {' '.join(inside)}"] if inside else []
        lines += [*commands, f'write "{raw.as_posix()}" all']
        script.write_text("\n".join(lines) + "\n", "utf-8")
        for _ in range(2):  # Multisim rarely forgets to load the file. Once more is enough.
            multisim.ask("new")
            try:
                said = multisim.ask(
                    "commands", wait_seconds=seconds + 15, file=str(script), log=str(log), seconds=seconds
                )
            except MultisimLost:
                raise  # Multisim closed. That says nothing about the circuit.
            except MultisimError as error:
                raise SimulationError(str(error)) from error
            problems = _problems(said)
            if NOT_LOADED not in problems:
                break
        if not raw.is_file():
            raise SimulationError(problems or "The simulator returned no result.")
        try:
            result = read_result(raw)
        except ValueError as error:
            raise SimulationError(problems or str(error)) from error
    if result.plot != analysis.plot or "omitted" in problems:
        raise SimulationError(problems or "The simulator did not run the analysis.")
    if isinstance(analysis, Transient) and result.points[-1] < 0.999 * analysis.duration:
        raise SimulationError(_stopped_early(circuit, result.points[-1], analysis.duration))
    _remember(same, result)
    return _with_our_names(result, circuit, safe)


def _remember(request: tuple, result: Result) -> None:
    """The simulator gives the same answer every time, and tuning asks many questions twice."""
    if len(result.points) * len(result.traces) > LARGE:
        return
    _recent[request] = result
    while len(_recent) > REMEMBERED:
        del _recent[next(iter(_recent))]


def _stopped_early(circuit: Circuit, reached: float, wanted_: float) -> str:
    """The simulator gives up without an error and leaves a waveform that is too short."""
    large = [part.name for part in circuit.parts if part.kind == "C" and _size(part) >= HUGE]
    hint = f" {', '.join(large)} may be too large for it: 10 mF works better than 1 F." if large else ""
    return f"The simulator stopped at {reached:.3g} s instead of {wanted_:.3g} s.{hint}"


def _size(part: Part) -> float:
    try:
        return read_number(part.value.split()[0])
    except (ValueError, IndexError):
        return 0.0


def prepared(circuit: Circuit, own_temperature: bool = True) -> tuple[str, dict[str, str]]:
    """The netlist as the simulator understands it, and the nets that got another name for that.

    A temperature in the netlist beats every later command, so leave it out when another one is wanted.
    """
    blocks = tuple(replace(block, text=with_least_resistance(block.text)) if is_igbt(block.name) else block for block in circuit.subcircuits)
    circuit = with_joined_chips(replace(circuit, subcircuits=blocks))
    safe = safe_names(circuit)
    text = IGNORED_TEMPERATURE.sub(r".options temp=\1", _renamed(circuit, safe).text)
    check_commands(text)
    return text if own_temperature else OWN_TEMPERATURE.sub(r"\1", text), safe


def with_line(netlist: str, line: str) -> str:
    """Add a line before the end.

    An analysis belongs there, followed by `run`: typed as a command, it silently ignores the temperature and most other options.
    """
    body, _, end = netlist.rstrip().rpartition("\n")
    if end.strip().lower() != ".end":
        raise ValueError("The netlist has no .end line.")
    return f"{body}\n{line}\n{end}\n"


def safe_names(circuit: Circuit) -> dict[str, str]:
    """The simulator misreads signs and letters outside ASCII in net names, such as `V+` and `α`. Give those a plain name."""
    odd = dict.fromkeys(node.lower() for node in circuit.nodes if not re.fullmatch(r"\w+", node, re.ASCII))
    return {name: f"odd_net_{number}" for number, name in enumerate(odd, 1)}


def _renamed(circuit: Circuit, safe: dict[str, str]) -> Circuit:
    if not safe:
        return circuit

    def in_text(text: str) -> str:
        return VOLTAGE.sub(lambda m: m[1] + ",".join(safe.get(net.strip().lower(), net) for net in m[2].split(",")), text)

    parts = tuple(
        replace(part, nodes=tuple(safe.get(node.lower(), node) for node in part.nodes), value=in_text(part.value))
        for part in circuit.parts
    )
    return replace(circuit, parts=parts, settings=tuple(map(in_text, circuit.settings)))


def _with_safe_output(analysis: Analysis, safe: dict[str, str]) -> Analysis:
    output = getattr(analysis, "output", None)
    return replace(analysis, output=safe[output.lower()]) if output and output.lower() in safe else analysis


def _check_names(circuit: Circuit, analysis: Analysis) -> None:
    """The simulator is vague about unknown names, so check them first."""
    nets = {name.lower() for name in circuit.nodes}
    sources = {part.name.lower() for part in circuit.parts if part.kind in "VI"}
    if odd := next((part.name for part in circuit.parts if NOT_IN_COMMANDS.search(part.name)), None):
        raise SimulationError(f"The simulator cannot work with the name '{odd}'. Rename the part, using letters, digits and _.")
    output, source = getattr(analysis, "output", None), getattr(analysis, "source", None)
    if output is not None and output.lower() not in nets:
        raise SimulationError(f"There is no net '{output}'. Nets: {', '.join(circuit.nodes)}.")
    if source is not None and source.lower() not in sources:
        raise SimulationError(f"There is no source '{source}' in the circuit.")


def _inside(circuit: Circuit) -> list[str]:
    return [f"@{part.name.lower()}[{key}]" for part in circuit.parts for key in INSIDE.get(part.kind, ())]


def _problems(said: str) -> str:
    lines = (line.strip() for line in said.splitlines())
    found = [
        line for line in lines
        if PROBLEM.search(line) and "constant plot" not in line
        and not line.startswith(("Command:", "source", "write", "User command"))
    ]
    return " ".join(dict.fromkeys(found))[:600]


def _with_our_names(result: Result, circuit: Circuit, safe: dict[str, str]) -> Result:
    """The simulator may change capitals; give back what the user wrote."""
    nets = {safe.get(name.lower(), name.lower()): name for name in circuit.nodes}
    parts = {part.name.lower(): part.name for part in circuit.parts}

    def rename(name: str) -> str:
        if inner := re.fullmatch(r"@([^\[]+)\[(\w+)\]", name):
            return f"{parts.get(inner[1].lower(), inner[1])}.{inner[2]}"
        if inner := re.fullmatch(r"P\((.+)\)", name):
            return f"{parts.get(inner[1].lower(), inner[1])}.p"
        if inner := re.fullmatch(r"([VI])\((.+)\)", name):
            known = nets if inner[1] == "V" else parts
            return f"{inner[1]}({known.get(inner[2].lower(), inner[2])})"
        return name

    return replace(
        result,
        axis=parts.get(result.axis.lower(), result.axis),
        traces={rename(name): trace for name, trace in result.traces.items()},
    )
