# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""The MCP server: a small set of tools for students working with Multisim."""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .. import __author__, __url__, __version__
from ..connection import remove_leftovers
from ..draw import helpers
from ..learn import lesson, overview
from .times import TimeLog
from .workbench import Workbench

INSTRUCTIONS = f"""Build, measure and simulate NI Multisim circuits (.ms14). Developed by {__author__}, {__url__}

- Measure or explain a schematic: measure_schematic. It finds inputs, outputs and analyses by itself.
- Build a common circuit by name, with or without targets: design_circuit. It calculates, builds, simulates and adjusts.
- Why does it not work, or miss a target: explain_circuit. Change it to meet a target, or set a value or transistor data such as W, L, beta or VT: tune_circuit.
- Flip, rotate or move parts on request: correct_drawing with the flaw "asked for".
- A real part that Multisim does not have: add_part. Ask the user before downloading its model.
- Build from a request or a picture: build_schematic, with a parts list or a netlist. Then look at the picture it returns.
- After building or redrawing, look at the picture once. If a reader would stumble over something, use correct_drawing,
  at most twice. Never change the circuit itself unless the user asks.
- Names: what the user says comes first, then what stands in the picture or file, copied exactly. Only what has no name
  gets a usual one, and the tools do that: leave the name of the part out and give the net a number.
- Theory, formulas and hand calculations, with or without a circuit: electronics_basics. Use its numbers instead of your own.
- One specific analysis: simulate_circuit. The effect of a part value or the temperature: sweep_circuit. Untidy file: tidy_schematic.
- Original files are never changed. Always give full paths. Existing files stay unless overwrite is true.
- Ground is always the net 0. In netlists M means milli and Meg means mega; in a parts list 1M means mega.
- Show students the numbers and the reason behind them, not only the result."""

server = MCPServer("MultiSim MCP", instructions=INSTRUCTIONS, version=__version__, log_level="WARNING")
times = TimeLog()
_lock = threading.Lock()  # There is one Multisim, so one request at a time.
_bench: Workbench | None = None


def _with_bench(work: Callable[[Workbench], dict[str, Any]]) -> dict[str, Any]:
    global _bench
    with _lock:
        _bench = _bench or Workbench()
        return _answered(lambda: work(_bench))


