# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""What the tools do, without the MCP around it. One hidden Multisim serves all calls."""

from __future__ import annotations

import functools
import json
import math
import re
import shutil
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from itertools import count
from pathlib import Path
from typing import Any

from ..connection import Multisim, MultisimLost, MultisimTimeout, workspace
from ..draw import Drawing, RequestError, RouteError, Wanted, Wish, check_shapes, draw, from_netlist, sheet_parts, read_wishes
from ..design import CIRCUITS, DesignError, Draft, adjust, design, find, known_targets, numbers
from ..design.draft import Check, check_type
from ..design.real import threshold_and_k
from ..design.sums import engineering
from ..design.verify import all_active, judge, rectified, signal_numbers
from ..draw.supplies import join_loose_supplies
from ..draw.conventions import name_parts, net_names, with_net_names
from ..draw.build import by_gate, find_rails, is_package, moved_rails, name_numbers, with_pin_names
from ..grapher import Page, print_page
from ..insight import View, add_and_tune, answer, ceiling, findings, hand_math, is_worse, look, misfit, read_targets, suggestion, tell, transfer, tune, wiring, with_settings
from ..netlist import Circuit, NetlistError, read_netlist, read_number
from ..files import read_design
from ..parts import KINDS, Library, PartError, Sheet
from ..parts.added import read_model
from ..study.bench import try_out
from ..parts.logic import CHIP, is_logic, output_pins, places_for, without_power
from ..parts.sections import gates_of
from ..parts.kinds import FAMILIES, OPAMP_MODELS, OPAMP_ORDER, REAL_PARTS
from ..parts.values import DEFAULTS, names
from ..simulate import (
    AcSweep, DcSweep, Noise, OperatingPoint, Result, Sensitivity, SimulationError, TransferFunction, Transient,
    decibels, export_netlist, read_connections, save, simulate, simulate_loose, wave)
from ..simulate.loose import tied
from ..study.logic import has_logic
from ..study.graph_page import ON_THE_GRAPHER, graph_page
from ..study.measure import currents
from ..study.report import write_excel
from ..study.sweep import TEMPERATURE, curves, steps, table, with_value
from ..study import NoStateToCompare, Study, compares_ac, differences, find_roles, left_behind, measure, renamed, small_print
from ..study.roles import source_frequencies
from ..study.swing import clean_swing
from ..draw.wishes import TURNED
from .answers import (
    MOST_VALUES, bias_of, by_pin, digest, instruments_on, interesting, layout_of, named_connectors, save_study, sheet_texts, shown_part, silent_ac, study_files,
    tidy_numbers, trace_name, with_sheet_names, without_gaps, write_text)
from .same_values import unread_values, wrong_values
from .parts_list import CONTROLLED, CONTROLLED_PINS, ENDLESS, is_endless, number, wanted
from .unlikely import unlikely_values
from .corrections import FLAWS, MOST_CORRECTIONS, CorrectionLog, Drawings, Made, reason_to_refuse

ANALYSES = {"dc": OperatingPoint, "dc sweep": DcSweep, "ac": AcSweep, "transient": Transient, "noise": Noise,
            "transfer function": TransferFunction, "sensitivity": Sensitivity}
NETLISTS = {".cir", ".net", ".sp", ".txt"}
YES_OR_NO = {"all_active", "not_clipped", "fully_on"}
PASSIVE = {"resistor", "capacitor", "inductor", "dc voltage", "ac voltage"}
MOST_MEASURED, MOST_CURVES = 25, 20  # Steps of a sweep.
MOST_LOST = 6  # Differences to name in one note.
IGBT_NOTE = "Multisim's IGBT model has series resistances too small for the simulator. They were raised to 1 mohm, which changes results by less than 1%."


