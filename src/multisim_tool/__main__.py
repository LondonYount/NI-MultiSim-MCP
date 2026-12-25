# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Start the MCP server: `python -m multisim_tool`."""

from .tools.server import main

if __name__ == "__main__":  # Helper processes load this file too.
    main()
