# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Turn a list of parts into a clean Multisim design."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import chain, combinations, count
from pathlib import Path

from ..connection import workspace
from ..files import read_design, write_xml
from ..netlist import Circuit
from ..parts import Library, PartError, Sheet, Template, place, with_model, with_source, with_values
from ..parts.logic import CHIP, POWER_PINS, is_logic, is_supply_name, output_pins, real_pin
from ..parts.sections import LETTERS, gate, gates_of, pin_of_gate
from ..parts.settings import SETTING_DEFAULTS, SETTINGS
from ..parts.template import as_connector, simulation_pins
from ..parts.values import DEFAULTS, short, size_text
from .arrange import Placed, arrange_and_judge
from .block import Block, around, blocks_of, overlaps, Tag
from .bus import BusLine, check_buses, height_under, is_tap_wire, lay_out, wires_of, write_bus
from .bus import ROOM as BUS_ROOM
from .groups import NAME_AT, SIGNAL, Link, area_of, is_linked, joined, link_blocks, own_net, side_by_side, split
from .helpers import in_order
from .check import untidy, wrong_connections
from .names import comment_lines, is_chosen, line_box, lowered, name_spots, show_names, write_size, write_texts
from .page import PAGES, Page, page_for, set_page
from .readable import habits, price
from .request import GROUND, RequestError, Wanted, is_open, logic_pins
from .route import RouteError, Routes, route
from .probes import Spot, covered, probe_spot, write_probe
from .shape import GRID, Box, Point, Shape, pin_lines, text_width, write_labels
from .symbols import level_symbols
from .supplies import Joined, join_supplies
from .wires import connect, sheet_pins
from .wishes import Wish, shortfall

EDGE = (6 * GRID, 7 * GRID)  # Free space at the top left of the sheet.
FRAME = 3 * GRID  # The frame of the sheet, with a little space.
LARGER_SHEET = 40.0
WIDER = (1.0, 1.3, 1.7, 2.2)  # Times as far apart.
MANY_PARTS = 30  # Above this every drawing takes long, so fewer are tried.
UNTIDY = 60.0
SEEDS = 16  # Drawings to try. The best one is kept.
MANY_CHIP_PINS, CHIP_SEEDS = 80, 4  # Between chips with many wires each drawing takes a minute.
NO_PROBE = 60.0  # For a probe that finds no room.
STYLES = (False, True)  # Compact, and with the parts in rows.
UNCONVENTIONAL = 0.4  # Of what the search pays for parts that are turned or placed in an unusual way.
IN_ROWS_FROM = 11  # Parts of one circuit.
SEARCH_TWICE = 22  # Parts. A second search of a larger circuit takes too long.
ON_BOTH_SIDES = 6  # A bus with this many separate circuits gets them above and below it. One row would be too long.
MOST_TRIES = 16  # As long as no drawing has room for all wires.
ISLANDS_APART = 5 * GRID  # Along a bus, with room for a wire on both sides.
RAIL_PINS = 2  # A supply with this many users gets symbols instead of wires.


@dataclass(frozen=True)
class Drawing:
    parts: tuple[Wanted, ...]
    templates: tuple[Template, ...]
    placed: tuple[Placed, ...]
    routes: Routes
    rails: Mapping[str, float]
    problems: tuple[str, ...]  # What makes it hard to read. Empty for a clean drawing.
    notes: tuple[str, ...] = ()  # Changes the user should know about.
    names: Mapping[str, Point] = field(default_factory=dict)  # Where the net names stand.
    buses: tuple[BusLine, ...] = ()
    habits: Mapping[str, Sequence[str]] = field(default_factory=dict)  # Drawing habits that are broken, and by which parts.
    page: Page = PAGES[0]
    joined: Joined = Joined()  # Supplies of equal voltage that became one.
    probes: Mapping[str, Spot] = field(default_factory=dict)
    links: tuple[Link, ...] = ()  # Named connectors between separate circuits.
    in_rows: bool = False
    below: tuple[str, ...] = ()  # The parts under the bus.
    renamed: Mapping[str, str] = field(default_factory=dict)  # Parts that Multisim cannot give the name asked for.


@dataclass(frozen=True)
class _Try:
    """One way to draw a circuit, and what is wrong with it."""

    score: float
    placed: list[Placed]
    in_rows: bool
    steps: int = 0  # Small steps in its wires.
    below: frozenset[int] = frozenset()  # The parts under the bus, counted within the circuit.


class DrawError(RuntimeError):
    """The saved drawing is not the circuit that was asked for."""


def draw(library: Library, parts: Sequence[Wanted], file: Path, volts: Mapping[str, float] | None = None,
         overwrite: bool = False, seeds: int = SEEDS, title: str = "", comment: str = "",
         buses: Mapping[str, Sequence[str]] | None = None, one_rail_per_voltage: bool = True, probes: Sequence[str] = (),
         wishes: Sequence[Wish] = (), start: Drawing | None = None, connectors: Sequence[str] = ()) -> Drawing:
    """Draw a circuit, save it as `.ms14` and check it with Multisim's own netlist."""
    if file.suffix.lower() != ".ms14":
        raise RequestError("The file name must end in .ms14.")
    if file.exists() and not overwrite:
        raise FileExistsError(f"{file} already exists.")
    lines = comment_lines(comment)
    drawing = plan(library, parts, volts, seeds, lowered(lines), buses, one_rail_per_voltage, probes, wishes, start, connectors)
    with workspace() as folder:
        sheet, saved = Path(folder, "sheet.xml"), Path(folder, "sheet.ms14")
        design = write(library, drawing)
        write_texts(design, title.strip(), lines)
        if drawing.names:
            show_names(design)
        for number, spot in enumerate(drawing.probes.values(), start=1):
            write_probe(design, number, spot)
        write_xml(design, sheet)
        multisim = library.multisim
        multisim.ask("open", path=str(sheet))
        multisim.ask("save", path=str(saved))
        multisim.ask("open", path=str(saved))
        wrong = wrong_connections(drawing.parts, multisim.ask("netlist_report"))
        if wrong:
            raise DrawError("The drawing does not match the request. " + " ".join(wrong[:5]))
        multisim.ask("save", path=str(file), overwrite=overwrite)
        multisim.ask("open", path=str(file))
    return drawing


