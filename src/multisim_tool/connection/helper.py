# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""The helper process: read requests, run them in Multisim, write answers."""

from __future__ import annotations

import json
import os
import queue
import struct
import sys
import threading
from typing import Any, TextIO


def main() -> None:
    answers = _private_output()
    requests: queue.Queue[str] = queue.Queue()
    threading.Thread(target=_read, args=(requests,), daemon=True).start()
    session: Any = None
    while True:
        message = json.loads(requests.get())
        name, values = message["request"], message["values"]
        try:
            if name == "hello":
                session = _start_session()
                answer: Any = {"process": os.getpid()}
            elif name == "quit":
                answer = session.quit()
            else:
                answer = session.run(name, values)
            reply = {"answer": answer}
        except Exception as error:  # Reported to the parent, which decides.
            if session is not None and _multisim_ended(str(error)):
                os._exit(1)  # The parent sees this as "Multisim closed".
            reply = {"error": str(error) or type(error).__name__}
        answers.write(json.dumps(reply) + "\n")
        answers.flush()
        if name == "quit":
            return


def _start_session() -> Any:
    if struct.calcsize("P") != 4:
        raise RuntimeError(
            "Multisim needs a 32-bit Python. Install one and set "
            "MULTISIM_TOOL_PYTHON32 to its python.exe."
        )
    from .session import Session

    _end_children_with_us()
    return Session()


def _read(requests: queue.Queue[str]) -> None:
    for line in sys.stdin:
        requests.put(line)
    # The parent is gone. Multisim may be busy, so do not wait for it.
    os._exit(0)


def _private_output() -> TextIO:
    """Keep the answer stream to ourselves; anything else that prints goes to stderr."""
    stream = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    return stream


_job: Any = None  # Windows ends the job when this handle closes, so keep it.


def _end_children_with_us() -> None:
    global _job
    import win32api
    import win32job

    kind = win32job.JobObjectExtendedLimitInformation
    _job = win32job.CreateJobObject(None, "")
    limits = win32job.QueryInformationJobObject(_job, kind)
    limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(_job, kind, limits)
    win32job.AssignProcessToJobObject(_job, win32api.GetCurrentProcess())


def _multisim_ended(reason: str) -> bool:
    """The job holds this process and Multisim. Alone means Multisim is gone."""
    import win32job

    facts = win32job.QueryInformationJobObject(_job, win32job.JobObjectBasicAccountingInformation)
    return facts["ActiveProcesses"] < 2 or "connection terminated" in reason.lower()


if __name__ == "__main__":
    main()
