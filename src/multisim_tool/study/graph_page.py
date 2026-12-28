# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Turn a simulation into a page for Multisim's Grapher: curves, names, axes and cursors."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from ..grapher.page import Curve, Page
from ..grapher.run import Run, limit_between
from ..netlist import Circuit, write_number
from ..simulate import AcSweep, DcSweep, Result, Transient, gain, prepared, with_line
from ..simulate.analyses import Analysis
from .roles import Roles
from .sweep import TEMPERATURE

WITH_TEMPERATURE = frozenset("DQJM")
NO_OWN_TEMPERATURE = frozenset("XABZSW")  # Subcircuits, formulas and other models.
WITH_COEFFICIENT = re.compile(r"\btc[12]?\s*=")
OTHER_OPTIONS = re.compile(r"^\.options?\b(?!\s+rshunt\s*=\s*\S+\s*$)", re.M)
ON_THE_GRAPHER = (AcSweep, DcSweep, Transient)
PLOTS = {AcSweep: "ac", DcSweep: "dc", Transient: "tran"}  # The simulator numbers its results: ac1, ac2, ...


def graph_page(
    circuit: Circuit, analysis: Analysis, result: Result, roles: Roles, nets: Sequence[str] = (), title: str = "",
    cursors: Sequence[float] | None = None, temperature: float | None = None, vary: str = "", values: Sequence[float] = (), own: Result | None = None,
) -> Page:
    """`result` is the same simulation as our own code read it. It tells which nets exist and where the cursors go.

    With `vary`, the simulator changes the part between the runs. The circuit has the first of the `values`, but no temperature.
    `own` has our own curves of all values, and the page is only printed when every run agrees with them.
    """
    if not isinstance(analysis, ON_THE_GRAPHER):
        raise ValueError("Multisim's Grapher shows curves: an AC sweep, a DC sweep or a transient. Save other results as .xlsx or .csv.")
    netlist, safe = prepared(circuit, temperature is None and vary != TEMPERATURE)
    shown = [_net(name, result) for name in nets] or _ends(analysis, result, roles)
    source = _source(analysis, result, roles)
    commands: list[str] = []
    if values:
        _check_sweep(circuit, vary)
        for number, value in enumerate(values):
            commands += [*(_changes(circuit, vary, value) if number or vary == TEMPERATURE else ()), *analysis.commands]
    else:  # Only `run` obeys a temperature and the options of the netlist, and it works once.
        if temperature is not None:
            netlist = with_line(netlist, f".options temp={temperature!r}")
        netlist, commands = with_line(netlist, f".{analysis.commands[-1]}"), ["run"]
    curves = []
    for number in range(1, max(len(values), 1) + 1):
        plot = f"{PLOTS[type(analysis)]}{number}."
        made = [_curve(analysis, plot, net, source, safe) for net in shown]
        if values:  # Short names: long ones run into the numbers of the cursor table.
            step = f"{vary}={write_number(values[number - 1], 4)}"
            made = [replace(curve, label=f"{net} {step}" if len(shown) > 1 else step) for curve, net in zip(made, shown)]
        curves += made
    places = tuple(cursors) if cursors is not None else () if values else _places(analysis, result, shown, source, roles)
    return Page(title or circuit.title or "Circuit", netlist, tuple(commands), tuple(curves), _left(analysis, shown, source), cursors=places,
                runs=_runs(own, vary, values, safe) if own and values else ())


def _runs(own: Result, vary: str, values: Sequence[float], safe: dict[str, str]) -> tuple[Run, ...]:
    """The net that the sweep moves most tells the runs apart best."""
    def traces(net: str) -> list[Sequence[complex]]:
        return [own[f"V({net}) at {vary}={write_number(value, 4)}"] for value in values]

    def moved(net: str) -> float:
        all_ = traces(net)
        size = max(max(map(abs, trace)) for trace in all_)
        return max((max(abs(a - b) for a, b in zip(all_[0], other)) for other in all_[1:]), default=0.0) / size if size else 0.0

    nets = dict.fromkeys(found[1] for name in own.traces if (found := re.match(r"V\(([^()]*)\) at ", name)))
    net = max(nets, key=moved)
    kept = traces(net)
    others = [*kept[1:2], *kept[:-1]] if len(kept) > 1 else kept  # The first run is compared with the second, the others with the one before.
    return tuple(Run(_vector(net, safe), tuple(own.points), tuple(trace), limit_between(trace, other)) for trace, other in zip(kept, others))


