# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Models that the simulator cannot solve as they are.

Some IGBT models have series resistances of a millionth of an ohm and less. The simulator then finds no
DC solution at all. One milliohm changes the result by less than a percent, and it works.
"""

from __future__ import annotations

import re

from .numbers import read_number

LEAST_OHMS = 1e-3
_GAP = r"(?:[ \t]|&#0?9;)"  # A design file writes a tab as `&#09;`.
_WORD = r"[^\s&]+"
_SERIES = re.compile(rf"((?:^|(?<=[\n;])){_GAP}*R\w*{_GAP}+{_WORD}{_GAP}+{_WORD}{_GAP}+|\b(?:RE|RC){_GAP}*={_GAP}*)(\d+\.?\d*(?:e[-+]?\d+)?[a-z]*|\.\d+(?:e[-+]?\d+)?[a-z]*)", re.I)


def is_igbt(block: str) -> bool:
    """Multisim names a block after the part and its family: `NAME__IGBT__1`."""
    return "__igbt__" in block.lower()


def with_least_resistance(model: str) -> str:
    """Raise tiny series resistances. Works on a netlist and on the same text inside a design file."""
    def raised(found: re.Match[str]) -> str:
        return found[1] + (f"{LEAST_OHMS:g}" if 0 < read_number(found[2]) < LEAST_OHMS else found[2])

    return _SERIES.sub(raised, model)
