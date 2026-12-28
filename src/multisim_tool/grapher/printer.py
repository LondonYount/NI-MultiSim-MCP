# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Simulate, plot, set the cursors and print, all inside Multisim."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from pathlib import Path

import win32con
import win32gui
import win32print

from ..connection import workspace
from .page import Page
from .run import Run, read_written
from .window import (
    PAUSE, START_SECONDS, GrapherError, Window, child, children, click, control, press, text_of, tick, write)

PDF_DRIVER = "microsoft print to pdf"
PRINT_SECONDS, SIMULATION_SECONDS = 30.0, 60.0
PRINT_TRIES = 3
CHANGE_PAUSE = 0.5  # Without it about every second `alter` after a run was lost in a trial.
RUN_TRIES = 6  # On a busy computer one `alter` of five was lost, whatever the pause.
WRITE_SECONDS = 3.0
SMALLEST_PDF = 1000  # Bytes.

# Places on the Grapher's menu bar (x) and in its menus (y), and control numbers of its windows. Read from Multisim 14.3.
FILE, GRAPH, CURSOR = 19, 128, 217
PRINT, PROPERTIES, SELECT_CURSOR, SECOND_CURSOR, SET_X = 154, 362, 36, 35, 65
CURSORS_BUTTON, COLOURS_BUTTON = 206, 230
COMMAND_LINE = 10005
TITLE, MARKS_ON, TRACE_LABEL, TRACE_ARROWS, AXIS_LABEL = 10085, 10095, 10006, 10263, 10055
PRINTER_LIST, PRINTER_KIND, FILE_NAME = 1139, 1098, 1001
OK = 1
TAB_CONTROL = "SysTabControl32"


def print_page(page: Page, file: Path) -> Path:
    """Takes about 15 seconds. The page looks as if printed by hand from the Grapher."""
    printer = _pdf_printer()
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        return _printed(page, file, printer)
    except GrapherError:  # On a busy computer a window or the printer can take too long. A new Multisim starts afresh.
        return _printed(page, file, printer)


def _printed(page: Page, file: Path, printer: str) -> Path:
    problems: list[BaseException] = []

    def work() -> None:  # A thread of its own, because a thread can only change desktop before it has windows.
        try:
            window = Window()
            try:
                _print(window, page, file, printer)
            finally:
                window.close()
        except BaseException as error:  # noqa: BLE001 - raised again below, in the caller's thread.
            problems.append(error)

    thread = threading.Thread(target=work, name="grapher")
    thread.start()
    thread.join()
    if problems:
        raise problems[0]
    return file


def _pdf_printer() -> str:
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    for found in win32print.EnumPrinters(flags, None, 2):
        if found["pDriverName"].lower() == PDF_DRIVER:
            return found["pPrinterName"]
    raise GrapherError("The printer 'Microsoft Print to PDF' is missing. Switch it on under Windows features.")


def _print(window: Window, page: Page, file: Path, printer: str) -> None:
    window.wait("its main window", lambda h: win32gui.GetClassName(h).startswith("Multisim") and " - Multisim" in win32gui.GetWindowText(h), START_SECONDS)
    window.settled()
    with workspace() as folder:
        _simulate(window, page, Path(folder))
        grapher = window.titled("Grapher View", SIMULATION_SECONDS)
        tools = child(grapher, lambda c: win32gui.GetClassName(c) == "ToolbarWindow32", "toolbar")
        menus = child(grapher, lambda c: win32gui.GetWindowText(c) == "Menu Bar", "menu bar")
        time.sleep(5 * PAUSE)
        click(tools, COLOURS_BUTTON, 12)  # White paper instead of a black screen.
        time.sleep(3 * PAUSE)
        _describe(window, menus, page)
        if page.cursors:
            _set_cursors(window, tools, menus, page.cursors)
        _to_file(window, menus, file, printer)


def _simulate(window: Window, page: Page, folder: Path) -> None:
    netlist = folder / "page.cir"
    netlist.write_text(page.netlist, "utf-8")
    lines = window.titled("XSPICE Command Line", visible=False)
    field = child(lines, lambda c: win32gui.GetDlgCtrlID(c) == COMMAND_LINE, "command line")

    def send(command: str) -> None:
        win32gui.SendMessage(field, win32con.WM_SETTEXT, 0, command)
        for message, bits in ((win32con.WM_KEYDOWN, 0x1C0001), (win32con.WM_KEYUP, -0x3FE3FFFF)):
            win32gui.PostMessage(field, message, win32con.VK_RETURN, bits)
        limit = time.monotonic() + SIMULATION_SECONDS
        while text_of(field) == command:  # Multisim empties the field when it has read the command.
            if time.monotonic() > limit:
                raise GrapherError(f"The simulator did not finish '{command[:60]}'.")
            time.sleep(PAUSE)

    send(f'source "{netlist.as_posix()}"')
    if page.runs:
        formulas = _sweep(send, page, folder)
    else:
        for command in page.commands:
            send(command)
        formulas = [curve.formula for curve in page.curves]
    send("plot " + " ".join(formulas))


