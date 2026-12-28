# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""SPICE netlists."""

from .circuit import Circuit, Model, NetlistError, Part, Subcircuit, check_commands, read_netlist
from .numbers import not_a_peak, read_number, read_words, write_number
from .parameters import calculate, parameters
from .repair import is_igbt, with_least_resistance

__all__ = ["Circuit", "Model", "NetlistError", "Part", "Subcircuit", "calculate", "check_commands", "is_igbt", "parameters", "read_netlist", "read_number", "with_least_resistance", "write_number"]
