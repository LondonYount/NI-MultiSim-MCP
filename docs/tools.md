<!-- MultiSim MCP, developed by London Yount. https://github.com/LondonYount/NI-MultiSim-MCP | Copyright 2026 London Yount | Apache-2.0 -->
# Tools

You never have to call these yourself: describe what you want, and the right tool is chosen. This page shows what is
possible.

## Build

| Tool | What it does |
|---|---|
| `design_circuit` | Designs a circuit [by name](circuits.md): calculates, draws, simulates and adjusts it, and reports each target |
| `build_schematic` | Draws a circuit from a parts list, a netlist or what was read from a picture |
| `tidy_schematic` | Redraws an untidy file neatly. Saved only if wiring, values, DC and AC stay the same |
| `correct_drawing` | Moves, flips or rotates parts of a new drawing |
| `list_parts` | Lists the kinds of parts, their pins and common part numbers |
| `add_part` | Adds a part that Multisim lacks, from its maker's SPICE model |

## Measure and simulate

| Tool | What it does |
|---|---|
| `measure_schematic` | Measures everything that applies, without setup: bias, currents, power, gain, bandwidth, input and output resistance, distortion, output swing |
| `simulate_circuit` | One analysis: DC, DC sweep, AC, transient, noise, transfer function or sensitivity |
| `sweep_circuit` | Shows how a circuit changes with a part value or the temperature |
| `read_schematic` | Lists parts, nets, inputs, outputs and supplies, and warns about loose pins |
| `save_picture` | Saves a picture of a schematic |

## Understand and improve

| Tool | What it does |
|---|---|
| `explain_circuit` | Explains a circuit stage by stage, finds faults, and says why a target is missed |
| `tune_circuit` | Changes a circuit until it meets a target, and gives the reason and the side effects |
| `electronics_basics` | Explains a topic, or solves a calculation step by step, with or without a circuit |

## Logic circuits

- **Parts:** gates, inverters, flip-flops (D, JK, T, SR), and chips of the 74 and 4000 series by number, such as `74LS00` or `74LS163`.
- **Results:** a truth table for gates, the states after each clock edge for counters and registers, and a table of steps for latches.
- **Chips:** the gates of one chip are named `U1A`, `U1B` and so on, with the pin numbers of the data sheet. Supply pins are connected for you.
- **Explaining:** `explain_circuit` tells what each gate calculates, how a counter counts, and whether a transistor behind a gate switches fully.
- **Tuning:** currents, part values, and the corner or ripple of an RC low-pass behind a gate. A gain does not fit a gate, and the tool says so.
- **Hex display:** pin 1 is the lowest bit, pin 4 the highest.
- **Buses:** several signals can be drawn as one thick line.
- **Open inputs count as low** in the simulation. On a real board, connect every unused input.
- **Limits:** programmable logic (PLD) and very large circuits cannot be redrawn. A function generator is redrawn as a voltage source, and a resistor pack as single resistors.

## Files

| Kind | Used for |
|---|---|
| `.ms14` | Multisim designs, read and written |
| `.cir` | Netlists, read and written |
| `.png`, `.jpg`, `.bmp` | Pictures of the schematic |
| `.xlsx`, `.csv`, `.json`, `.svg` | Results, tables and plots |
| `.pdf` | Pages of Multisim's own Grapher, with cursor values |

## Good to know

- **Original files are never changed.** Results go to new files, and existing files are kept unless you ask to replace them.
- **Every drawing is checked.** A schematic is saved only if Multisim's own netlist matches the circuit you asked for.
- **Your names stay.** Only parts and nets without a name get a usual one, such as `RC`, `Vin` or `VCC`.
- **Everything runs on your computer,** in a hidden Multisim beside your own.

---

MultiSim MCP is developed by [London Yount](https://github.com/LondonYount) and licensed under the [Apache License 2.0](../LICENSE).