def _sweep(send: Callable[[str], None], page: Page, folder: Path) -> list[str]:
    """Make every run until it is the right one. Gives the curves of the right runs, because the simulator counts all runs."""
    right: list[int] = []
    changes: list[str] = []
    runs, before, made, kind = iter(page.runs), "", 0, ""
    for command in page.commands:
        if command.startswith("alter "):
            changes.append(command)
            continue
        run, kind = next(runs), command.split()[0]
        for _ in range(RUN_TRIES):
            for change in changes:
                time.sleep(CHANGE_PAUSE)
                send(change)
                time.sleep(CHANGE_PAUSE)
            send(command)
            made += 1
            before, is_right = _checked(send, run, folder, before)
            if is_right:
                break
        else:
            raise GrapherError("The simulator lost a change between two runs of the sweep, so the page would have shown a wrong curve.")
        right.append(made)
        changes = []
    return [re.sub(rf"(?<![\w$.]){kind}(\d+)\.", lambda found: f"{kind}{right[int(found[1]) - 1]}.", curve.formula) for curve in page.curves]


def _checked(send: Callable[[str], None], run: Run, folder: Path, before: str) -> tuple[str, bool]:
    """Wait for a run and compare it with our own. Gives its time stamp and if it is right. The stamp, because the simulator may still show the run before.

    Now and then the simulator loses an `alter` without a word, and the page would show the same curve twice.
    """
    limit = time.monotonic() + SIMULATION_SECONDS
    while time.monotonic() < limit:
        file = folder / f"run{time.time_ns()}.txt"
        send(f'write "{file.as_posix()}" {run.vector}')
        until = time.monotonic() + WRITE_SECONDS
        while (written := read_written(file)) is None and time.monotonic() < until:
            time.sleep(PAUSE)
        if written is None or written.stamp == before:
            continue
        return written.stamp, run.agrees(written.points, written.values)
    raise GrapherError("The simulator did not finish a run of the sweep.")


def _describe(window: Window, menus: int, page: Page) -> None:
    """Title, curve names and axes, in the Grapher's own window for that."""
    window.menu(menus, GRAPH, [PROPERTIES])
    sheet = window.titled("Graph Properties")
    write(control(sheet, TITLE), page.title)
    tick(control(sheet, MARKS_ON), False)
    _next_tab(sheet)
    for number, curve in enumerate(page.curves):
        if number:
            arrows = control(sheet, TRACE_ARROWS)
            click(arrows, 5, 3)
            time.sleep(3 * PAUSE)
        write(control(sheet, TRACE_LABEL), curve.label)
    _next_tab(sheet)
    write(control(sheet, AXIS_LABEL), page.left)
    if page.bottom:
        _next_tab(sheet)
        write(control(sheet, AXIS_LABEL), page.bottom)
    press(win32gui.GetDlgItem(sheet, OK))
    _gone(sheet)


def _next_tab(sheet: int) -> None:
    tabs = child(sheet, lambda c: win32gui.GetClassName(c) == TAB_CONTROL, "tabs")
    win32gui.SendMessage(tabs, win32con.WM_KEYDOWN, win32con.VK_RIGHT, 0)
    win32gui.SendMessage(tabs, win32con.WM_KEYUP, win32con.VK_RIGHT, 0)
    time.sleep(3 * PAUSE)


def _set_cursors(window: Window, tools: int, menus: int, places: tuple[float, ...]) -> None:
    click(tools, CURSORS_BUTTON, 12)
    window.titled("Cursor")
    time.sleep(3 * PAUSE)
    # One wish: both cursors there, so that the second one does not stay at the edge.
    for number, place in enumerate((*places, *places)[:2], 1):
        if number == 2:
            window.menu(menus, CURSOR, [SELECT_CURSOR, SECOND_CURSOR])
            time.sleep(3 * PAUSE)
        window.menu(menus, CURSOR, [SET_X])
        asked = window.titled(f"Set X value on Crosshair_{number}")
        write(child(asked, lambda c: win32gui.GetClassName(c) == "Edit" and win32gui.IsWindowVisible(c), "field"), f"{place:.7g}".replace("+", ""))  # The field takes no plus sign.
        press(win32gui.GetDlgItem(asked, OK))
        _gone(asked)


