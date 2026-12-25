# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""How long each request took. Stays on this computer.

`python -m multisim_tool.tools.times` shows the averages.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from ..parts.library import default_folder

KEPT = 5000  # Lines.


class TimeLog:
    def __init__(self, file: Path | None = None) -> None:
        self.file = file or default_folder().parent / "times.jsonl"

    def timed(self, tool: str, work: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        began, done = time.perf_counter(), False
        try:
            answer = work()
            done = True
            return answer
        finally:
            self._add(tool, time.perf_counter() - began, done)

    def _add(self, tool: str, seconds: float, done: bool) -> None:
        line = {"when": datetime.now().isoformat(timespec="seconds"), "tool": tool, "seconds": round(seconds, 2), "worked": done}
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with self.file.open("a", encoding="utf-8") as log:
                log.write(json.dumps(line) + "\n")
        except OSError as error:  # A full disk must not cost the user the answer.
            print(f"The time could not be written down: {error}", file=sys.stderr)

    def summary(self) -> dict[str, dict[str, float]]:
        """Of the requests that worked: how many, and the usual, average and longest time."""
        seconds = defaultdict(list)
        for line in self.file.read_text("utf-8").splitlines()[-KEPT:] if self.file.exists() else ():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue  # Cut short by a crash.
            if entry["worked"]:
                seconds[entry["tool"]].append(entry["seconds"])
        return {tool: {"times": len(its), "usual_s": statistics.median(its), "average_s": round(statistics.mean(its), 2), "longest_s": max(its)}
                for tool, its in sorted(seconds.items())}


def main() -> None:
    for tool, its in TimeLog().summary().items():
        print(f"{tool:22} {its['times']:5} times   usual {its['usual_s']:6.1f} s   average {its['average_s']:6.1f} s   longest {its['longest_s']:6.1f} s")


if __name__ == "__main__":
    main()