def _vector(net: str, safe: dict[str, str]) -> str:
    name = safe.get(net.lower(), net).lower()
    return f"v({name})" if name.isdigit() else f"${name}"


def _net(name: str, result: Result) -> str:
    wanted = name[2:-1] if re.fullmatch(r"[Vv]\(.+\)", name) else name
    known = {trace[2:-1].lower(): trace[2:-1] for trace in result.traces if trace.startswith("V(")}
    if wanted.lower() not in known:
        raise KeyError(f"The Grapher page shows net voltages, and there is no net '{name}'. Nets: {', '.join(known.values())}.")
    return known[wanted.lower()]


def _ends(analysis: Analysis, result: Result, roles: Roles) -> list[str]:
    both = [*roles.inputs, *roles.outputs] if isinstance(analysis, Transient) else list(roles.outputs)
    found = [net for net in dict.fromkeys(both) if f"V({net})" in result.traces]
    return found or [name[2:-1] for name in result.traces if name.startswith("V(") and "#" not in name][:4]


def _source(analysis: Analysis, result: Result, roles: Roles) -> str:
    """The input a gain is measured from; empty when that is not clear."""
    if not isinstance(analysis, AcSweep) or len(roles.inputs) != 1:
        return ""
    trace = result.traces.get(f"V({roles.inputs[0]})")
    return roles.inputs[0] if trace and all(trace) else ""


def _curve(analysis: Analysis, plot: str, net: str, source: str, safe: dict[str, str]) -> Curve:
    def vector(name: str) -> str:
        return plot + _vector(name, safe)

    if not isinstance(analysis, AcSweep):
        return Curve(vector(net), f"V({net})")
    if source and net != source:
        return Curve(f"db({vector(net)}/{vector(source)})", f"V({net})/V({source})")
    return Curve(f"db({vector(net)})", f"V({net})")


def _left(analysis: Analysis, shown: Sequence[str], source: str) -> str:
    if not isinstance(analysis, AcSweep):
        return "Voltage (V)"
    return "Gain (dB)" if source and source not in shown else "Level (dB)"


def _places(analysis: Analysis, result: Result, shown: Sequence[str], source: str, roles: Roles) -> tuple[float, ...]:
    """The band edges of a gain, or the top and bottom of a waveform."""
    first = next((net for net in shown if net in roles.outputs), next((net for net in shown if net != source), shown[0]))
    trace = result[f"V({first})"]
    if isinstance(analysis, AcSweep):
        if not any(trace):
            return ()
        found = gain(result.points, trace, result[f"V({source})"] if source else [1 + 0j] * len(trace))
        edges = [edge for edge in (found.low_edge, found.high_edge) if edge is not None]
        return tuple(edges) if len(edges) != 1 else tuple(sorted((*edges, found.peak_frequency)))
    if isinstance(analysis, Transient):
        late = [i for i, time in enumerate(result.points) if time >= result.points[-1] / 2]  # After the start has settled.
        top, bottom = max(late, key=trace.__getitem__), min(late, key=trace.__getitem__)
        return tuple(sorted((result.points[top], result.points[bottom]))) if top != bottom else ()
    return ()


def _check_sweep(circuit: Circuit, vary: str) -> None:
    """Several runs on one page are typed commands, and those ignore options and the temperature of the circuit."""
    text = circuit.text.lower()
    if OTHER_OPTIONS.search(text):
        raise ValueError("The netlist sets simulator options, which the Grapher ignores in a sweep. Save it as .svg or .xlsx, or take the options out.")
    if vary == TEMPERATURE and (NO_OWN_TEMPERATURE & {part.kind for part in circuit.parts} or WITH_COEFFICIENT.search(text)):
        raise ValueError("The Grapher can only change the temperature of diodes and transistors, and other parts of this circuit may depend on it too. "
                         "Save it as .svg or .xlsx.")


def _changes(circuit: Circuit, vary: str, value: float) -> list[str]:
    if vary == TEMPERATURE:
        return [f"alter {part.name.lower()} temp = {value!r}" for part in circuit.parts if part.kind in WITH_TEMPERATURE]
    part = next(part for part in circuit.parts if part.name.lower() == vary.lower())
    return [f"alter {part.name.lower()}{' dc' if part.kind in 'VI' else ''} = {value!r}"]