def plan(library: Library, parts: Sequence[Wanted], volts: Mapping[str, float] | None = None, seeds: int = SEEDS, lower: int = 0,
         buses: Mapping[str, Sequence[str]] | None = None, one_rail_per_voltage: bool = True, probes: Sequence[str] = (),
         wishes: Sequence[Wish] = (), start: Drawing | None = None, connectors: Sequence[str] = ()) -> Drawing:
    """Place the parts and route the wires. Nothing is written yet.

    With `start`, an earlier drawing of the same circuit is changed a little to meet the wishes.
    """
    _check(parts)
    if unknown := {net.lower() for net in probes} - {net.lower() for part in parts for net in part.nets.values()}:
        raise RequestError(f"There is no net '{sorted(unknown)[0]}' to put a probe on.")
    volts = volts or {}
    templates = [_template(library, part) for part in parts]
    parts = [with_pin_names(part, template) for part, template in zip(parts, templates)]
    parts, templates, unwired = _without_chip_supplies(parts, templates)
    ends = _open_ends(parts)
    supplies = Joined()
    if one_rail_per_voltage:
        on_a_bus = {net for nets in (buses or {}).values() for net in nets}
        needed = {part.name: template for part, template in zip(parts, templates)}
        parts, supplies = join_supplies(parts, find_rails(parts), GROUND, on_a_bus)
        templates = [needed[part.name] for part in parts]
    before = [part.name for part in parts]
    parts, numbers = name_numbers(parts)
    parts, packages = name_packages(parts, templates)
    renamed = {old: part.name for old, part in zip(before, parts) if old != part.name}
    parts, templates = _with_gates(parts, templates)
    parts = [replace(p, nets={pin: net for pin, net in p.nets.items() if not is_open(net)}) for p in parts]
    parts, notes = _name_supplies(parts)
    parts, templates = _in_fixed_order(parts, templates)
    notes = [*unwired, *supplies.notes, *numbers, *packages, *notes]
    rails = find_rails(parts)
    volts = {**volts, **rails}  # A supply may just have been given another name.
    buses = buses or {}
    check_buses(buses, parts, rails)
    turned = {wish.part: wish.turn for wish in wishes if wish.turn}
    moved = [wish for wish in wishes if not wish.turn]
    on_bus = {net for nets in buses.values() for net in nets}
    groups, local, marks = split(parts, rails, () if buses else connectors, ends - on_bus)
    if buses:  # The bus joins them.
        groups = [[index for group in groups for index in group]]
    volts |= {net: volts.get(own_net(net), 0.0) for part in local for net in part.nets.values() if is_linked(net)}
    options = [blocks_of(p, t, f"{p.name}\n{value_text(p)}".strip(), rails, volts, turned.get(p.name)) for p, t in zip(local, templates)]
    options += [link_blocks(mark, own_net(mark.nets["1"]) in ends) for mark in marks]
    alone = [i for i in range(len(parts)) if not options[i][0].pins]
    if fixed := {name for wish in moved for name in (wish.part, wish.other)} & {parts[i].name for i in alone}:
        raise RequestError(f"{sorted(fixed)[0]} feeds a rail and stands beside the circuit. It cannot be moved to another part.")
    supplies_at = [min(options[i], key=lambda b: b.cost) for i in alone]
    groups = [mine for group in groups if (mine := [i for i in group if i not in alone])]
    if start:
        groups = [[index for group in groups for index in group]] if groups else []
    everything = _Circuit([*local, *marks], options, rails, volts, on_bus, moved, buses, probes, wishes, lower)
    seeds = min(seeds, max(2, 4 * MANY_PARTS // len(parts))) if len(parts) > MANY_PARTS else seeds
    if any(part.kind == CHIP for part in parts) and sum(len(part.nets) for part in parts) > MANY_CHIP_PINS:
        seeds = min(seeds, CHIP_SEEDS)
    tries = _alike([[_best(everything, group, supplies_at if len(groups) == 1 else [], seeds, start, style) for style in styles]
                    for group, styles in _styles(everything, groups, start)])
    where: dict[int, Placed] = {}
    for group, placed in zip(groups, side_by_side([one.placed for one in tries], PAGES[0].room[0]) if len(tries) > 1 else [one.placed for one in tries]):
        where |= dict(zip(group, placed))
    order = [*where, *alone]
    where = dict(zip(order, _add_supplies([where[i] for i in where], supplies_at, lower)))
    placed = [where[i] for i in range(len(parts) + len(marks))]
    below = frozenset(group[i] for one, group in zip(tries, groups) for i in one.below)
    lines, routes = everything.wired(range(len(placed)), placed, below)
    if inward := _off_the_frame(routes):
        placed = [replace(its, x=its.x + inward[0], y=its.y + inward[1]) for its in placed]
        lines, routes = everything.wired(range(len(placed)), placed, below)
    for one, group in zip(tries, groups):
        if one.in_rows:
            placed = level_symbols(placed, group, routes, rails)
    page = _page_with_wires(_page(placed, lines), routes)
    problems = untidy(everything.parts, placed, routes, (EDGE[0] + page.room[0], EDGE[1] + page.room[1]))
    faults = habits(everything.parts, placed, routes, rails)
    wires = {net: paths for net, paths in routes.paths.items() if not is_tap_wire(net)}
    others = [path for net, paths in routes.paths.items() if is_tap_wire(net) for path in paths]
    busy = [*_taken(placed), *(_tap_room(line) for line in lines)]
    probed, missed = _probe_places(probes, placed, routes, lines)  # Before the names, which have more places to go.
    notes += [f"No probe on {', '.join(missed)}: a supply rail has no wire of its own, or there is no free space."] if missed else []
    linked = {net for net in wires if is_linked(net)}  # Their connectors show the name.
    names = name_spots(wires, [*busy, *(box for spot in probed.values() for box in covered(spot))], {*rails, *linked}, others)
    if nameless := [net for net in wires if is_chosen(net) and net not in names and net not in rails and net not in linked]:
        notes.append(f"No free space to show the name of net {', '.join(sorted(nameless))}. It is kept in the file.")
    links = tuple(Link(own_net(mark.nets["1"]), its) for mark, its in zip(marks, placed[len(parts):]))
    return Drawing(tuple(parts), tuple(templates), tuple(placed[:len(parts)]), routes, rails, tuple(problems), tuple(notes), names, tuple(lines),
                   faults, page, supplies, probed, links, any(one.in_rows for one in tries),
                   tuple(parts[i].name for i in sorted(below)), renamed)


@dataclass(frozen=True)
class _Circuit:
    """Everything the search needs to know, for all parts of the sheet."""

    parts: Sequence[Wanted]
    options: Sequence[Sequence[Block]]
    rails: Mapping[str, float]
    volts: Mapping[str, float]
    on_bus: set[str]
    moved: Sequence[Wish]
    buses: Mapping[str, Sequence[str]]
    probes: Sequence[str]
    wishes: Sequence[Wish]
    lower: int

    def wired(self, group: Sequence[int], placed: Sequence[Placed], below: Collection[int] = ()) -> tuple[list[BusLine], Routes]:
        above = [its for i, its in enumerate(placed) if i not in below and its.block.pins] if below else placed
        lines = lay_out(self.buses, [self.parts[i] for i in group], placed, area_of(above)[3], below)
        return lines, _route(placed, lines)


def _best(circuit: _Circuit, group: Sequence[int], supplies: Sequence[Block], seeds: int, start: Drawing | None, in_rows: bool) -> _Try:
    """The best of several drawings of one circuit."""
    before = {part.name: at for part, at in zip(start.parts, start.placed)} if start else {}
    before |= {f"connector {number}": link.placed for number, link in enumerate(start.links)} if start else {}
    marks = [i for i in group if circuit.parts[i].kind == "connector"]
    earlier = [before.get(circuit.parts[i].name) or before[f"connector {marks.index(i)}"] for i in group] if start else []
    best: _Try | None = None
    trouble: RouteError | None = None
    below = {i for i, at in enumerate(group) if start and circuit.parts[at].name in start.below}
    tasks = [(circuit, group, supplies, seed, in_rows, earlier, below) for seed in range(max(seeds, MOST_TRIES))]
    for done, found in enumerate(chain(in_order(_tried, tasks[:seeds], RouteError), in_order(_tried, tasks[seeds:], RouteError)), 1):
        if isinstance(found, RouteError):
            trouble = found
            continue
        if best is None or found.score < best.score:
            best = found
        if done >= seeds:
            break
    if best is None:
        raise trouble or RouteError("The circuit could not be drawn.")
    has_amplifier = any(circuit.parts[i].kind.startswith("op-amp") for i in group)  # Their search is strict from the start.
    if best.steps and not start and not has_amplifier and len(group) <= SEARCH_TWICE:  # They often come from a wire that has to avoid a pin, so search again with that in mind.
        again = in_order(_tried, [(*task, True) for task in tasks[:seeds]], RouteError)
        best = min([best, *(found for found in again if not isinstance(found, RouteError))], key=lambda found: found.score)
    return best


def _styles(circuit: _Circuit, groups: Sequence[Sequence[int]], start: Drawing | None) -> list[tuple[Sequence[int], tuple[bool, ...]]]:
    """Small bias circuits may be compact. Amplifiers and larger circuits read best with their parts in rows, except round op-amps."""
    if start:
        return [(group, (start.in_rows,)) for group in groups]
    largest = max((len(group) for group in groups), default=0)
    kinds = {part.kind for part in circuit.parts}
    if any(kind.startswith("op-amp") for kind in kinds) or largest > MANY_PARTS:  # One long row would not fit the sheet.
        return [(group, (False,)) for group in groups]
    if sum((part.kind == "dc voltage" or part.kind.startswith(SIGNAL)) and bool(options[0].pins) for part, options in zip(circuit.parts, circuit.options)) > 1:
        return [(group, (True,)) for group in groups]  # Test circuits: their sources stand on one level.
    has_signal = any(kind.startswith(SIGNAL) for kind in kinds) and any(len(part.nets) > 2 for part in circuit.parts)
    return [(group, STYLES if largest < IN_ROWS_FROM and not has_signal else (True,)) for group in groups]


def _alike(tries: Sequence[Sequence[_Try]]) -> list[_Try]:
    """Circuits side by side are drawn in the same style: the one that suits them best together."""
    if not tries:
        return []
    style = min(range(len(tries[0])), key=lambda i: sum(one[i].score for one in tries))
    return [one[style] for one in tries]


def _tried(circuit: _Circuit, group: Sequence[int], supplies: Sequence[Block], seed: int, in_rows: bool, earlier: Sequence[Placed],
           below: Collection[int] = (), strict: bool = False) -> _Try:
    parts = [circuit.parts[i] for i in group]
    names = {part.name for part in parts}
    islands = [list(range(len(group)))] if earlier else _islands(circuit, group)
    placed, oddity = [], 0.0
    for island in islands:
        its, odd = arrange_and_judge([parts[i] for i in island], [circuit.options[group[i]] for i in island], circuit.rails, circuit.volts, seed,
                                     on_bus=circuit.on_bus, wishes=circuit.moved, start=earlier, in_rows=in_rows, strict=strict)
        placed, oddity = [*placed, *its], oddity + odd
    placed = [its for _, its in sorted(zip(chain(*islands), placed), key=lambda one: one[0])]
    rows = _two_rows(islands, placed, circuit.on_bus) if len(islands) > 1 else [[[i for i in range(len(group)) if (i in below) == low]] for low in (False, True)] if below else []
    below = frozenset(i for island in rows[1] for i in island) if rows else frozenset()
    placed, lines, routes = _wired_with_room(circuit, group, placed, any(part.kind == CHIP for part in parts), rows)
    page = _page(_add_supplies(placed, supplies, circuit.lower), lines)
    problems = untidy(parts, placed, routes, (1e9, 1e9))
    faults = habits(parts, placed, routes, circuit.rails)
    mine = {net.lower() for part in parts for net in part.nets.values()}
    homeless = _probe_places([net for net in circuit.probes if net.lower() in mine], placed, routes, lines)[1]
    missing = unmet([wish for wish in circuit.wishes if wish.part in names], parts, placed)
    score = routes.cost + UNTIDY * (len(problems) + len(missing)) + LARGER_SHEET * PAGES.index(page) + price(faults) + NO_PROBE * len(homeless)
    score += UNCONVENTIONAL * oddity
    return _Try(score, placed, in_rows, routes.steps, below)


def _wired_with_room(circuit: _Circuit, group: Sequence[int], placed: list[Placed], has_chips: bool,
                     rows: Sequence[Sequence[Sequence[int]]] = ()) -> tuple[list[Placed], list[BusLine], Routes]:
    """Between chips with many wires there may be no room for all of them, or parts end up on top of each other. Then the parts move away from each other."""
    below = {i for island in rows[1] for i in island} if rows else ()
    for more in WIDER if has_chips else ():
        apart = [replace(its, x=round(its.x * more / GRID) * GRID, y=round(its.y * more / GRID) * GRID) for its in placed]
        apart = _beside_the_bus(rows, apart) if rows else apart
        if more < WIDER[-1] and _any_touch(apart):
            continue
        try:
            return apart, *circuit.wired(group, apart, below)
        except RouteError:
            continue
    placed = _beside_the_bus(rows, placed) if rows else placed
    return placed, *circuit.wired(group, placed, below)


def _islands(circuit: _Circuit, group: Sequence[int]) -> list[list[int]]:
    """The circuits that only a bus joins, if there are too many for one row above it."""
    parts = [circuit.parts[i] for i in group]
    if len(circuit.buses) != 1:
        return [list(range(len(parts)))]
    of = joined(parts, {*circuit.rails, *circuit.on_bus})
    found = [[i for i, its in enumerate(of) if its == one] for one in dict.fromkeys(of)]
    return found if len(found) >= ON_BOTH_SIDES else [list(range(len(parts)))]


def _two_rows(islands: Sequence[Sequence[int]], placed: Sequence[Placed], on_bus: Collection[str]) -> list[list[Sequence[int]]]:
    """The largest circuit stands above the bus. Pins look at the bus, and any other circuit goes where the row is shorter."""
    largest = max(islands, key=len)
    rows: list[list[Sequence[int]]] = [[largest], []]
    lengths = [_width(largest, placed), 0.0]
    looks = {id(island): sum(way[1] for i in island for net, _, _, way in placed[i].block.pins if net in on_bus) for island in islands}
    for island in sorted(islands, key=lambda one: not looks[id(one)]):  # First those that have only one good side.
        if island is not largest:
            down = looks[id(island)]
            row = (0 if down > 0 else 1) if down else lengths.index(min(lengths))
            rows[row].append(island)
            lengths[row] += _width(island, placed)
    return [sorted(row, key=lambda one: (one is not largest, islands.index(one))) for row in rows]


def _width(island: Sequence[int], placed: Sequence[Placed]) -> float:
    left, _, right, _ = area_of([placed[i] for i in island])
    return right - left + ISLANDS_APART


def _beside_the_bus(rows: Sequence[Sequence[Sequence[int]]], placed: Sequence[Placed]) -> list[Placed]:
    """One row stands on the level just above the bus, the other one just below it."""
    found = list(placed)
    under = height_under(0.0) + BUS_ROOM
    for row, is_below in zip(rows, (False, True)):
        x = 0.0
        for island in row:
            left, top, right, bottom = area_of([placed[i] for i in island])
            dx, dy = _snap(x - left), _snap(under - top) if is_below else _snap(-bottom)
            for i in island:
                found[i] = replace(placed[i], x=placed[i].x + dx, y=placed[i].y + dy)
            x += right - left + ISLANDS_APART
    return found


def _any_touch(placed: Sequence[Placed]) -> bool:
    boxes = [_at(its.block.box, its) for its in placed]
    return any(overlaps(a, b) for a, b in combinations(boxes, 2))


def _page(placed: Sequence[Placed], lines: Sequence[BusLine]) -> Page:
    left, top, right, bottom = around([area_of(placed), *(line.box for line in lines)])
    return page_for(right - left, bottom - top)


def _off_the_frame(routes: Routes) -> tuple[int, int] | None:
    """How far the drawing has to move, so that no wire lies on the left or upper frame of the sheet."""
    spots = [spot for paths in routes.paths.values() for path in paths for spot in path]
    right, down = (max(0, FRAME - _snap(min((spot[axis] for spot in spots), default=FRAME))) for axis in (0, 1))
    return (right, down) if right or down else None


def _page_with_wires(page: Page, routes: Routes) -> Page:
    """A larger sheet if a wire would lie on the right or lower frame."""
    spots = [spot for paths in routes.paths.values() for path in paths for spot in path]
    x, y = (max((spot[axis] for spot in spots), default=0) for axis in (0, 1))
    return next((one for one in PAGES[PAGES.index(page):] if x <= one.width - FRAME and y <= one.height - FRAME), PAGES[-1])


def unmet(wishes: Sequence[Wish], parts: Sequence[Wanted], placed: Sequence[Placed]) -> list[Wish]:
    where = {part.name: (its.block.shape, (its.x, its.y)) for part, its in zip(parts, placed)}
    return [wish for wish in wishes if shortfall(wish.place, *where[wish.part], *where[wish.other or wish.part])]


def _in_fixed_order(parts: Sequence[Wanted], templates: Sequence[Template]) -> tuple[list[Wanted], list[Template]]:
    """The search depends on the order. Sorted, the same circuit always gives the same drawing."""
    order = sorted(range(len(parts)), key=lambda i: [(int(piece) if piece.isdigit() else 0, piece) for piece in re.split(r"(\d+)", parts[i].name.lower())])
    return [replace(parts[i], nets=dict(sorted(parts[i].nets.items()))) for i in order], [templates[i] for i in order]


def _probe_places(nets: Sequence[str], placed: Sequence[Placed], routes: Routes, buses: Sequence[BusLine]) -> tuple[dict[str, Spot], list[str]]:
    """Where the probes go in this drawing, and the nets that have no place for one."""
    if not nets:
        return {}, []
    wires = {net: paths for net, paths in routes.paths.items() if not is_tap_wire(net)}
    lines = [line_box(*ends) for paths in routes.paths.values() for path in paths for ends in zip(path, path[1:])]
    return _probe_spots(nets, wires, [*_taken(placed), *(_tap_room(line) for line in buses), *lines])


def _probe_spots(nets: Sequence[str], wires: Mapping[str, Sequence[Sequence[Point]]], busy: list[Box]) -> tuple[dict[str, Spot], list[str]]:
    by_name = {net.lower(): paths for net, paths in wires.items()}
    found: dict[str, Spot] = {}
    for net in dict.fromkeys(nets):
        if spot := probe_spot(by_name.get(net.lower(), ()), busy):
            found[net] = spot
            busy = [*busy, *covered(spot)]
    return found, [net for net in dict.fromkeys(nets) if net not in found]


def _tap_room(line: BusLine) -> Box:
    under = 4 if any(tap.from_below for tap in line.taps) else 2
    return (line.left, line.y - 3 * GRID, line.right + 2 * GRID, line.y + under * GRID)


def _taken(placed: Sequence[Placed]) -> list[Box]:
    boxes = []
    for where in placed:
        block = where.block
        boxes += [_at(box, where) for box in (block.shape.body, block.shape.text, *map(_symbol, block.tags)) if box]
        boxes += [(x - 2, y - 2, x + 2, y + 2) for cells in pin_lines(block.shape).values() for x, y in ((a + where.x, b + where.y) for a, b in cells)]
        boxes += [(x + where.x - 2, y + where.y - 2, x + where.x + 2, y + where.y + 2) for tag in block.tags for path in tag.wires for x, y in _steps(path)]
    return boxes


def _symbol(tag: Tag) -> Box:
    left, top, right, bottom = tag.box
    return (left - 2, top, right + 2, bottom + 5)  # The bars of a ground reach a little lower than its box.


def write(library: Library, drawing: Drawing) -> ET.Element:
    design = read_design(library.blank())
    set_page(design, drawing.page)
    ground, connector = library.get("ground"), library.get("vee")
    links: list[tuple[str, list[tuple[str, str]], tuple[str, str], list[list[Point]]]] = []
    taken = {part.name.lower() for part in drawing.parts}
    marks = (name for number in count(1) if (name := f"NET{number}").lower() not in taken)
    chips = {part.name: part.name[:-1] for part in drawing.parts if is_package(part)}
    packages = {name: chip if name.endswith("A") else name for name, chip in chips.items()}  # As the records of the file are named.
    for part, template, placed in zip(drawing.parts, drawing.templates, drawing.placed):
        shape = placed.block.shape
        symbol = place(design, template, chips.get(part.name, part.name), placed.x, placed.y, shape.turn)
        write_labels(symbol, shape, (placed.x, placed.y), part.name, value_text(part))
        if part.kind == CHIP and part.name in chips:
            next(symbol.iter("CIITSymTextCompName")).set("Output", f"&ASC{part.name}")
        if size := _size_of(part):
            write_size(design, size, _at(shape.text, placed), shape.side)
        for tag in placed.block.tags:
            paths = [[(x + placed.x, y + placed.y) for x, y in piece] for piece in tag.wires]
            end = tag.path[-1][0] + placed.x, tag.path[-1][1] + placed.y
            name = next(marks)  # Only a record name. The drawing shows the net.
            if tag.net == GROUND:
                mark = place(design, ground, name, *end)
                next(mark.iter("CIITSymTextCompName")).set("Output", "")
                pin = "1"
            else:
                mark = place(design, as_connector(connector, tag.net), name, *end, (1, 0, 0, -1) if tag.down else (1, 0, 0, 1))
                _label_connector(mark, tag.net, tag.down)
                pin = next(iter(connector.pins))
            links.append((tag.net, [(part.name, one) for one in (tag.pin, *tag.others)], (name, pin), paths))
    for net, mine, other, paths in links:
        connect(design, net, [*((packages.get(name, name), pin) for name, pin in mine), other], paths)
    spots = _net_pins(drawing.placed, drawing.parts)
    for link in drawing.links:
        name, at = next(marks), link.placed
        mark = place(design, as_connector(connector, link.net), name, at.x, at.y, at.block.shape.turn)
        _label_connector(mark, link.net, link.down, link.sideways)
        spots.setdefault(at.block.pins[0][0], []).append(((name, next(iter(connector.pins))), (at.x, at.y)))
    for net, paths in drawing.routes.paths.items():
        if is_tap_wire(net):
            continue
        connect(design, own_net(net), [(packages.get(name, name), pin) for (name, pin), _ in spots[net]], paths, drawing.names.get(net))
    for line in drawing.buses:
        write_bus(design, _on_sheet(line, packages), drawing.routes.paths)
    return design


def find_rails(parts: Sequence[Wanted]) -> dict[str, float]:
    """Ground and the supplies that several parts use, with their voltage."""
    users = Counter(net for part in parts for net in set(part.nets.values()))
    feeds = {net for part in parts for pin, net in part.nets.items() if pin.startswith("VS")}
    rails = {GROUND: 0.0}
    to_logic = {part.nets[pin] for part in parts if is_logic(part.kind) for pin in logic_pins(part)[0]}

    def is_rail(net: str) -> bool:
        return is_supply_name(net) if net in to_logic else users[net] > RAIL_PINS or net in feeds

    for part in parts:
        if part.kind != "dc voltage" or part.values.get("ac"):
            continue
        level = float(part.values.get("voltage", DEFAULTS["dc voltage"]["voltage"]))
        plus, minus = part.nets.get("1", ""), part.nets.get("2", "")
        if minus == GROUND and is_rail(plus):
            rails[plus] = level
        elif plus == GROUND and is_rail(minus):
            rails[minus] = -level
    return rails


def _size_of(part: Wanted) -> str:
    """Width and length of a MOSFET. A pulse has a width too, but that is a time."""
    return size_text(part.values) if part.kind.startswith(("nmos", "pmos")) else ""


GAIN_UNITS = {"voltage-controlled voltage": "V/V", "voltage-controlled current": "Mho",
              "current-controlled voltage": "Ω", "current-controlled current": "A/A"}


def _start_setting(kind: str) -> dict[str, float]:
    return {SETTINGS[kind]: SETTING_DEFAULTS[kind]} if kind in SETTINGS else {}


def value_text(part: Wanted) -> str:
    """The value as Multisim shows it, to know how much room it needs."""
    if part.number:
        return part.number
    values = {**DEFAULTS.get(part.kind, {}), **_start_setting(part.kind), **part.values}

    def number(name: str) -> str:
        return short(float(values[name])).replace("u", "µ")

    if part.kind.startswith(("ac ", "pulse ", "dc ")):
        unit = "V" if part.kind.endswith("voltage") else "A"
        if part.kind.startswith("dc "):
            return f"{number('voltage' if unit == 'V' else 'current')}{unit}"
        if part.kind.startswith("ac "):
            return f"{number('amplitude')}{'Vpk' if unit == 'V' else 'A'}\n{number('frequency')}Hz\n{number('phase')}°"
        return f"{number('low')}{unit} {number('high')}{unit}\n{number('width')}s {number('period')}s"
    single = {"resistor": ("resistance", "Ω"), "capacitor": ("capacitance", "F"),
              "polarized capacitor": ("capacitance", "F"), "inductor": ("inductance", "H")}
    if part.kind == "potentiometer":
        return f"{number('resistance')}Ω\nKey=A\n{number('position')} %"
    if part.kind in single:
        name, unit = single[part.kind]
        return f"{number(name)}{unit}"
    if part.kind in GAIN_UNITS:
        return f"{number('gain')}{GAIN_UNITS[part.kind]}"
    if size := _size_of(part):
        return size
    if part.kind.startswith("arbitrary"):
        return f"{'V' if part.kind.endswith('voltage') else 'I'} = {{ {values['expression']} }}"
    return ""


def _check(parts: Sequence[Wanted]) -> None:
    if not parts:
        raise RequestError("There are no parts to draw.")
    names = Counter(part.name.lower() for part in parts)
    twice = next((name for name, uses in names.items() if uses > 1), None)
    if twice:
        raise RequestError(f"Two parts are named {twice}.")
    users = Counter(net for part in parts for net in part.nets.values())
    if GROUND not in users and not any(is_logic(part.kind) for part in parts):
        raise RequestError("The circuit has no ground. Name one net 0.")
    _open_ends(parts, sure=False)


def _open_ends(parts: Sequence[Wanted], sure: bool = True) -> set[str]:
    """Outputs of logic parts that go nowhere. Any other net with a single pin is a mistake.

    With `sure`, the pins of the logic parts are known.
    """
    users = Counter(net for part in parts for net in part.nets.values())
    single = {net for net, uses in users.items() if uses == 1 and net != GROUND and not is_open(net)}
    ends = {part.nets[pin] for part in parts if is_logic(part.kind) for pin in (logic_pins(part)[1] if sure else part.nets)}
    if wrong := sorted(single - ends):
        raise RequestError(f"Net {wrong[0]} joins only one pin.")
    return single


def _without_chip_supplies(parts: Sequence[Wanted], templates: Sequence[Template]) -> tuple[list[Wanted], list[Template], list[str]]:
    """Multisim hides the supply pins of a logic chip and joins them itself, so nothing can be wired to them."""
    hidden = {net for part in parts if part.kind == CHIP for pin, net in part.nets.items() if pin.upper() in POWER_PINS} - {GROUND}
    bare = [replace(part, nets={pin: net for pin, net in part.nets.items() if pin.upper() not in POWER_PINS}) if part.kind == CHIP else part for part in parts]
    users = Counter(net for part in bare for net in part.nets.values())
    idle = {part.name for part in bare if part.kind == "dc voltage" and any(net in hidden and users[net] == 1 for net in part.nets.values())}
    kept = [(part, template) for part, template in zip(bare, templates) if part.name not in idle]
    notes = ["Multisim hides the supply pins of logic chips and joins them itself, so they have no wires."] if bare != list(parts) else []
    notes += [f"{', '.join(sorted(idle))} only fed those pins and is not drawn."] if idle else []
    return [part for part, _ in kept], [template for _, template in kept], notes


def _template(library: Library, part: Wanted) -> Template:
    template = library.get(part.kind, part.number)
    if part.model:
        template = with_model(template, part.kind, *part.model)
    if part.source:
        template = with_source(template, *part.source)
    if not part.number:
        template = with_values(template, part.kind, **part.values)
    missing = set(with_pin_names(part, template).nets) - set(template.pins)
    if missing:
        raise PartError(f"{part.name} has no pin {sorted(missing)[0]}. A {part.kind} has: {', '.join(template.pins)}.")
    return template


def _rail_name(level: float) -> str:
    return f"{'+' if level > 0 else '-'}{short(abs(level))}V" if level else "0V"


def moved_rails(before: Sequence[Wanted], after: Sequence[Wanted]) -> dict[str, str]:
    """New names for the rails that are called by a voltage they no longer have."""
    old, now = _levels(before), _levels(after)
    taken = {net.lower() for part in after for net in part.nets.values()} | {part.name.lower() for part in after}
    names: dict[str, str] = {}
    for net, level in now.items():
        if old.get(net, level) == level or not re.fullmatch(rf"{re.escape(_rail_name(old[net]))}(_\d+)?", net, re.I):
            continue
        base = _rail_name(level)
        names[net] = next(n for i in count(1) if (n := base if i == 1 else f"{base}_{i}").lower() not in taken)
        taken.add(names[net].lower())
    return names


def _levels(parts: Sequence[Wanted]) -> dict[str, float]:
    """Every net that a DC source holds at a voltage against ground."""
    found = {}
    for part in parts:
        if part.kind == "dc voltage" and GROUND in part.nets.values():
            level = float(part.values.get("voltage", DEFAULTS["dc voltage"]["voltage"]))
            found |= {net: level if pin == "1" else -level for pin, net in part.nets.items() if net != GROUND}
    return found


def _name_supplies(parts: Sequence[Wanted]) -> tuple[list[Wanted], list[str]]:
    """`+5V` at a supply symbol says more than a net number.

    A label may not repeat the name of a part: Multisim would rename the part.
    """
    rails = find_rails(parts)
    taken = {part.name.lower() for part in parts} | {net.lower() for part in parts for net in part.nets.values()}
    names = {}
    for net, level in rails.items():
        if net == GROUND or not (net.isdigit() or net.lower() in {part.name.lower() for part in parts}):
            continue
        base = _rail_name(level)
        names[net] = next(n for i in count(1) if (n := base if i == 1 else f"{base}_{i}").lower() not in taken)
        taken.add(names[net].lower())
    notes = [f"Net {net} is labelled {new}, because a part has the same name." for net, new in names.items() if not net.isdigit()]
    return [replace(p, nets={pin: names.get(net, net) for pin, net in p.nets.items()}) for p in parts], notes


def with_pin_names(part: Wanted, template: Template) -> Wanted:
    """A netlist only counts the pins of a real op-amp. Name them as Multisim does."""
    if is_logic(part.kind):
        return _with_logic_pins(part, template)
    if not all(pin.isdigit() for pin in part.nets) or part.nets.keys() <= template.pins.keys():
        return part
    order = simulation_pins(template)
    if len(order) != len(part.nets):
        raise PartError(f"{part.name} has {len(part.nets)} pins, but {part.number or part.kind} has {len(order)}.")
    return replace(part, nets={order[int(pin)]: net for pin, net in part.nets.items()})


def _with_logic_pins(part: Wanted, template: Template) -> Wanted:
    order, outputs = simulation_pins(template), output_pins(template)
    if part.nets.keys() <= template.pins.keys():
        return replace(part, outputs=outputs)
    if all(pin.isdigit() for pin in part.nets) and len(order) == len(part.nets):
        return replace(part, nets={order[int(pin)]: net for pin, net in part.nets.items()}, outputs=outputs)
    nets = {real_pin(pin, list(template.pins)): net for pin, net in part.nets.items()}
    if len(nets) < len(part.nets):
        raise PartError(f"{part.name}: two of its pins are the same. A {part.number or part.kind} has: {', '.join(template.pins)}.")
    return replace(part, nets=nets, outputs=outputs)


def is_package(part: Wanted) -> bool:
    """A package with several op-amps or gates numbers their pins: 1IN+, 2IN+ and so on."""
    pins = [pin for pin in part.nets if pin.upper() not in POWER_PINS]
    if part.kind == CHIP:
        numbers = {found[1] if (found := re.match(r"~?(\d)[A-Z]", pin)) else "" for pin in pins}
        return len(numbers) == 1 and numbers != {""}
    return any(pin.startswith("1IN") for pin in pins)


def name_numbers(parts: Sequence[Wanted]) -> tuple[list[Wanted], list[str]]:
    """Multisim would rename some parts itself: it drops leading zeros, has no part number 0, and cuts `R1_1` after the first number."""
    split = {part.name: _number_to_change(part.name) for part in parts}
    taken = {part.name.lower() for part in parts if not split[part.name]}
    done, notes = [], []
    for part in parts:
        if found := split[part.name]:
            letters, start = found[0], max(found[1], 1)
            name = next(name for i in count(start) if (name := f"{letters}{i}").lower() not in taken)
            taken.add(name.lower())
            notes.append(f"{part.name} is drawn as {name}, because Multisim does not keep {'a number that starts with 0' if part.name[len(letters):].isdigit() else 'a name with two numbers'}.")
            part = replace(part, name=name)
        done.append(part)
    return done, notes


def _number_to_change(name: str) -> tuple[str, int] | None:
    """The letters and the number of a name that Multisim would not keep."""
    if two := re.fullmatch(r"(\D+)(\d+)\D.*\d", name):
        return two[1], int("".join(re.findall(r"\d+", name)))
    zero = re.fullmatch(r"(.*?\D)(0\d*)", name)
    return (zero[1], int(zero[2])) if zero else None


def name_packages(parts: Sequence[Wanted], templates: Sequence[Template] = ()) -> tuple[list[Wanted], list[str]]:
    """Multisim calls the first op-amp in package U1 `U1A`. Each has a package of its own here, but gates share the chip their name says."""
    sharing = _on_shared_chips(parts, templates)
    taken = {part.name.lower() for part in parts if not is_package(part)}
    taken |= {name for part in parts if part.name in sharing for name in (part.name[:-1].lower(), f"{part.name[:-1]}a".lower())}
    done, notes = [], []
    for part in parts:
        if is_package(part) and part.name not in sharing:
            base = part.name[:-1] if re.fullmatch(r"\w*\d[A-D]", part.name) else part.name
            if not base[-1].isdigit():
                base += "1"
            letters, start = re.fullmatch(r"(.*?)(\d+)", base).groups()
            base = next(name for i in count(int(start)) if (name := f"{letters}{i}").lower() not in taken and f"{name}a".lower() not in taken)
            taken |= {base.lower(), f"{base}a".lower()}
            if (name := f"{base}A") != part.name:
                notes.append(f"{part.name} is drawn as {name}: the first {'gate' if part.kind == CHIP else 'op-amp'} of its own {part.number or 'package'}.")
                part = replace(part, name=name)
        done.append(part)
    return done, notes


def _on_shared_chips(parts: Sequence[Wanted], templates: Sequence[Template]) -> set[str]:
    """`U1A` and `U1C` are gates of the same chip, if it has that many and both ask for the same one."""
    asked: dict[str, list[tuple[Wanted, int]]] = {}
    for part, template in zip(parts, templates):
        if part.kind == CHIP and is_package(part) and (found := re.fullmatch(rf"(\w*\d)([{LETTERS}])", part.name)):
            asked.setdefault(found[1].lower(), []).append((part, len(gates_of(template, part.number)) - LETTERS.index(found[2])))
    others = {part.name.lower() for part in parts}
    return {part.name for chip, its in asked.items() for part, _ in its
            if chip not in others and len({part.number.upper() for part, _ in its}) == 1 and all(left > 0 for _, left in its)}


def _with_gates(parts: Sequence[Wanted], templates: Sequence[Template]) -> tuple[list[Wanted], list[Template]]:
    """`U1B` has the pins 2A, 2B and 2Y."""
    done = []
    for part, template in zip(parts, templates):
        which = LETTERS.index(part.name[-1]) if part.kind == CHIP and is_package(part) else 0
        if which:
            template = gate(template, part.number, which)
            part = replace(part, nets={pin_of_gate(pin, which): net for pin, net in part.nets.items()}, outputs=tuple(pin_of_gate(pin, which) for pin in part.outputs))
        done.append((part, template))
    return [part for part, _ in done], [template for _, template in done]


def by_gate(parts: Sequence[Wanted], templates: Sequence[Template]) -> list[Wanted]:
    """A whole chip with the pins 1A to 4Y becomes one part for each gate that is used."""
    done = []
    for part, template in zip(parts, templates):
        gates: dict[int, dict[str, str]] = {}
        for pin, net in part.nets.items():
            if found := re.fullmatch(r"(~?)(\d)([A-Z]\w*)", pin.upper()):
                gates.setdefault(int(found[2]), {})[f"{found[1]}1{found[3]}"] = net
        bare = [pin for pin in part.nets if pin.upper() not in POWER_PINS]
        supply = {pin: net for pin, net in part.nets.items() if pin.upper() in POWER_PINS}
        known = len(gates_of(template, part.number)) if part.kind == CHIP and gates and len(bare) == sum(map(len, gates.values())) else 1
        if known == 1 or max(gates) > known or min(gates) < 1:
            done.append(part)
        elif len(gates) == 1:  # `U1B` with the pins 2A, 2B and 2Y, or U1 where only gate 2 is used.
            letter = LETTERS[next(iter(gates)) - 1]
            name = part.name if part.name.endswith(letter) or gates.keys() == {1} else f"{part.name.rstrip(LETTERS)}{letter}"
            done.append(replace(part, name=name, nets={**next(iter(gates.values())), **supply}))
        else:
            done += [replace(part, name=f"{part.name}{LETTERS[number - 1]}", nets=nets | (supply if number == min(gates) else {})) for number, nets in sorted(gates.items())]
    return done


def _add_supplies(placed: list[Placed], blocks: Sequence[Block], lower: int = 0) -> list[Placed]:
    """Put the supplies in a row under the circuit, or beside it if the page ends there."""
    area = around([_at(p.block.box, p) for p in placed]) if placed else (0, 0, 0, 0)
    tallest = max((b.box[3] - b.box[1] for b in blocks), default=0)
    high = area[3] - area[1]
    below = high + 3 * GRID + tallest <= page_for(area[2] - area[0], high).room[1]
    x, y = (area[0], area[3] + 3 * GRID) if below else (area[2] + 4 * GRID, area[1])
    found = list(placed)
    for block in blocks:
        found.append(Placed(block, _snap(x - block.box[0]), _snap(y - block.box[1])))
        if below:
            x += block.box[2] - block.box[0] + 3 * GRID
        else:
            y += block.box[3] - block.box[1] + 2 * GRID
    left, high, *_ = around([_at(p.block.box, p) for p in found])
    dx, dy = EDGE[0] - _snap(left), EDGE[1] + lower - _snap(high)
    return [Placed(p.block, p.x + dx, p.y + dy) for p in found]


def _snap(value: float) -> int:
    return round(value / GRID) * GRID


def _at(box: Box, placed: Placed) -> Box:
    return (box[0] + placed.x, box[1] + placed.y, box[2] + placed.x, box[3] + placed.y)


def _net_pins(placed: Sequence[Placed], parts: Sequence[Wanted]) -> dict[str, list[tuple[tuple[str, str], Point]]]:
    found: dict[str, list[tuple[tuple[str, str], Point]]] = {}
    for part, where in zip(parts, placed):
        for net, pin, (x, y), _ in where.block.pins:
            found.setdefault(net, []).append(((part.name, pin), (x + where.x, y + where.y)))
    return found


def _on_sheet(line: BusLine, packages: Mapping[str, str]) -> BusLine:
    return replace(line, taps=tuple(replace(tap, pins=tuple((packages.get(name, name), pin) for name, pin in tap.pins)) for tap in line.taps))


def _route(placed: Sequence[Placed], buses: Sequence[BusLine] = ()) -> Routes:
    nets: dict[str, list[tuple[Point, Point]]] = {}
    reserved: dict[Point, str] = {}
    obstacles: list[Box] = []
    for number, where in enumerate(placed):
        block = where.block
        obstacles += [_at(box, where) for box in (block.shape.body, block.shape.text, *(t.box for t in block.tags)) if box]
        for net, _, (x, y), (dx, dy) in block.pins:
            spot = (x + where.x, y + where.y)
            if spot in reserved:  # Also on the same net: no room is left for a wire between them.
                raise RouteError(f"Two pins lie on top of each other at {spot}.")
            nets.setdefault(net, []).append((spot, (dx, dy)))
            reserved[spot] = net
        for tag in block.tags:
            for x, y in (spot for path in tag.wires for spot in _steps(path)):
                reserved[x + where.x, y + where.y] = f"{tag.net} of part {number}"
        for pin, cells in pin_lines(block.shape).items():
            for x, y in cells:  # A wire across a pin looks connected to it.
                reserved.setdefault((x + where.x, y + where.y), f"pin {pin} of part {number}")
    for line in buses:
        obstacles += [line.box, *(tap.text for tap in line.taps)]
        for net in line.nets:
            nets.pop(net, None)
        wires = wires_of([line])
        nets |= wires
        for net, ends in wires.items():
            reserved |= {spot: net for spot, _ in ends}
        for tap, net in zip(line.taps, wires):
            reserved |= {spot: net for spot in _steps([tap.start, tap.spot])}
    return route(nets, obstacles, reserved)


def _steps(path: Sequence[Point]) -> list[Point]:
    spots = [path[0]]
    for (x1, y1), (x2, y2) in zip(path, path[1:]):
        steps = int(max(abs(x2 - x1), abs(y2 - y1)) // GRID)
        spots += [(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps) for i in range(1, steps + 1)]
    return spots


def _label_connector(symbol: ET.Element, net: str, down: bool, sideways: bool = False) -> None:
    text = next(symbol.iter("CIITSymTextCompName"))
    text.set("Output", f"&ASC{net}")
    if sideways:  # The symbol is turned, so its text is turned back.
        for key, value in {"M00": 0, "M01": -1, "M10": 1, "M11": 0, "M20": -7, "M21": -(NAME_AT + text_width(net) / 2)}.items():
            text.set(f"Transformer-{key}", f"{value:g}")
    else:
        text.set("Transformer-M11", "-1" if down else "1")
        text.set("Transformer-M21", "-9" if down else "-24")
    text.set("Font-Height", "-12")
    text.set("Font-Weight", "400")