def _to_file(window: Window, menus: int, file: Path, printer: str) -> None:
    """Now and then Multisim answers with a message box instead of a page. Then the same page is printed again."""
    for left in reversed(range(PRINT_TRIES)):
        # A new name in the same folder first: Windows would ask before it replaces a file.
        fresh = file.with_name(f"{file.stem}.{time.time_ns()}.pdf")
        try:
            _ask_for_file(window, menus, fresh, printer)
            complaint = _wait_for(window, fresh)
            if not complaint:
                fresh.write_bytes(without_author(fresh.read_bytes()))
                fresh.replace(file)
                return
            try:
                _close_complaint(window)
            except GrapherError as error:
                raise GrapherError(f"Multisim could not print the page: {complaint}") from error
            if not left:
                raise GrapherError(f"Multisim could not print the page: {complaint}")
        finally:
            fresh.unlink(missing_ok=True)


def without_author(pdf: bytes) -> bytes:
    """Windows writes the full name of its user into the file. The length stays, because a PDF file counts its bytes."""
    return re.sub(rb"/Author\s*\((?:\\.|[^\\)])*\)", lambda found: b"/Author ()".ljust(len(found[0])), pdf, flags=re.S)


def _ask_for_file(window: Window, menus: int, file: Path, printer: str) -> None:
    window.menu(menus, FILE, [PRINT])
    asked = window.titled("Print")
    _choose_printer(asked, printer)
    press(win32gui.GetDlgItem(asked, OK))
    name = window.titled("Save Print Output As", PRINT_SECONDS)
    time.sleep(10 * PAUSE)
    write(child(name, lambda c: win32gui.GetDlgCtrlID(c) == FILE_NAME and win32gui.GetClassName(c) == "Edit", "file name"), str(file))
    press(win32gui.GetDlgItem(name, OK))


def _is_ok_button(handle: int) -> bool:
    return win32gui.GetClassName(handle) == "Button" and text_of(handle).replace("&", "") == "OK"


def _message_box(window: Window) -> int:
    """Multisim's small window with a message and OK. The one that says "Printing..." has the same title, but only Cancel. 0 if there is none."""
    return next((h for h in window.all() if win32gui.GetClassName(h) == "#32770" and win32gui.GetWindowText(h) == "Multisim"
                 and any(map(_is_ok_button, children(h)))), 0)


def _complaint(window: Window) -> str:
    try:
        box = _message_box(window)
        texts = [text_of(part) for part in children(box) if win32gui.GetClassName(part) in ("Static", "Edit")] if box else []
        return " ".join(filter(None, texts)) or ("a message without text" if box else "")
    except win32gui.error:
        return ""  # Closed in the meantime.


def _close_complaint(window: Window) -> None:
    box = _message_box(window)
    if box:
        press(child(box, _is_ok_button, "OK"))
        _gone(box)


def _choose_printer(asked: int, printer: str) -> None:
    """Nothing may ever come out of a real printer, so look twice."""
    names = win32gui.GetDlgItem(asked, PRINTER_LIST)
    place = win32gui.SendMessage(names, win32con.CB_FINDSTRINGEXACT, -1, printer)
    if place < 0:
        raise GrapherError(f"Multisim's print window does not list '{printer}'.")
    win32gui.SendMessage(names, win32con.CB_SETCURSEL, place, 0)
    win32gui.SendMessage(asked, win32con.WM_COMMAND, win32con.CBN_SELCHANGE << 16 | PRINTER_LIST, names)
    time.sleep(3 * PAUSE)
    kind = text_of(win32gui.GetDlgItem(asked, PRINTER_KIND))
    if kind.lower() != PDF_DRIVER:
        raise GrapherError(f"The print window chose '{kind}' instead of the PDF printer. Nothing was printed.")


def _wait_for(window: Window, file: Path) -> str:
    """Until the file is complete. The text of a message box, if one appears instead."""
    limit, last = time.monotonic() + PRINT_SECONDS, -1
    while time.monotonic() < limit:
        size = file.stat().st_size if file.exists() else 0
        if size > SMALLEST_PDF and size == last and file.read_bytes().rstrip().endswith(b"%%EOF"):
            return ""
        if complaint := _complaint(window):
            return complaint
        last = size
        time.sleep(3 * PAUSE)
    raise GrapherError("Multisim did not finish the PDF file.")


def _gone(handle: int) -> None:
    limit = time.monotonic() + 5
    while win32gui.IsWindow(handle) and time.monotonic() < limit:
        time.sleep(PAUSE)
    if win32gui.IsWindow(handle):
        raise GrapherError(f"'{win32gui.GetWindowText(handle)}' did not close.")
