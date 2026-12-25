# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Understand a circuit like somebody who knows it: explain it, find what is wrong, and tune it."""

from .add import add_and_tune
from .digital import misfit
from .explain import Finding, answer, ceiling, findings, wiring
from .hand_math import hand_math
from .network import Device, Network
from .transfer import transfer
from .stages import Stage, View, look, tell
from .tune import Tuned, is_worse, moves, read_targets, suggestion, tune, value_of, with_settings

__all__ = ["Device", "Finding", "Network", "Stage", "Tuned", "View", "add_and_tune", "answer", "ceiling", "findings", "hand_math", "is_worse", "look", "misfit", "moves", "read_targets", "suggestion", "tell", "transfer", "tune",
           "value_of", "wiring", "with_settings"]
