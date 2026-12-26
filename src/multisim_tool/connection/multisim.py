# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Send requests to a helper process that owns the hidden Multisim."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

START_SECONDS = 180.0  # Multisim starts in 5 s, but the first time after the computer was turned on it can take minutes.
REQUEST_SECONDS = 60.0
CLOSE_SECONDS = 10.0
# Multisim closes by itself now and then. These requests need nothing from
# before, so they are safe to repeat in a new Multisim.
REPEATABLE = {"open", "new"}
PYTHON_VARIABLE = "MULTISIM_TOOL_PYTHON32"


class MultisimError(RuntimeError):
    """Multisim refused a request. The connection still works."""


class MultisimLost(MultisimError):
    """The helper or Multisim ended. The circuit that was open is gone."""


class MultisimTimeout(MultisimLost):
    """A request took too long, so the helper was ended."""


class Multisim:
    """One hidden Multisim, started when it is first needed.

    Use it as a context manager, or call `close` when done.
    """

    def __init__(self, helper: Sequence[str] | None = None) -> None:
        self._command = list(helper) if helper else _default_helper()
        self._process: subprocess.Popen[str] | None = None
        self._replies: queue.Queue[str | None] = queue.Queue()
        self._helper_id: int | None = None
        self._lock = threading.Lock()

    def __enter__(self) -> Multisim:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def ask(self, request: str, wait_seconds: float = REQUEST_SECONDS, **values: Any) -> Any:
        """Run one request in the helper and return its answer."""
        with self._lock:
            if not self.running:
                self._start()
            try:
                return self._exchange(request, values, wait_seconds)
            except MultisimLost:
                if request not in REPEATABLE:
                    raise
            self._start()
            return self._exchange(request, values, wait_seconds)

    def close(self) -> None:
        """End Multisim. Calling it twice is fine."""
        with self._lock:
            if self.running:
                try:
                    self._exchange("quit", {}, CLOSE_SECONDS)
                except MultisimError:
                    pass  # The helper is ended below either way.
            self._end()

    def _start(self) -> None:
        self._end()
        self._replies = queue.Queue()
        self._process = subprocess.Popen(
            self._command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=_helper_environment(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(
            target=_collect, args=(self._process, self._replies), daemon=True
        ).start()
        try:
            hello = self._exchange("hello", {}, START_SECONDS)
        except MultisimError:
            self._end()
            raise
        self._helper_id = hello["process"]

    def _exchange(self, request: str, values: dict[str, Any], seconds: float) -> Any:
        assert self._process is not None and self._process.stdin is not None
        try:
            self._process.stdin.write(json.dumps({"request": request, "values": values}) + "\n")
            self._process.stdin.flush()
            line = self._replies.get(timeout=seconds)
        except queue.Empty:
            self._end()
            raise MultisimTimeout(
                f"Multisim did not finish '{request}' within {seconds:g} s and was closed. "
                "Open the circuit again before continuing."
            ) from None
        except OSError:
            line = None
        if line is None:
            self._end()
            raise MultisimLost(
                f"Multisim closed unexpectedly during '{request}'. "
                "Open the circuit again before continuing."
            )
        reply = json.loads(line)
        if "error" in reply:
            raise MultisimError(reply["error"])
        return reply["answer"]

    def _end(self) -> None:
        process, helper = self._process, self._helper_id
        self._process = self._helper_id = None
        if process is None:
            return
        # A virtual environment's python.exe starts a second one, so end the
        # helper by the number it reported as well as the one we started.
        if process.poll() is None and helper is not None and helper != process.pid:
            _end_process(helper)
        if process.poll() is None:
            process.kill()
        process.wait(timeout=CLOSE_SECONDS)
        for stream in (process.stdin, process.stdout):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass  # Unsent text for a process that has already ended.


def _collect(process: subprocess.Popen[str], replies: queue.Queue[str | None]) -> None:
    try:
        assert process.stdout is not None
        for line in process.stdout:
            replies.put(line)
    except ValueError:
        pass  # The stream was closed while we were ending the helper.
    finally:
        replies.put(None)


def _end_process(number: int) -> None:
    try:
        os.kill(number, 9)
    except OSError:
        pass  # Already gone.


def _default_helper() -> list[str]:
    python = os.environ.get(PYTHON_VARIABLE) or sys.executable
    return [python, "-m", "multisim_tool.connection.helper"]


def _helper_environment() -> dict[str, str]:
    source = str(Path(__file__).resolve().parents[2])
    paths = [source, *filter(None, [os.environ.get("PYTHONPATH")])]
    return {**os.environ, "PYTHONPATH": os.pathsep.join(paths), "PYTHONIOENCODING": "utf-8"}
