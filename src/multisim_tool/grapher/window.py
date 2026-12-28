# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Multisim's normal program on a desktop of its own, which nobody sees.

The Automation API has no Grapher, so its windows are used. Only windows of the process started here are touched, and only
by messages: mouse, keyboard and screen stay with the user.
"""

from __future__ import annotations

import ctypes
import os
import time
import uuid
import winreg
from collections.abc import Callable, Iterable
from pathlib import Path

import win32con
import win32gui
import win32job
import win32process
import win32profile
import win32security
import win32service

START_SECONDS, WAIT_SECONDS, PAUSE = 60.0, 10.0, 0.1
MENU_OPENS = 0.4  # A menu ignores clicks while it unfolds.


class GrapherError(RuntimeError):
    """The Grapher did not do what was expected."""


def program() -> Path:
    """multisim.exe stands beside the library that answers the Automation API."""
    try:
        app = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, r"MultisimInterface.MultisimApp\CLSID")
        library = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{app}\InprocServer32")
    except OSError as error:
        raise GrapherError("Multisim is not installed on this computer.") from error
    file = Path(library.strip('"')).with_name("multisim.exe")
    if not file.is_file():
        raise GrapherError(f"Multisim's program file was not found: {file}")
    return file


class Window:
    """One started Multisim. Use it in a thread that has no windows itself."""

    def __init__(self) -> None:
        name = f"multisim_tool_{uuid.uuid4().hex[:8]}"
        self._desktop = win32service.CreateDesktop(name, 0, win32con.GENERIC_ALL, None)
        self._desktop.SetThreadDesktop()
        self._job = _closes_with_us()
        start = win32process.STARTUPINFO()
        start.lpDesktop = name
        file = str(program())
        self._process, thread, self._id, _ = win32process.CreateProcess(
            file, f'"{file}"', None, None, False, win32con.CREATE_SUSPENDED, _environment(), None, start)
        win32job.AssignProcessToJobObject(self._job, self._process)
        win32process.ResumeThread(thread)

    def close(self) -> None:
        """End the program at once, so that it does not remember any of our settings."""
        win32job.TerminateJobObject(self._job, 0)

    def all(self, visible: bool = True) -> list[int]:
        found = []
        try:
            handles = [int(handle) for handle in self._desktop.EnumDesktopWindows()]
        except win32service.error:
            return []  # Windows calls a desktop without windows an error.
        for handle in handles:
            try:
                if win32process.GetWindowThreadProcessId(handle)[1] == self._id and (not visible or win32gui.IsWindowVisible(handle)):
                    found.append(handle)
            except win32gui.error:
                continue  # Closed in the meantime.
        return found

    def wait(self, what: str, test: Callable[[int], bool], seconds: float = WAIT_SECONDS, visible: bool = True) -> int:
        limit = time.monotonic() + seconds
        while time.monotonic() < limit:
            for handle in self.all(visible):
                try:
                    if test(handle):
                        time.sleep(PAUSE)
                        return handle
                except win32gui.error:
                    continue
            if win32process.GetExitCodeProcess(self._process) != win32con.STILL_ACTIVE:
                raise GrapherError(f"Multisim closed while waiting for {what}.")
            time.sleep(PAUSE)
        seen = [text for handle in self.all() if (text := win32gui.GetWindowText(handle))]
        raise GrapherError(f"Multisim did not show {what}. Open windows: {', '.join(seen) or 'none'}.")

    def settled(self, seconds: float = START_SECONDS, quiet: float = 2.0) -> None:
        """While Multisim starts, it replaces its windows. Wait until they stay the same."""
        limit = time.monotonic() + seconds
        last, since = self._tree(), time.monotonic()
        while time.monotonic() - since < quiet:
            if time.monotonic() > limit:
                raise GrapherError("Multisim did not finish starting.")
            time.sleep(PAUSE)
            if (now := self._tree()) != last:
                last, since = now, time.monotonic()

    def _tree(self) -> frozenset[int]:
        return frozenset(handle for top in self.all(visible=False) for handle in (top, *children(top)))

    def titled(self, title: str, seconds: float = WAIT_SECONDS, visible: bool = True) -> int:
        return self.wait(f"'{title}'", lambda handle: win32gui.GetWindowText(handle) == title, seconds, visible)

    def menu(self, bar: int, x: int, rows: Iterable[int]) -> None:
        """Open a menu at `x` of the menu bar and click an item, through submenus if needed."""
        known = set(self.all())
        click(bar, x, 12)
        for y in rows:
            popup = self.wait("a menu", lambda h: h not in known and win32gui.GetClassName(h).startswith("Afx:") and not win32gui.GetWindowText(h))
            known.add(popup)
            time.sleep(MENU_OPENS)
            click((children(popup) or [popup])[0], 60, y)


def _environment() -> dict[str, str]:
    """Our own variables, and the usual ones of Windows that are missing. Some MCP clients pass on only a few.

    Without `CommonProgramFiles` Multisim cannot print: "Unable to initialize DAO/Jet db engine."
    """
    token = win32security.OpenProcessToken(win32process.GetCurrentProcess(), win32security.TOKEN_QUERY)
    usual = win32profile.CreateEnvironmentBlock(token, False)
    return {name.upper(): value for name, value in usual.items()} | dict(os.environ)


def _closes_with_us() -> int:
    """Windows ends everything in this job when our program ends, also after a crash."""
    job = win32job.CreateJobObject(None, "")
    limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    limits["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
    return job


def children(handle: int) -> list[int]:
    found: list[int] = []
    try:
        win32gui.EnumChildWindows(handle, lambda child, _: found.append(child) or True, None)
    except win32gui.error:
        return found  # A window without children.
    return found


def child(handle: int, test: Callable[[int], bool], what: str) -> int:
    for found in children(handle):
        if test(found):
            return found
    raise GrapherError(f"'{win32gui.GetWindowText(handle)}' has no {what}.")


def control(handle: int, number: int) -> int:
    """The visible control with this number, on whatever tab is open."""
    return child(handle, lambda c: win32gui.GetDlgCtrlID(c) == number and win32gui.IsWindowVisible(c), f"control {number}")


def click(handle: int, x: int, y: int) -> None:
    place = y << 16 | x
    for message, keys in ((win32con.WM_MOUSEMOVE, 0), (win32con.WM_LBUTTONDOWN, 1), (win32con.WM_LBUTTONUP, 0)):
        win32gui.PostMessage(handle, message, keys, place)


def text_of(handle: int) -> str:
    room = ctypes.create_unicode_buffer(1000)
    ctypes.windll.user32.SendMessageW(handle, win32con.WM_GETTEXT, 1000, room)
    return room.value


def write(handle: int, text: str) -> None:
    """Type into a field, letter by letter: some fields ignore a text that was not typed."""
    win32gui.SendMessage(handle, win32con.EM_SETSEL, 0, -1)
    if not text:
        win32gui.SendMessage(handle, win32con.WM_CHAR, win32con.VK_BACK, 0)
    for letter in text:
        win32gui.SendMessage(handle, win32con.WM_CHAR, ord(letter), 0)
    if text_of(handle) != text:
        raise GrapherError(f"A field shows '{text_of(handle)}' instead of '{text}'.")


def tick(handle: int, on: bool) -> None:
    if bool(win32gui.SendMessage(handle, win32con.BM_GETCHECK, 0, 0)) != on:
        win32gui.SendMessage(handle, win32con.BM_CLICK, 0, 0)


def press(handle: int) -> None:
    win32gui.PostMessage(handle, win32con.BM_CLICK, 0, 0)
