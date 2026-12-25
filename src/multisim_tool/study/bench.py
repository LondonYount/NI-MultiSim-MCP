# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Try a newly added part on a small test circuit, the way one would on a bench."""

from __future__ import annotations

from pathlib import Path

from ..connection import workspace
from ..draw.build import draw
from ..draw.request import GROUND, Wanted
from ..parts import Library, PartError
from ..simulate import OperatingPoint, export_netlist, simulate

SUPPLY, RAIL = 5.0, 12.0
R_BASE, R_COLLECTOR = 430e3, 1e3
TEST_AMPS = {"diode": 10e-3, "zener": 5e-3}
IN = 1.0


def try_out(library: Library, kind: str, number: str) -> dict[str, float]:
    """The figures to compare with the data sheet. A part that does not work as its kind is refused."""
    if kind in ("nmos", "pmos"):
        from ..design.real import threshold_and_k  # The design package needs this one while it loads.
        threshold, k = threshold_and_k(library, kind, number)
        return {"threshold_v": threshold if kind == "nmos" else -threshold, "k_a_per_v2": k}
    if kind in ("npn", "pnp"):
        return _transistor(library, kind, number)
    if kind == "op-amp":
        return _op_amp(library, number)
    return _diode(library, kind, number)


def _volts(library: Library, parts: list[Wanted]) -> dict[str, float]:
    with workspace() as folder:
        sheet = Path(folder, "bench.ms14")
        draw(library, parts, sheet, seeds=1)
        circuit = export_netlist(library.multisim, sheet)
    bias = simulate(library.multisim, circuit, OperatingPoint())
    return {net.lower(): bias[f"V({net})"][0] for net in circuit.nodes if net != GROUND and f"V({net})" in bias.traces}


def _dc(name: str, net: str, volts: float) -> Wanted:
    return Wanted(name, "dc voltage", {"1": net, "2": GROUND}, values={"voltage": volts})


def _resistor(name: str, one: str, two: str, ohms: float) -> Wanted:
    return Wanted(name, "resistor", {"1": one, "2": two}, values={"resistance": ohms})


def _transistor(library: Library, kind: str, number: str) -> dict[str, float]:
    is_n = kind == "npn"
    far, near = ("VCC", GROUND) if is_n else (GROUND, "VCC")
    volts = _volts(library, [_dc("V1", "VCC", SUPPLY), _resistor("RB", far, "base", R_BASE), _resistor("RC", far, "collector", R_COLLECTOR),
                             Wanted("Q1", kind, {"C": "collector", "B": "base", "E": near}, number)])
    base, collector = ((SUPPLY - volts[net]) if is_n else volts[net] for net in ("base", "collector"))
    beta, vbe = (collector / R_COLLECTOR) / (base / R_BASE), SUPPLY - base
    if not (5 < beta < 5000 and 0.4 < vbe < 1.2):
        raise PartError(f"{number} does not work as an {kind}: beta = {beta:.3g} and VBE = {vbe:.3g} V. Is this the right model?")
    return {"beta": beta, "vbe_v": vbe, "at_collector_current_a": collector / R_COLLECTOR}


def _diode(library: Library, kind: str, number: str) -> dict[str, float]:
    amps = TEST_AMPS[kind]
    nets = {"A": "top", "K": GROUND} if kind == "diode" else {"A": GROUND, "K": "top"}
    drop = _volts(library, [Wanted("I1", "dc current", {"1": "top", "2": GROUND}, values={"current": amps}),
                            _resistor("R1", "top", GROUND, 1e6), Wanted("D1", kind, nets, number)])["top"]
    if not (0.05 < drop < (5 if kind == "diode" else 500)):
        raise PartError(f"{number} does not work as a {kind}: {drop:.3g} V at {amps * 1e3:g} mA. Is the pin order right?")
    return {"forward_v" if kind == "diode" else "zener_v": drop, "at_current_a": amps}


def _op_amp(library: Library, number: str) -> dict[str, float]:
    def output(minus: str) -> float:
        return _volts(library, [_dc("V1", "VCC", RAIL), _dc("V2", "VEE", -RAIL), _dc("Vin", "in", IN), _resistor("RL", "out", GROUND, 10e3),
                                Wanted("U1", "op-amp", {"IN+": "in", "IN-": minus, "VS+": "VCC", "VS-": "VEE", "OUT": "out"}, number)])["out"]

    out = output("out")
    # With its inputs swapped a buffer still has a DC solution, though a real one would latch. Without feedback the sign shows it.
    if abs(out - IN) > 0.1 or output(GROUND) < 2 * IN:
        raise PartError(f"{number} does not work as an op-amp: as a buffer it turns 1 V into {out:.3g} V. Is the pin order right?")
    return {"buffer_output_v_for_1v": out, "offset_mv": (out - IN) * 1e3, "supply_v": RAIL}