def _answered(work: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return work()
    except KeyError as error:
        raise ToolError(str(error.args[0]) if error.args else "Not found.") from error
    except (RuntimeError, ValueError, OSError) as error:  # All our own errors are one of these.
        raise ToolError(str(error)) from error


def _tool(function: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    @functools.wraps(function)
    def timed(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return times.timed(function.__name__, lambda: function(*args, **kwargs))

    server.tool(structured_output=False)(timed)
    _refuse_unknown_names(function.__name__)
    return function


def _refuse_unknown_names(tool_name: str) -> None:
    """Without this, a misspelled argument is ignored and the answer looks right."""
    tool = server._tool_manager.get_tool(tool_name)
    model = tool.fn_metadata.arg_model
    model.model_config["extra"] = "forbid"
    model.model_rebuild(force=True)
    tool.parameters["additionalProperties"] = False


@_tool
def list_parts(kind: str = "") -> dict[str, Any]:
    """List the kinds of parts and their value names. Give a kind to get its pins, defaults and common part numbers.

    Give the number of a logic chip, such as "74LS163", to get its pins.
    """
    return _with_bench(lambda bench: bench.part_kinds(kind))


@_tool
def add_part(kind: str, number: str, model: str, pins: list[str] | None = None, source: str = "", overwrite: bool = False) -> dict[str, Any]:
    """Add a real part that Multisim does not have, from its maker's SPICE model. Then use it by number everywhere.

    First look whether Multisim has the part or a close one: other tools say when a number is missing. If not, offer to look for the
    model on the maker's own website, and ask before downloading. `model` is the full path of the text file, or the text itself.
    `kind`: npn, pnp, nmos, pmos, diode, zener or op-amp. `pins`: for a .SUBCKT, the pin behind each of its nodes in order, such as
    ["D", "G", "S"] or ["IN+", "IN-", "VS+", "VS-", "OUT"]; the file says it in a comment. `source`: where the model came from.
    The part is tried out first. Compare `measured` with the data sheet. Models belong to their makers: never publish them.
    """
    return _with_bench(lambda bench: bench.add_part(kind, number, model, pins or (), source, overwrite))


@_tool
def build_schematic(
    file: str, parts: list[dict[str, Any]] | None = None, netlist: str = "", title: str = "", comment: str = "",
    buses: dict[str, list[str]] | None = None, one_rail_per_voltage: bool = True, usual_names: bool = True,
    probes: list[str] | None = None, connectors: list[str] | None = None, overwrite: bool = False
) -> dict[str, Any]:
    """Draw a clean schematic, check it with Multisim and save it as .ms14 with a .png picture.

    Give either `netlist` (SPICE text; common numbers such as 2N3904 need no model) or `parts`, a list of
    {"name": "Q1", "kind": "npn", "nets": {"C": "out", "B": "base", "E": "0"}, "number": "2N3904"} or
    {"name": "R1", "kind": "resistor", "nets": {"1": "in", "2": "out"}, "values": {"resistance": "4.7k"}}.
    Logic: {"name": "U1", "kind": "nand gate", "nets": {"A": "a", "B": "b", "Y": "y"}}, flip-flops D CLK Q ~Q (J K, T, S R; SET and RESET
    are high-active and may be left out), or a real chip {"name": "U1", "kind": "logic chip", "number": "74LS00", "nets": {"1A": "a", "1B": "b", "1Y": "y"}}.
    Its gates become U1A, U1B and so on. An open logic input counts as low, so wire the unused inputs of a real chip.
    Pins: 1 and 2 (1 is plus), diodes A K, BJT C B E, MOSFET D G S, op-amp IN+ IN- OUT. Others: list_parts.
    When a picture or task gives data of a transistor or diode instead of a part number, use "model" with SPICE parameters:
    beta = 100 is {"BF": 100}; a MOSFET with Vt = 1.2 V and k'W/L = 2 mA/V^2 is {"VTO": 1.2, "KP": 0.002} (VTO is negative for PMOS).
    A capacitor marked infinite: {"capacitance": "infinite"}. Controlled sources: OUT+ OUT- IN+ IN-; the current enters at OUT+.
    Values left out get a default. Names, values and net names are kept as given. Leave `name` out when nobody chose one:
    the part gets its usual name (RC, RB1, Cin). Inputs, outputs and supplies with only a number become in, out, VCC, VEE,
    unless `usual_names=False`; use that when the numbers stand in the picture.
    `title` and `comment` are written above the circuit. Net names you choose are shown on the wires.
    `probes` lists nets that get a voltage probe, for a user who runs the simulation in Multisim. Our own tools need none.
    When the answer has `check_values` and the values came from a picture: look at those again, and ask the user if in doubt.
    Never change them silently. Ignore it for values the user typed.
    `connectors` lists nets that two circuits share, such as ["Ix"]: they are drawn apart, each with a connector of that name.
    Use it when the picture shows the circuits that way.
    `buses` draws nets as one thick line, such as {"DATA": ["d0", "d1", "d2"]}.
    Supplies of the same voltage become one source and one rail, with a note. `one_rail_per_voltage=False` keeps each.
    """
    return _with_bench(lambda bench: bench.build(file, parts or (), netlist, overwrite, title, comment, buses, one_rail_per_voltage, usual_names, probes or (), connectors or ()))


@_tool
def design_circuit(
    circuit: str = "",
    file: str = "",
    targets: dict[str, Any] | None = None,
    values: dict[str, Any] | None = None,
    rename: dict[str, str] | None = None,
    title: str = "",
    comment: str = "",
    probes: list[str] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Design a common circuit from its name, such as "common emitter", "bridge rectifier", "active low pass" or "555 oscillator".

    Without `circuit`: list all circuits. Without `file`: only its targets and the calculation, step by step.
    With `file` (.ms14): also draws it, simulates it, adjusts it and reports each target as met or not.
    `targets` are optional, such as {"gain": "40 dB", "supply": "12 V", "load": 100, "transistors": 2}. Gain in V/V or dB.
    `values` fixes parts, such as {"R1": "4.7k"}. `rename` gives parts and nets other names, such as {"out": "Vout"}.
    `title` and `comment` are written above the circuit. `probes` as in build_schematic, such as ["in", "out"].
    Tell the user which targets were assumed, and explain the calculation in your own words.
    """
    return _with_bench(lambda bench: bench.design(circuit, file, targets, values, rename, overwrite, title, comment, probes or ()))


@_tool
def electronics_basics(topic: str = "", values: dict[str, Any] | None = None, find: str = "") -> dict[str, Any]:
    """Explain a topic of basic electronics, or calculate with it. Needs no circuit and no simulation.

    Circuits and frequency, op-amps, diodes, bipolar transistors and MOSFETs: laws, bias, small signals, amplifiers, limits.
    Without `topic`: list them. `topic` can be a name or a question. Alone it gives the idea, equations and common mistakes.
    With `values`, such as {"VCC": "12 V", "RB1": "47k"}: everything that follows from them, step by step, in either direction.
    `find` names one symbol: the answer, the rearranged equations, or what is still missing. Pass on `assumed` and `check`.
    For a student: ask for the next step first, and give the full solution when they want it. Then simulate to compare.
    """
    return _answered(lambda: lesson(topic, values, find) if topic else overview())


@_tool
def explain_circuit(circuit: str, targets: dict[str, Any] | None = None) -> dict[str, Any]:
    """Explain how a circuit works, stage by stage, and find out what is wrong with it or what limits it.

    `circuit` is a .ms14 file, a netlist file or netlist text. With `targets` it also says why each one is missed.
    Targets: gain ("20 dB" or 10), low_cutoff, high_cutoff, center, bandwidth, input_resistance, output_resistance,
    thd, ripple, output_dc, supply_power, current:<part>, voltage:<net>. "at least 20k" and "at most 5%" also work.
    Teach with it: start from the reason and its numbers, let the student suggest the fix, then give it.
    """
    return _with_bench(lambda bench: bench.explain(circuit, targets))


@_tool
def tune_circuit(
    circuit: str,
    new_file: str = "",
    targets: dict[str, Any] | None = None,
    values: dict[str, Any] | None = None,
    keep: list[str] | None = None,
    may_add_parts: bool = False,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Change an existing circuit until it meets targets, and save it as a new .ms14. The original stays as it is.

    It picks the part a designer would change first, checks the result in Multisim, and tells why that part and what
    else moved. `targets` as in explain_circuit. `values` sets parts by hand, such as {"RC": "2.2k", "Vin": "50m"}, the high level of a clock, or data of a
    transistor or diode: {"Q1": {"beta": 200}}, {"M1, M2": {"W": "20u", "L": "1u", "vt": 0.7}}. Any SPICE parameter works, such as LAMBDA.
    `keep` lists parts that must not change. `may_add_parts` lets it add a bypass or a follower when no change of values
    is enough; only set it when the user agrees to new parts. Without `new_file` nothing is saved. Tell the user the side effects.
    """
    return _with_bench(lambda bench: bench.tune(circuit, new_file, targets, values, keep or (), overwrite, may_add_parts))


@_tool
def tidy_schematic(
    file: str, new_file: str, title: str = "", comment: str = "", one_rail_per_voltage: bool = True,
    probes: list[str] | None = None, overwrite: bool = False
) -> dict[str, Any]:
    """Redraw an existing schematic neatly into a new file. Saved only if wiring, values, DC and AC stay the same.

    Supplies of the same voltage become one source and one rail, with a note. `one_rail_per_voltage=False` keeps each.
    Connectors of the same name stay, and the circuits they join stand side by side. Outputs with only a number get a name.
    `probes` as in build_schematic.
    """
    return _with_bench(lambda bench: bench.tidy(file, new_file, overwrite, title, comment, one_rail_per_voltage, probes or ()))


@_tool
def correct_drawing(file: str = "", flaw: str = "", moves: list[dict[str, str]] | None = None, detail: str = "") -> dict[str, Any]:
    """Move, flip or rotate a few parts of a schematic that was drawn in this session. The circuit, names and values stay the same.

    Use it after looking once at the picture of a new drawing, only for a flaw that a reader would stumble over.
    When the user asks for a change, use the flaw "asked for": it does not count and is always done if the wires can follow.
    `flaw`: "far apart", "detour", "unclear flow", "crossing", "crowded", "unusual" or "other"; `detail` says what you saw.
    `moves`, such as [{"part": "R2", "place": "above", "other": "U1"}, {"part": "RL", "place": "upright"}]. Places: left of,
    right of, above, below, level with, in line with, near; for parts with two pins upright, flat;
    and for any part flipped left to right, flipped top to bottom, rotated right, rotated left, rotated 180.
    At most two corrections for each drawing; then tell the user what is left. A change that makes it worse is refused.
    Everything is logged on this computer. Without `file`: the log, and which flaws came back often.
    """
    return _with_bench(lambda bench: bench.correct(file, flaw, moves or (), detail))


@_tool
def read_schematic(circuit: str, netlist_file: str = "", overwrite: bool = False) -> dict[str, Any]:
    """List the parts, values, nets, buses, inputs, outputs and supplies of a .ms14 file, and warn about loose pins.

    `netlist_file` also saves the SPICE netlist (.cir).
    """
    return _with_bench(lambda bench: bench.read(circuit, netlist_file, overwrite))


@_tool
def measure_schematic(circuit: str, folder: str = "", grapher: bool = False, overwrite: bool = False) -> dict[str, Any]:
    """Measure a circuit without further instructions.

    Gives DC voltages, currents, power, transistor regions and gm, gain, bandwidth, input and output resistance,
    waveforms, distortion and how far the output can swing before it clips. A logic circuit gets its truth table, or the states
    it steps through with its clock. `circuit` is a .ms14 file, a netlist file or netlist text. No probes are needed.
    `folder` saves an Excel workbook, the netlist, tables (.csv) and plots (.svg). With `grapher` it also gets PDF pages
    printed from Multisim's own Grapher, with cursors at the band edges and at the peaks (15 seconds per page).
    """
    return _with_bench(lambda bench: bench.measure(circuit, folder, overwrite, grapher))


@_tool
def simulate_circuit(
    circuit: str,
    analysis: Literal["dc", "dc sweep", "ac", "transient", "noise", "transfer function", "sensitivity"],
    settings: dict[str, Any] | None = None,
    nets: list[str] | None = None,
    temperature: float | None = None,
    save_as: list[str] | None = None,
    title: str = "",
    cursors: list[float | str] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Run one analysis on a .ms14 file, a netlist file or netlist text.

    Settings: dc sweep: source, start, stop, step. ac: start, stop, points (per decade). transient: duration,
    step, start. noise: output, source, start, stop, points. transfer function: output, source.
    sensitivity: output. `nets` picks what to report. `save_as` takes full paths ending in .csv, .json, .svg, .xlsx or .pdf.
    A .pdf is the page of Multisim's own Grapher with its cursor values, for ac, dc sweep and transient. `cursors` gives
    one or two places on the bottom axis, such as ["1k", "20k"]; without it they stand at the band edges or the peaks,
    and [] leaves them out. `title` is the title on that page.
    """
    return _with_bench(lambda bench: bench.simulate(
        circuit, analysis, settings, nets or (), temperature, save_as or (), overwrite, title, cursors))


@_tool
def sweep_circuit(
    circuit: str,
    vary: str,
    values: list[Any] | None = None,
    start: float | str | None = None,
    stop: float | str | None = None,
    count: int = 5,
    even_ratio: bool = False,
    analysis: Literal["", "dc", "ac", "transient", "noise", "transfer function"] = "",
    settings: dict[str, Any] | None = None,
    nets: list[str] | None = None,
    save_as: list[str] | None = None,
    title: str = "",
    cursors: list[float | str] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """See how a circuit changes with one part value or with the temperature. The circuit itself stays as it is.

    `vary` is a resistor, capacitor, inductor or DC source, or "temperature" (in degrees Celsius).
    Give `values`, such as ["1k", "2.2k"], or `start`, `stop` and `count`; `even_ratio` spaces them by a factor.
    Without `analysis`: a table with gain, band, resistances, distortion, DC levels and power for each value.
    With `analysis` and its `settings` (see simulate_circuit): one curve per value on the same axis.
    `save_as` takes full paths ending in .xlsx, .csv, .json or .svg, and .pdf for the curves on Multisim's own Grapher
    (see simulate_circuit for `title` and `cursors`).
    """
    return _with_bench(lambda bench: bench.sweep(
        circuit, vary, values or (), start, stop, count, even_ratio, analysis, settings, nets or (), save_as or (), overwrite, title, cursors))


@_tool
def save_picture(file: str, picture: str, overwrite: bool = False) -> dict[str, Any]:
    """Save a picture of a .ms14 schematic (.png, .jpg or .bmp)."""
    return _with_bench(lambda bench: bench.picture(file, picture, overwrite))


def main() -> None:
    helpers.allow()
    remove_leftovers()
    try:
        server.run("stdio")
    finally:
        if _bench is not None:
            _bench.close()


if __name__ == "__main__":
    main()
