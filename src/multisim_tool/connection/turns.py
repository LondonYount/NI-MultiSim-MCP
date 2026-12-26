# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Turns for what only one Multisim on this computer may do at a time.

Two Multisims that take a picture at the same moment sometimes swap them: the file then shows the other circuit.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import win32api
import win32event

PICTURE = "picture"
MOST_SECONDS = 60


@contextmanager
def turn(what: str, seconds: float = MOST_SECONDS) -> Iterator[None]:
    """Wait until no other program of this tool does the same."""
    mutex = win32event.CreateMutex(None, False, f"Local\\multisim_tool_{what}")
    try:
        # A program that ended during its turn leaves it "abandoned", and then it is ours as well.
        if win32event.WaitForSingleObject(mutex, int(seconds * 1000)) == win32event.WAIT_TIMEOUT:
            raise TimeoutError(f"Another Multisim has been busy with a {what} for {seconds:g} s. Try again.")
        try:
            yield
        finally:
            win32event.ReleaseMutex(mutex)
    finally:
        win32api.CloseHandle(mutex)
