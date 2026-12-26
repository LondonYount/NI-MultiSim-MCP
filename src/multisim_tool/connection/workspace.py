# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Temporary folders with names that Multisim's simulator can read."""

from __future__ import annotations

import random
import re
import shutil
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# The simulator garbles a path with a part like `_uc3`, so no digits and no vowels.
LETTERS = "bdfghjkmnpqrstvwxz"
OLD = 2 * 24 * 3600  # Seconds. No job takes that long.


@contextmanager
def workspace() -> Iterator[str]:
    """A new empty folder that disappears afterwards."""
    folder = Path(tempfile.gettempdir(), "multisim_" + "".join(random.choices(LETTERS, k=14)))
    folder.mkdir()  # Fails if it exists, so nobody else's folder is ever used.
    try:
        yield str(folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def remove_leftovers() -> None:
    """Folders of this tool that stayed behind when Windows or a program ended it."""
    for folder in Path(tempfile.gettempdir()).glob("multisim_*"):
        if not re.fullmatch(f"multisim_[{LETTERS}]{{14}}", folder.name):
            continue
        try:
            is_old = folder.is_dir() and time.time() - folder.stat().st_mtime > OLD
        except FileNotFoundError:  # Another session has just removed its own.
            continue
        if is_old:
            shutil.rmtree(folder, ignore_errors=True)
