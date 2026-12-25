# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Run independent tries side by side, on a few helper processes.

The results come back in order, so the outcome is the same as without helpers.
When helpers cannot run, everything is done here, one after the other.

A new helper loads the script that was started. A script without an
`if __name__ == "__main__"` line would run a second time that way, so helpers
stay off until a program that is safe says so with `allow`.
"""

from __future__ import annotations

import multiprocessing
import os
import threading
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Any

SETTING = "MULTISIM_MCP_HELPERS"  # A number of helpers; 0 turns them off.
MOST = 4
CORES_EACH = 4  # Leave most of the computer to the user.

_pool: ProcessPoolExecutor | None = None
_has_failed = False
_is_allowed = False


def allow() -> None:
    """Call this from a program that may be loaded again without starting its work."""
    global _is_allowed
    _is_allowed = True


def _wanted() -> int:
    asked = os.environ.get(SETTING, "")
    if asked.isdigit():
        return min(int(asked), MOST)
    return min(MOST, (os.cpu_count() or 1) // CORES_EACH) if _is_allowed else 0


def _follow_parent() -> None:
    """End together with the main program, also when that was killed."""
    parent = multiprocessing.parent_process()
    if parent is not None:
        threading.Thread(target=lambda: (parent.join(), os._exit(0)), daemon=True).start()


def _helpers() -> ProcessPoolExecutor | None:
    global _pool
    if _pool is None and not _has_failed and _wanted() > 1 and multiprocessing.parent_process() is None:
        _pool = ProcessPoolExecutor(_wanted(), multiprocessing.get_context("spawn"), _follow_parent)
    return _pool


def in_order(work: Callable[..., Any], tasks: Sequence[tuple[Any, ...]], errors: type[Exception]) -> Iterator[Any]:
    """The result of each task, or its error. Stop asking when you have enough: the rest is dropped."""
    waiting: list[Future[Any]] = []
    done = 0
    try:
        if len(tasks) > 1 and (pool := _helpers()):
            waiting = [pool.submit(work, *task) for task in tasks]
            for future in waiting:
                found = _outcome(future.result, errors)
                done += 1
                yield found
            return
    except (BrokenProcessPool, OSError):
        _give_up()
    finally:
        for future in waiting:
            future.cancel()
    for task in tasks[done:]:
        yield _outcome(lambda: work(*task), errors)


def _outcome(work: Callable[[], Any], errors: type[Exception]) -> Any:
    try:
        return work()
    except errors as error:
        return error


def _give_up() -> None:
    global _pool, _has_failed
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
    _pool, _has_failed = None, True