def _survives_a_crash(work: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    """Multisim closes by itself now and then. Do the whole job once more.

    Safe, because every job writes its files last.
    """
    @functools.wraps(work)
    def twice(*args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return work(*args, **kwargs)
        except MultisimTimeout:
            raise  # It would only take as long again.
        except MultisimLost:
            return work(*args, **kwargs)

    return twice


class Workbench:
    def __init__(self, multisim: Multisim | None = None, library: Library | None = None, log: CorrectionLog | None = None) -> None:
        self._drawings, self._log = Drawings(), log or CorrectionLog()
        self._multisim = multisim or Multisim()
        self._library = library or Library(self._multisim)

    def close(self) -> None:
        self._multisim.close()

    # Parts

    @_survives_a_crash
    def part_kinds(self, kind: str = "") -> dict[str, Any]:
        if not kind:
            return {"kinds": {name: names(name) for name in KINDS}, "with_part_numbers": list(FAMILIES),
                    "added_on_this_computer": self._library.added()}
        if places_for(kind):
            template = self._library.get(CHIP, number := kind.strip().upper())
            gates = len(gates_of(template, number))
            return {"kind": CHIP, "number": number, "pins": without_power(template.pins), "outputs": list(output_pins(template)),
                    **({"gates": f"{gates} equal ones. The pins of the first are listed, those of the second start with 2."} if gates > 1 else {})}
        kind = kind.strip().lower()
        if kind == CHIP:
            return {"kind": CHIP, "part_numbers": ["74LS00", "74HC163", "4011"],
                    "pins": "Different for every chip. Ask list_parts for a number, such as 74LS00. Supply pins may be left out."}
        template = self._library.get(kind)
        more = {"note": "Pin 1 is the lowest bit, pin 4 the highest."} if kind == "hex display" else {}
        pins = list(CONTROLLED_PINS) if kind in CONTROLLED else list(template.pins)
        added = [number for number, its in self._library.added().items() if its == kind]
        return {"kind": kind, "pins": pins, "values": names(kind), **more, **({"added_on_this_computer": added} if added else {}),
                "defaults": {name: value for name, value in DEFAULTS.get(kind, {}).items()},
                "part_numbers": sorted(number for number, its in REAL_PARTS.items() if its == kind)
                or (sorted(OPAMP_MODELS.values()) if kind == "op-amp" else [])}

    def add_part(self, kind: str, number: str, model: str, pins: Sequence[str] = (), source: str = "", overwrite: bool = False) -> dict[str, Any]:
        """Add a part Multisim lacks, from the maker's SPICE model. It is tried out before it is kept."""
        kind, number = kind.strip().lower(), number.strip().upper()
        text = model if "\n" in model or model.lstrip().startswith((".", "*")) else full_path(model).read_text("utf-8", errors="replace")
        if not overwrite and self._library.has(kind, number):
            raise RequestError(f"{number} is there already. Use it with \"number\": \"{number}\".")
        made = self._library.make_added(kind, number, read_model(text, kind, number, pins))
        with self._library.on_trial(kind, number, made):
            measured = try_out(self._library, kind, number)
        file = self._library.keep_added(kind, number, made, source)
        names_ = re.findall(r"^\s*\.(?:model|subckt)\s+(\S+)", text, re.I | re.M)
        plain = {re.sub(r"\W|_", "", name).upper() for name in names_}
        other = not any(name in re.sub(r"\W|_", "", number) or re.sub(r"\W|_", "", number) in name for name in plain)
        return tidy_numbers({"added": number, "kind": kind, "measured": measured, "kept_in": str(file),
                             **({"notes": [f"The model is named {', '.join(names_)}, not {number}. Make sure it is the right one."]} if other else {}),
                             "next": "Compare `measured` with the data sheet and tell the user. The model belongs to its maker: keep it on this computer."})

    # Understanding and tuning

    @_survives_a_crash
    def explain(self, circuit: str, targets: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """How the circuit works, what is wrong with it, and why it misses a target."""
        checks = read_targets(targets or {})
        loaded = self._load(circuit)
        parts = self._parts(loaded)
        try:
            study, view = self._view(loaded, parts)
        except SimulationError as error:
            if not (faults := wiring(parts)):
                raise
            return {"findings": [each.shown() for each in faults], "notes": ["The circuit cannot be simulated until this is fixed.", str(error)]}
        found = findings(view)
        judged = [judge(check, self._numbers(loaded, checks)) for check in checks]
        limit = ceiling(view)
        gains = {name: {key: its.get(key) for key in ("v_per_v", "at_hz", "low_3db_hz", "high_3db_hz", "input_ohm", "output_ohm", "thd_percent")}
                 | ({"resonance_at_hz": far} if (far := its.get("resonance_at_hz")) else {})
                 for name, its in study.summary["gain"].items()}
        answer_ = {
            "how_it_works": tell(view), "measured": gains, "supply_power_w": study.summary.get("supply_power_w"),
            "findings": [each.shown() for each in found],
            "targets": answer(view, found, [check for check in judged if check["ok"] is False], {c.what: c.target for c in checks}) + [c for c in judged if c["ok"] is not False],
            "notes": list(loaded.warnings),
        }
        if "logic" in study.summary:
            answer_ |= {"logic": study.summary["logic"]} if study.summary["logic"] else {}
            answer_["notes"] += [note for note in study.summary["notes"][len(loaded.warnings):] if study.roles.paths or "V/V" not in note]
        if view.digital and misfit(view, "supply_power_w") or answer_["supply_power_w"] is None:
            del answer_["supply_power_w"]  # The gates of the simulator take none.
        if limit and not any(each.level == 0 for each in found):
            answer_["largest_clean_output"] = f"about {engineering(limit[0], 'V')} peak: {limit[1]}"
        if not found:
            answer_["findings"] = "Nothing wrong was found."
        if not any(each.level == 0 for each in found) and (compared := hand_math(view)) and any(compared.values()):
            answer_["hand_math"] = compared
        if not any(each.level == 0 for each in found) and (formula := transfer(view)):
            answer_["transfer_function"] = formula
        return with_sheet_names(tidy_numbers(answer_), loaded)

    @_survives_a_crash
    def tune(self, circuit: str, new_file: str = "", targets: Mapping[str, Any] | None = None, values: Mapping[str, Any] | None = None,
             keep: Sequence[str] = (), overwrite: bool = False, may_add_parts: bool = False) -> dict[str, Any]:
        """Set values, reach targets, and save the result as a new schematic. The original stays as it is."""
        checks = read_targets(targets or {})
        if not checks and not values:
            raise DesignError("Give targets, such as {'gain': 20}, or values, such as {'RC': '2.2k'}.")
        target = full_path(new_file) if new_file else None
        if target:
            _check_target(target, overwrite)
            if "\n" not in circuit.strip() and _is_same_file(full_path(circuit), target):
                raise RequestError("Give the tuned circuit another name. The original is never changed.")
        original = self._load(circuit)
        start = with_settings(original, values or {})
        kept = [_listed_name(original, each) for name in (*keep, *(values or {})) for each in re.split(r"[,\s]+", name.strip()) if each]
        _, view = self._view(start, self._parts(start))
        broken = [each.shown() for each in findings(view) if each.level == 0]
        if checks and broken:
            return tidy_numbers({"targets_met": False, "fix_first": broken, "notes": ["Not tuned: a circuit that does not work cannot be tuned. Fix this first."]})
        old = self._numbers(original, checks)
        for check in checks:
            if judge(check, old)["ok"] is not True and (reason := misfit(view, check.what)):
                raise DesignError(f"Not tuned: {reason}")
        done = tune(start, view, checks, lambda c: self._numbers(c, checks), kept) if checks else None
        added = None
        if done and not done.is_met and may_add_parts:
            failed = [check for check in checks if judge(check, done.numbers)["ok"] is False]
            before = self._numbers(start, checks)
            found = add_and_tune(start, view, checks, failed, lambda c: self._view(c, self._parts(c))[1],
                                 lambda c, seen: tune(c, seen, checks, lambda x: self._numbers(x, checks), kept))
            if found and not is_worse(found[1].numbers, before):
                added, done = found
        final, now = (done.circuit, done.numbers) if done else (start, self._numbers(start, checks))
        result: dict[str, Any] = {
            "targets_met": done.is_met if done else None, "changes": done.changes if done else [], "set_by_you": dict(values or {}),
            "checks": done.checks if done else [], "before_and_after": _compared(old, now), "notes": [],
        }
        if added:
            result["added"] = {"parts": {name: final.part(name).text for name in added.parts}, "why": added.why}
        if done and done.tried:
            result["also_tried"] = done.tried
        if done and not done.is_met:
            result["advice"] = [done.clips.get(check.what) or suggestion(view, check) for check in checks if judge(check, now)["ok"] is False]
        if target and final != original:
            rails = moved_rails(sheet_parts(original), sheet_parts(final))
            final = renamed(final, rails)
            made = self._built(sheet_parts(final), target, final, overwrite)
            result |= {**made, "notes": [*made["notes"], *(f"The rail {old} is now called {new}." for old, new in rails.items())]}
        elif target:
            result["notes"] = ["Nothing had to change, so no file was written."]
        return with_sheet_names(tidy_numbers(result), original)

    @_survives_a_crash
    def _view(self, circuit: Circuit, parts: Sequence[Wanted]) -> tuple[Study, View]:
        study = measure(self._multisim, circuit, parts)
        view = look(study, parts)
        return view.study, view

    @_survives_a_crash
    def _numbers(self, circuit: Circuit, checks: Sequence[Check]) -> dict[str, float | None]:
        """Everything a target may ask for."""
        parts = self._parts(circuit)
        study = measure(self._multisim, circuit, parts)
        found: dict[str, float | None] = {"supply_power_w": study.summary.get("supply_power_w"), "all_active": all_active(study.summary)}
        if has_logic(parts):
            view = look(study, parts)
            study, found = view.study, {**found, **view.digital.numbers}
        if study.summary["gain"]:
            found |= signal_numbers(study)
            if not study.roles.has_amplifier:
                found.pop("not_clipped")  # Only a supply can clip. Here the waveform has not settled.
        elif study.roles.paths and study.roles.outputs and (hertz := source_frequencies(parts)):
            found |= rectified(self._multisim, study.circuit, hertz[0], study.roles.outputs[0])
        amps = {name.lower(): abs(its["a"]) for name, its in study.summary["currents"].items()}
        amps |= {name.lower(): its.get("ic", its.get("id")) for name, its in study.summary["transistors"].items()}
        volts = {net.lower(): level for net, level in study.summary["dc_volts"].items()}
        volts |= {old.lower(): volts[new.lower()] for old, new in study.roles.names.items() if new.lower() in volts}
        for known in (amps, volts):
            known |= {name.lower(): known[inside] for inside, name in circuit.sheet_names.items() if inside in known and name.lower() not in known}
        for check in checks:
            kind, _, item = check.what.partition(":")
            if item:
                known = {"current": amps, "voltage": volts}[kind]
                if item.lower() not in known:
                    raise DesignError(f"There is no {kind} of '{item}'. Choose from: {', '.join(known)}.")
                found[check.what] = known[item.lower()]
        return found

    # Building

    @_survives_a_crash
    def build(self, file: str, parts: Sequence[Mapping[str, Any]] = (), netlist: str = "",
              overwrite: bool = False, title: str = "", comment: str = "",
              buses: Mapping[str, Sequence[str]] | None = None, one_rail_per_voltage: bool = True,
              usual_names: bool = True, probes: Sequence[str] = (), connectors: Sequence[str] = ()) -> dict[str, Any]:
        if bool(parts) == bool(netlist.strip()):
            raise RequestError("Give either a list of parts or a netlist.")
        target = full_path(file)
        _check_target(target, overwrite)
        if parts:
            asked, nets, notes = _usual_names(self._by_gate([wanted(part) for part in parts]), buses, usual_names)
            if endless := [str(part.get("name") or "A capacitor") for part in parts if is_endless("capacitance", (part.get("values") or {}).get("capacitance"))]:
                notes = [*notes, f"{', '.join(endless)}: infinite is drawn as 10 mF, only {1 / (2 * math.pi * 1000 * ENDLESS):.2g} ohm at 1 kHz."]
            made = self._built(asked, target, None, overwrite, title, comment, buses, one_rail_per_voltage, _moved_names(probes, nets),
                               connectors=_moved_names(connectors, nets))
            return self._looked_over(made, notes)
        circuit = read_netlist(netlist, REAL_PARTS)
        known = {model.name.lower() for model in circuit.models}
        is_complete = not any(part.kind in "QMDJ" and part.value.split()[0].lower() not in known for part in circuit.parts)
        check_shapes(circuit)
        asked, nets, notes = _usual_names(from_netlist(circuit), buses, usual_names)
        original = renamed(circuit, nets) if is_complete else None
        if original is None and (left := small_print(circuit)):  # With an original, the comparison finds these.
            notes = [*notes, f"Not on the sheet, only in the netlist: {'; '.join(left)}."]
        made = self._built(asked, target, original, overwrite, title, comment, buses, one_rail_per_voltage, _moved_names(probes, nets),
                           connectors=_moved_names(connectors, nets))
        return self._looked_over(made, notes)

    def _by_gate(self, parts: Sequence[Wanted]) -> list[Wanted]:
        done, taken = [], {part.name.lower() for part in parts}
        for part in parts:
            if part.kind == CHIP and not part.name:  # The names of its gates begin with the name of the chip.
                name = next(name for i in count(1) if not any(its.startswith((name := f"U{i}").lower()) and not its[len(name):][:1].isdigit() for its in taken))
                taken.add(name.lower())
                part = replace(part, name=name)
            try:
                done += by_gate([part], [self._library.get(part.kind, part.number)]) if part.kind == CHIP else [part]
            except PartError:  # Drawing it tells what is wrong with the number.
                done.append(part)
        if twice := [name for name, times in Counter(part.name.lower() for part in done if part.name).items() if times > 1]:
            raise RequestError(f"Two parts would be called {twice[0].upper()}. Give each chip its own name, or list all its gates in one part.")
        return done

    def _looked_over(self, made: dict[str, Any], notes: Sequence[str]) -> dict[str, Any]:
        """Point out values that were perhaps misread from a picture."""
        try:
            circuit = self._load(made["file"])
            power = currents(circuit, simulate(self._multisim, circuit, OperatingPoint()))
        except SimulationError:  # Already in the notes.
            power = {}
        except MultisimLost:  # The file is saved and good, so do not build it again.
            return {**made, "notes": [*notes, *made["notes"], "Multisim closed before the values could be checked. The file is complete."]}
        doubts = unlikely_values(circuit, power)
        return {**made, **({"check_values": doubts} if doubts else {}), "notes": [*notes, *made["notes"]]}

    @_survives_a_crash
    def tidy(self, file: str, new_file: str, overwrite: bool = False, title: str = "", comment: str = "",
             one_rail_per_voltage: bool = True, probes: Sequence[str] = ()) -> dict[str, Any]:
        source, target = full_path(file), full_path(new_file)
        if _is_same_file(source, target):
            raise RequestError("Give the tidy copy another name. The original is never changed.")
        _check_target(target, overwrite)
        circuit, corrected = join_loose_supplies(export_netlist(self._multisim, source))
        parts, buses = self._with_supply_pins(sheet_parts(circuit), source), _usable_buses(circuit)
        parts, nets = _with_output_names(parts, buses, self._named(parts))
        connectors = named_connectors(source, {net for part in parts for net in part.nets.values()})
        made = self._built(parts, target, renamed(circuit, nets), overwrite, title, comment, buses, one_rail_per_voltage,
                           _moved_names(probes, nets), connectors=connectors)
        if nets:
            made["notes"].append(f"Outputs had only a number: {', '.join(f'{old} is now {new}' for old, new in nets.items())}.")
        made["notes"][:0] = [*corrected, *circuit.replaced]
        if old := sum(1 for _ in read_design(source).iter("CiProbeExtComp")) if source.suffix.lower() == ".ms14" and not probes else 0:
            made["notes"].append(f"{old} probe(s) on the old sheet were not copied. Name their nets in `probes` to have them.")
        drawn = {part.name.lower() for part in parts}
        if gone := [name for name in instruments_on(source) if name.lower() not in drawn and not any(name in note for note in circuit.replaced)]:
            made["notes"].append(f"Not on the new sheet: {', '.join(gone)}. This tool cannot draw these instruments.")
        if texts := sheet_texts(source):
            made["notes"].append(f"{len(texts)} free text(s) on the old sheet were not copied. Use `title` and `comment` for text on the new one.")
        return made

    def _with_supply_pins(self, parts: list[Wanted], source: Path) -> list[Wanted]:
        """The models of some op-amps have no supply pins, so only the sheet shows where those go."""
        named = {}
        for part in parts:
            if part.kind == "op-amp" and part.number and len(part.nets) == 3 and all(pin.isdigit() for pin in part.nets):
                template = self._library.get(part.kind, part.number)
                if missing := [pin for pin in template.pins if pin.startswith("VS")]:
                    named[part.name] = with_pin_names(part, template), missing
        if not named:
            return parts
        known = [named[part.name][0] if part.name in named else part for part in parts]
        on_sheet = nets_on_sheet(known, read_connections(self._multisim, source).nets)
        return [replace(part, nets={**part.nets, **{pin: net for pin in named[part.name][1] if (net := on_sheet.get((part.name.lower(), pin)))}})
                if part.name in named else part for part in known]

    def correct(self, file: str = "", flaw: str = "", moves: Sequence[Mapping[str, str]] = (), detail: str = "") -> dict[str, Any]:
        """Change where a few parts stand. The circuit stays the same. Without a file: what was corrected so far."""
        if not file:
            return self._log.summary()
        if flaw not in FLAWS:
            raise RequestError(f"Unknown flaw '{flaw}'. Use one of: {', '.join(FLAWS)}.")
        if not moves:
            raise RequestError('Give at least one move, such as {"part": "R3", "place": "above", "other": "U1"}.')
        target = full_path(file)
        asked = flaw == "asked for"
        made = self._drawings.recall(target, asked)
        turns = {part.name: placed.block.shape.turn for part, placed in zip(made.drawing.parts, made.drawing.placed)}
        new = read_wishes(moves, made.drawing.parts, turns)
        turned = {wish.part for wish in new if wish.turn or wish.place in TURNED}
        wishes = [*(wish for wish in made.wishes if wish.part not in turned or not (wish.turn or wish.place in TURNED)), *new]
        if not asked:
            self._drawings.count_attempt(target)
        try:
            again = self._redrawn(target, made, wishes)
        except (RequestError, RouteError, SimulationError) as error:
            self._log.add(target.stem, flaw, detail, wishes, f"refused: {error}")
            raise RequestError(f"Not changed. {error}") from error
        self._log.add(target.stem, flaw, detail, wishes, "done")
        return {**again, "moved": [wish.text for wish in wishes], "corrections_left": MOST_CORRECTIONS - made.corrections - (not asked)}

    @_survives_a_crash
    def _redrawn(self, target: Path, made: Made, wishes: Sequence[Wish]) -> dict[str, Any]:
        return self._built(target=target, overwrite=True, wishes=wishes, before=made, **made.request)

    # Designing

    @_survives_a_crash
    def design(self, circuit: str = "", file: str = "", targets: Mapping[str, Any] | None = None,
               values: Mapping[str, Any] | None = None, rename: Mapping[str, str] | None = None,
               overwrite: bool = False, title: str = "", comment: str = "", probes: Sequence[str] = ()) -> dict[str, Any]:
        """Calculate a circuit. With a file name, also draw, simulate and adjust it."""
        if not circuit.strip():
            return {"circuits": list(CIRCUITS), "targets": "Give a circuit without a file to see its targets and its calculation."}
        targets, measured = self._real_mosfet(circuit, targets or {}) if file else (targets, "")
        draft = design(circuit, targets, values)
        if measured:
            draft.note(measured)
        new = _new_names(draft, {**draft.connectors, **(rename or {})})
        answer = {"circuit": find(circuit), "assumed": draft.assumed, "calculation": draft.steps}
        if not file:
            shown = {name: _part_text(part) for name, part in _renamed_draft(draft, new).items()}
            return {**answer, "targets": dict(draft.asked), "parts": shown, "notes": [*draft.notes, "Only calculated. Give a file name to build and simulate it."]}
        target = full_path(file)
        _check_target(target, overwrite)
        parts = [self._with_library_pins(part) for part in draft.parts.values()]
        with workspace() as folder:
            rough = Path(folder, "rough.ms14")
            draw(self._library, parts, rough)
            first = export_netlist(self._multisim, rough)
        outcome = adjust(first, draft, lambda c: numbers(self._multisim, draft, c, self._parts(c)))
        final = [_with_value(part, outcome.changed) for part in parts]
        made = self._built([_moved(part, new) for part in final], target, None, overwrite, title, comment, probes=_moved_names(probes, new),
                           connectors=_moved_names(list(draft.connectors), new))
        draft.parts = {part.name: part for part in final}
        changes = {new.get(name, name): f"{engineering(old, 'ohm')} -> {engineering(now, 'ohm')}" for name, (old, now) in outcome.changed.items()}
        unused = [name for name in draft.asked if name not in draft.assumed and not draft.was_given(name)]
        return {**answer, "other_targets": unused, "adjusted_after_simulation": changes,
                "parts": {name: _part_text(part) for name, part in _renamed_draft(draft, new).items()},
                "targets_met": outcome.passed, "checks": list(outcome.checks),
                "simulated": tidy_numbers({k: v for k, v in outcome.numbers.items() if v is not None and k not in YES_OR_NO}),
                **self._simplified(draft, target),
                **{key: made[key] for key in ("file", "picture", "layout")}, "notes": [*draft.notes, *made["notes"]]}

    def _real_mosfet(self, circuit: str, targets: Mapping[str, Any]) -> tuple[Mapping[str, Any], str]:
        """Design with the threshold and k of the named MOSFET instead of textbook values."""
        number = str(targets.get("part") or "").strip().upper()
        if not number or not {"threshold", "k"} <= set(known_targets(find(circuit))) or targets.get("threshold") or targets.get("k"):
            return targets, ""
        kind = str(targets.get("type") or design(circuit).assumed.get("type", "nmos")).strip().lower()
        check_type(number, kind)
        volts, k = threshold_and_k(self._library, kind, number)
        return {**targets, "threshold": volts, "k": k}, (
            f"Measured on the {number} in Multisim: threshold {volts:.3g} V and k = {k:.3g} A/V^2. A real one of the same type may differ a lot.")

    def _simplified(self, draft: Draft, file: Path) -> dict[str, Any]:
        """What the calculation neglected, for circuits with transistors or op-amps."""
        if draft.kind != "signal" or all(part.kind in PASSIVE for part in draft.parts.values()):
            return {}
        try:
            loaded = export_netlist(self._multisim, file)
            compared = hand_math(self._view(loaded, self._parts(loaded))[1])
        except MultisimLost:  # The file is saved and good, so do not design it again.
            return {}
        return {"hand_math": tidy_numbers(compared)} if compared else {}

    def _with_library_pins(self, part: Wanted) -> Wanted:
        """Packages with several op-amps number their pins, such as 1IN+. Use the first one."""
        if part.kind != "op-amp" or not part.number:
            return part
        pins = self._library.get(part.kind, part.number).pins
        nets = {pin: part.nets[plain] for pin in pins if (plain := pin.removeprefix("1")) in part.nets}
        return replace(part, nets=nets)

    def _built(self, parts: list[Wanted], target: Path, original: Circuit | None, overwrite: bool,
               title: str = "", comment: str = "", buses: Mapping[str, Sequence[str]] | None = None,
               one_rail_per_voltage: bool = True, probes: Sequence[str] = (), wishes: Sequence[Wish] = (),
               before: Made | None = None, connectors: Sequence[str] = ()) -> dict[str, Any]:
        """Draw, and only keep the file if it is the same circuit as the original."""
        notes = [IGBT_NOTE] if any(part.kind == "igbt" for part in parts) else []
        measured = [] if original is None else ["dc", "ac"] if compares_ac(original) else ["dc"]
        request = {"parts": parts, "original": original, "title": title, "comment": comment, "buses": buses,
                   "one_rail_per_voltage": one_rail_per_voltage, "probes": probes, "connectors": connectors}
        with workspace() as folder:
            volts, problem = self._volts(parts, original, Path(folder))
            if problem:
                notes.append(problem)
            draft, photo = Path(folder, target.name), Path(folder, "photo.png")
            drawing = draw(self._library, parts, draft, volts, title=title, comment=comment, buses=buses,
                           one_rail_per_voltage=one_rail_per_voltage, probes=probes, wishes=wishes,
                           start=before.drawing if before else None, connectors=connectors)
            if before and (worse := reason_to_refuse(before.drawing, drawing, wishes, before.asked)):
                raise RequestError(worse)
            made = export_netlist(self._multisim, draft)
            if wrong := wrong_values(drawing.parts, made):
                raise SimulationError("The drawing has other values than asked for, so it was not saved. " + " ".join(wrong[:5]))
            if unread := unread_values(drawing.parts, made):
                notes.append(f"Set, but not read back: {', '.join(unread)}.")
            if original is not None:
                listed = {name.lower(): inside for inside, name in original.sheet_names.items()}
                renamed = {(key := listed.get(old.lower(), old.lower())): key.removesuffix(old.lower()) + new.lower() for old, new in drawing.renamed.items()}
                agree = "DC and AC agree" if "ac" in measured else "The DC values agree"
                try:
                    wrong = differences(self._multisim, original, made, renamed=renamed, wiring=drawing.joined.of_circuit(original))
                except NoStateToCompare:
                    wrong, measured, agree = [], [], "Wiring and values agree"
                    notes.append("Multisim finds no DC voltages for the original either, so only wiring and values were compared, not voltages.")
                if wrong:
                    raise SimulationError("The drawing does not behave like the original, so it was not saved. " + " ".join(wrong[:5]))
                if agree and (lost := left_behind(original, made, renamed)):
                    more = f" And {len(lost) - MOST_LOST} more." if len(lost) > MOST_LOST else ""
                    notes.append(f"{agree}, but this differs from the original and can matter in other analyses: {' '.join(lost[:MOST_LOST])}{more}")
            self._picture(draft, photo)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(draft, target)
            self._drawings.remember(target, request, drawing, wishes, before.corrections + (not before.asked) if before else 0)
            picture = target.with_suffix(".png")
            if overwrite or not picture.exists():
                shutil.copyfile(photo, picture)
            else:
                notes.append(f"{picture.name} already exists and was kept.")
        checked = ["connections", "values", *measured]
        return {"file": str(target), "picture": str(picture), "parts": len(drawing.parts), "checked": checked,
                "layout": layout_of(drawing), "notes": [*notes, *drawing.notes]}

    def _volts(self, parts: list[Wanted], original: Circuit | None, folder: Path) -> tuple[dict[str, float], str]:
        """The drawing puts high voltages on top, so simulate first. Works without, but looks worse."""
        try:
            if original is None:
                rough = folder / "rough.ms14"
                try:
                    draw(self._library, parts, rough, seeds=1)
                except RouteError:  # One attempt may fail. The real drawing gets more.
                    return {}, ""
                circuit = export_netlist(self._multisim, rough)
                volts = bias_of(simulate(self._multisim, circuit, OperatingPoint()))
                return by_pin(circuit, volts, name_numbers(parts)[0]), ""
            return bias_of(simulate(self._multisim, original, OperatingPoint())), ""
        except SimulationError as error:
            return {}, f"The circuit does not simulate yet: {error}"

    @_survives_a_crash
    def picture(self, file: str, picture: str, overwrite: bool = False) -> dict[str, Any]:
        source, target = full_path(file), full_path(picture)
        if target.exists() and not overwrite:
            raise FileExistsError(f"{target} already exists.")
        self._picture(source, target)
        return {"picture": str(target)}

    def _picture(self, source: Path, target: Path) -> None:
        self._multisim.ask("open", path=str(source))
        self._multisim.ask("picture", path=str(target), overwrite=True)
        self._multisim.ask("new")

    # Reading and measuring

    @_survives_a_crash
    def read(self, circuit: str, netlist_file: str = "", overwrite: bool = False) -> dict[str, Any]:
        try:
            found = self._load(circuit)
            parts = self._parts(found)
        except (NetlistError, RequestError) as error:
            if netlist_file or "\n" in circuit.strip() or full_path(circuit).suffix.lower() in NETLISTS:
                raise
            return self._only_connections(full_path(circuit), error)
        roles = find_roles(parts)
        answer = {
            "title": found.title, "parts": {part.name: shown_part(part, roles.names) for part in found.parts},
            "nets": {net: name for net, name in roles.names.items() if net != name},
            "inputs": roles.inputs, "outputs": roles.outputs, "supplies": roles.supplies,
            "warnings": [*found.warnings, *roles.notes],
        }
        if found.buses:
            answer["buses"] = found.buses
        if netlist_file:
            target = full_path(netlist_file)
            if target.suffix.lower() not in NETLISTS:
                raise RequestError(f"The name of a netlist file must end in {', '.join(sorted(NETLISTS))}.")
            if "\n" not in circuit.strip() and _is_same_file(full_path(circuit), target):
                raise RequestError("Give the netlist another name. The original is never changed.")
            write_text(target, found.text, overwrite)
            answer["netlist_file"] = str(target)
        return tidy_numbers(answer)

    def _only_connections(self, file: Path, error: Exception) -> dict[str, Any]:
        seen = read_connections(self._multisim, file)
        return {"title": file.stem, "parts": dict(seen.numbers), "connections": seen.nets, "buses": seen.buses,
                "warnings": [f"Only the connections could be read, so this circuit cannot be simulated or redrawn here: {error}"]}

    @_survives_a_crash
    def measure(self, circuit: str, folder: str = "", overwrite: bool = False, grapher: bool = False) -> dict[str, Any]:
        """With `grapher`, the folder also gets the curves as PDF pages of Multisim's Grapher."""
        if grapher and not folder:
            raise ValueError("Give a `folder` for the Grapher pages.")
        loaded = self._load(circuit)
        targets = study_files(full_path(folder), loaded.title, overwrite) if folder else {}
        parts = self._parts(loaded)
        study = measure(self._multisim, loaded, parts, loose=True)
        answer = with_sheet_names(tidy_numbers({**study.summary, **({"clean_swing": swing} if (swing := clean_swing(self._multisim, study, parts)) else {})}), loaded)
        if targets:
            answer["files"] = save_study(study, targets, overwrite)
            write_excel(study, targets["excel"])
            answer["files"]["excel"] = str(targets["excel"])
        for kind in ("ac", "transient") if grapher else ():
            if kind in study.runs:
                page = graph_page(*study.runs[kind], study.results[kind], study.roles)
                answer["files"][f"{kind}_pdf"] = str(print_page(page, targets[f"{kind}_pdf"]))
        return answer

    @_survives_a_crash
    def sweep(self, circuit: str, vary: str, values: Sequence[Any] = (), start: Any = None, stop: Any = None, count: int = 5,
              even_ratio: bool = False, analysis: str = "", settings: Mapping[str, Any] | None = None,
              nets: Sequence[str] = (), save_as: Sequence[str] = (), overwrite: bool = False,
              title: str = "", cursors: Sequence[Any] | None = None) -> dict[str, Any]:
        """Without an analysis: gain, band, resistances and DC levels for every value. With one: its curves together."""
        if bool(values) == (start is not None and stop is not None):
            raise ValueError("Give either `values`, or `start` and `stop`.")
        if analysis and analysis not in ANALYSES:
            raise ValueError(f"Unknown analysis '{analysis}'. Use one of: {', '.join(ANALYSES)}.")
        points = [number(value, vary) for value in values] or steps(number(start, "start"), number(stop, "stop"), count, even_ratio)
        if len(points) > (most := MOST_CURVES if analysis else MOST_MEASURED):
            raise ValueError(f"That is {len(points)} steps; at most {most} fit here.")
        chosen = _analysis(analysis, settings or {}) if analysis else None
        targets = _targets(save_as, chosen, overwrite)
        loaded = self._load(circuit)
        roles = find_roles(self._parts(loaded))
        named = renamed(loaded, roles.names)
        heat = vary.strip().lower() == TEMPERATURE
        name = TEMPERATURE if heat else next((part.name for part in named.parts if vary.strip().lower() in (part.name.lower(), named.on_sheet(part.name).lower())), vary)

        helped: list[str] = []

        def at(value: float) -> Circuit:
            return replace(named, settings=(*named.settings, f".options temp={value!r}")) if heat else with_value(named, name, value)

        if not analysis:
            result = table(name, points, lambda value: self._row(at(value), nets, helped))
        else:
            def run(value: float) -> Result:
                return simulate(self._multisim, at(value), chosen)
            first, _, helped = simulate_loose(self._multisim, at(points[0]), chosen)
            if helped:
                named = tied(named)  # All curves get the same help.
            ends = [f"V({net})" for net in roles.outputs if first.axis and f"V({net})" in first.traces]
            shown = [trace_name(first, net) for net in nets] or ends or list(interesting(first, roles, named.nodes))[:MOST_VALUES]
            if first.axis:
                result = curves(name, points, run, shown)
            else:
                result = table(name, points, lambda value: {net: abs(run(value)[net][0]) if isinstance(first[net][0], complex) else run(value)[net][0] for net in shown})
        answer: dict[str, Any] = {"vary": name, "analysis": analysis or "measured"}
        if result.axis == name:
            answer["table"] = [dict(zip((name, *result.traces), row)) for row in zip(result.points, *result.traces.values())]
        else:
            answer["values"] = {key: found for key, found in digest(result, result.traces, len(result.traces)).items()}
        if targets:
            def page() -> Page:
                return graph_page(named if heat else at(points[0]), chosen, first, roles, nets, title, _places(cursors), None, name, points, result)
            answer["files"] = [str(print_page(page(), target) if _is_pdf(target) else save(result, target, (), overwrite)) for target in targets]
        return without_gaps(tidy_numbers({**answer, "warnings": [*loaded.warnings, *dict.fromkeys(helped), *silent_ac(result)]}))

    def _row(self, circuit: Circuit, nets: Sequence[str], helped: list[str]) -> dict[str, float | None]:
        study = measure(self._multisim, circuit, self._parts(circuit), loose=True)
        helped += study.helped
        found: dict[str, float | None] = {}
        if study.summary["gain"]:
            its = signal_numbers(study)
            several = len(study.summary["gain"]) > 1
            found = {key: value for key, value in its.items() if key not in {"not_clipped", "all_active"} and key.startswith("gain:") <= several}
        volts = study.summary["dc_volts"]
        wanted_nets = nets or study.roles.outputs or list(volts)[:MOST_VALUES]
        known = {net.lower(): net for net in volts}
        for net in wanted_nets:
            if net.lower() not in known:
                raise KeyError(f"There is no net '{net}'. Nets: {', '.join(volts)}.")
            found[f"V({known[net.lower()]}) dc"] = volts[known[net.lower()]]
        return {**found, "supply_power_w": study.summary.get("supply_power_w")}

    @_survives_a_crash
    def simulate(self, circuit: str, analysis: str, settings: Mapping[str, Any] | None = None,
                 nets: Sequence[str] = (), temperature: float | None = None, save_as: Sequence[str] = (),
                 overwrite: bool = False, title: str = "", cursors: Sequence[Any] | None = None) -> dict[str, Any]:
        if analysis not in ANALYSES:
            raise ValueError(f"Unknown analysis '{analysis}'. Use one of: {', '.join(ANALYSES)}.")
        chosen = _analysis(analysis, settings or {})
        targets = _targets(save_as, chosen, overwrite)
        loaded = self._load(circuit)
        roles = find_roles(self._parts(loaded))
        named = renamed(loaded, roles.names)
        result, named, helped = simulate_loose(self._multisim, named, chosen, temperature)
        shown = {name: result[name] for name in nets} or interesting(result, roles, named.nodes)
        answer = {"analysis": analysis, "values": digest(result, shown), "warnings": [*loaded.warnings, *helped, *silent_ac(result)]}
        if targets:
            def page() -> Page:
                return graph_page(named, chosen, result, roles, nets, title, _places(cursors), temperature)
            answer["files"] = [str(print_page(page(), target) if _is_pdf(target) else
                                   save(result, target, nets or (tuple(shown) if target.suffix == ".svg" else ()), overwrite))
                               for target in targets]
        return tidy_numbers(answer)

    def _load(self, circuit: str) -> Circuit:
        """A design file, a netlist file, or the netlist itself."""
        if "\n" in circuit.strip():
            return read_netlist(circuit)
        file = full_path(circuit)
        if file.suffix.lower() in NETLISTS:
            return read_netlist(file.read_text("utf-8", errors="replace"))
        return export_netlist(self._multisim, file)

    def _parts(self, circuit: Circuit) -> list[Wanted]:
        return self._named(from_netlist(circuit))

    def _named(self, parts: Sequence[Wanted]) -> list[Wanted]:
        named = (self._with_pin_names(part) for part in parts)
        # `1IN+` of a package with several op-amps does the same as `IN+` of a single one.
        return [replace(p, nets={pin.removeprefix("1"): net for pin, net in p.nets.items()}) if is_package(p) and not is_logic(p.kind) else p for p in named]

    def _with_pin_names(self, part: Wanted) -> Wanted:
        by_maker = replace(part, nets=dict(zip(OPAMP_ORDER, part.nets.values())))
        is_opamp = part.kind == "op-amp" and part.nets.keys() == set("01234")
        if is_opamp and "/" in part.number:  # A maker's model, such as LM358/NS. The part itself is not known.
            return by_maker
        try:
            return with_pin_names(part, self._library.get(part.kind, part.number))
        except PartError:
            if is_opamp:
                return by_maker
            if is_logic(part.kind):
                return part  # Its netlist tells which pins are outputs. That is enough to measure it.
            raise


def _usable_buses(circuit: Circuit) -> dict[str, list[str]]:
    """Buses of the old drawing. Lines that nothing uses, and supplies, are left out."""
    rails = find_rails(from_netlist(circuit))
    nets = {net.lower(): net for net in circuit.nodes}
    found, seen = {}, set()
    for name, lines in circuit.buses.items():
        mine = [nets[line.lower()] for line in lines if line.lower() in nets and nets[line.lower()] not in rails and line.lower() not in seen]
        seen |= {net.lower() for net in mine}
        if len(mine) > 1 and name.lower() not in nets:
            found[name] = mine
    return found


def _compared(old: Mapping[str, float | None], new: Mapping[str, float | None]) -> dict[str, list[float | None]]:
    """Everything that moved by more than a percent: the target, and what it cost elsewhere."""
    found = {}
    for what in dict.fromkeys([*old, *new]):
        a, b = old.get(what), new.get(what)
        if what not in YES_OR_NO and not what.startswith("gain:") and (a or b) and (not a or not b or abs(b / a - 1) > 0.01):
            found[what] = [a, b]
    return found


# Requests


def _usual_names(parts: Sequence[Wanted], buses: Mapping[str, Sequence[str]] | None, nets_too: bool) -> tuple[list[Wanted], dict[str, str], list[str]]:
    """Name what the request left unnamed, and say so."""
    numbered = [part if part.name else replace(part, name=f"unnamed{i}") for i, part in enumerate(parts)]
    roles = find_roles(numbered)
    outputs = [net for net, name in roles.names.items() if name in roles.outputs]
    named = name_parts(parts, outputs)
    fresh = [new.name for old, new in zip(parts, named) if not old.name]
    nets = net_names(named, find_roles(named), buses) if nets_too else {}
    notes = [f"Usual names were given to {', '.join(fresh)}."] if fresh else []
    notes += [f"Usual net names: {', '.join(f'{old} is now {new}' for old, new in nets.items())}."] if nets else []
    return with_net_names(named, nets), nets, notes


def _with_output_names(parts: list[Wanted], buses: Mapping[str, Sequence[str]] | None, known: Sequence[Wanted]) -> tuple[list[Wanted], dict[str, str]]:
    """The output depends on the kind of amplifier, so a reader should see it. Names in the file stay.

    `known` are the same parts with the names of their pins, which tell an output from an input.
    """
    roles = find_roles(known)
    outputs = {net for net, name in roles.names.items() if name in roles.outputs}
    nets = {old: new for old, new in net_names(parts, roles, buses).items() if old in outputs}
    return with_net_names(parts, nets), nets


def _moved_names(nets: Sequence[str], new: Mapping[str, str]) -> list[str]:
    return [new.get(net, net) for net in nets]


def _new_names(draft: Draft, rename: Mapping[str, str]) -> dict[str, str]:
    """Names the user wants for parts and nets. Parts go first when both have the same name."""
    nets = {net for part in draft.parts.values() for net in part.nets.values()} - {"0"}
    for old, now in rename.items():
        if old not in draft.parts and old not in nets:
            raise DesignError(f"There is no part or net '{old}'. Parts: {', '.join(draft.parts)}. Nets: {', '.join(sorted(nets))}.")
        pattern = r"[A-Za-z]\w*" if old in draft.parts else r"[-+]?\w[-+\w]*"
        if not re.fullmatch(pattern, str(now)):
            raise DesignError(f"'{now}' is not a usable name.")
    names_ = [rename.get(name, name).lower() for name in draft.parts]
    ends = [rename.get(net, net).lower() for net in nets]
    for group in (names_, ends):
        if twice := next((name for name in group if group.count(name) > 1), None):
            raise DesignError(f"The name '{twice}' would be used twice.")
    return dict(rename)


def _moved(part: Wanted, new: Mapping[str, str]) -> Wanted:
    return replace(part, name=new.get(part.name, part.name), nets={pin: new.get(net, net) for pin, net in part.nets.items()})


def _renamed_draft(draft: Draft, new: Mapping[str, str]) -> dict[str, Wanted]:
    return {moved.name: moved for moved in (_moved(part, new) for part in draft.parts.values())}


def _with_value(part: Wanted, changed: Mapping[str, tuple[float, float]]) -> Wanted:
    return replace(part, values={"resistance": changed[part.name][1]}) if part.name in changed else part


def _part_text(part: Wanted) -> str:
    nets = " ".join(f"{pin}={net}" for pin, net in part.nets.items())
    units = {"resistance": "ohm", "capacitance": "F", "inductance": "H", "voltage": "V", "amplitude": "V", "frequency": "Hz"}
    values = ", ".join(engineering(float(value), units[name]) for name, value in part.values.items() if name in units)
    return f"{part.kind} {part.number or values}: {nets}".replace(" :", ":")


def nets_on_sheet(parts: Sequence[Wanted], connections: Mapping[str, Sequence[str]]) -> dict[tuple[str, str], str]:
    """The net at each pin of the sheet, called as in the netlist where any other pin tells that name."""
    names = {(part.name.lower(), pin): net for part in parts for pin, net in part.nets.items()}
    found = {}
    for net, pins in connections.items():
        ends = [(name.lower(), pin) for name, _, pin in (end.rpartition(".") for end in pins)]
        ours = next((names[end] for end in ends if end in names), net)
        found |= dict.fromkeys(ends, ours)
    return found


def _listed_name(circuit: Circuit, name: str) -> str:
    """How the netlist calls a part of the sheet."""
    try:
        return circuit.part(name).name
    except KeyError:
        return name  # Such as an op-amp, which has another letter there.


def full_path(name: str) -> Path:
    path = Path(name.strip().strip('"')).expanduser()
    if not path.is_absolute():
        raise ValueError(f"Give the full path, such as C:\\Users\\me\\Documents\\{path.name}.")
    return path


def _is_same_file(one: Path, other: Path) -> bool:
    """The same file can be written in several ways, such as `a\\..\\a\\file`, or have a second name."""
    return one.resolve() == other.resolve() or one.exists() and other.exists() and one.samefile(other)


def _check_target(target: Path, overwrite: bool) -> None:
    if target.suffix.lower() != ".ms14":
        raise RequestError("The file name must end in .ms14.")
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} already exists.")


def _analysis(name: str, settings: Mapping[str, Any]) -> Any:
    kind = ANALYSES[name]
    known = kind.__dataclass_fields__
    if unknown := sorted(settings.keys() - known.keys()):
        raise ValueError(f"The {name} analysis has no setting '{unknown[0]}'. It has: {', '.join(known) or 'none'}.")
    values = {key: value if key in ("source", "output") else number(value, key) for key, value in settings.items()}
    try:
        return kind(**values)
    except TypeError:
        missing = [key for key in known if key not in values and not hasattr(kind, key)]
        raise ValueError(f"The {name} analysis needs: {', '.join(missing)}.") from None


def _targets(names_: Sequence[str], analysis: Any, overwrite: bool) -> list[Path]:
    """Check everything that can be wrong with the files before the work starts."""
    files = [full_path(name) for name in names_]
    for file in files:
        if file.exists() and not overwrite:
            raise FileExistsError(f"{file} already exists.")
        if _is_pdf(file) and not isinstance(analysis, ON_THE_GRAPHER):
            raise ValueError("A PDF is a page of Multisim's Grapher, which needs curves: an ac, dc sweep or transient analysis. "
                             "Save other results as .xlsx or .csv.")
    return files


def _is_pdf(file: Path) -> bool:
    return file.suffix.lower() == ".pdf"


def _places(cursors: Sequence[Any] | None) -> list[float] | None:
    return None if cursors is None else [number(place, "cursor") for place in cursors]
