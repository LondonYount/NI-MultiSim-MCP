<!-- MultiSim MCP, developed by London Yount. https://github.com/LondonYount/NI-MultiSim-MCP | Copyright 2026 London Yount | Apache-2.0 -->
# MultiSim MCP

**Build, simulate, tune and understand NI Multisim circuits from plain-language requests, pictures, parts lists and netlists.**

MultiSim MCP connects an AI agent, such as Claude Code or Codex, to NI Multisim on your computer. You say what you want.
The tool draws the circuit, checks it against Multisim's own netlist, simulates it, and gives you the numbers behind it.

## What it can do

- **Design** 59 common circuits [by name](docs/circuits.md), with your targets for gain, supply, load or frequency.
- **Build** a circuit from a description, a picture, a parts list or a SPICE netlist, and save it as a `.ms14` file.
- **Measure** a file you already have: bias, currents, power, gain, bandwidth, input and output resistance, distortion and output swing.
- **Simulate** DC, AC, transient, noise and more, and save the results as tables, plots, Excel files or Grapher pages.
- **Explain** a circuit stage by stage, find faults, and **tune** it until it meets a target.
- **Tidy** a messy schematic. The original file is never changed.
- **Teach** basic electronics, with calculations step by step.

[Tools](docs/tools.md) lists all 14 tools and the kinds of files.

## What you need

- Windows 10 or 11
- Your own licensed copy of NI Multisim (tested with 14.3)
- Python 3.12, 32-bit
- Claude Code, or Codex / the ChatGPT desktop app

## Set it up

[SETUP.md](SETUP.md) starts from zero and needs only PowerShell:

- [Install MultiSim MCP](SETUP.md#3-install-multisim-mcp)
- [Connect Claude Code](SETUP.md#5a-claude-code)
- [Connect Codex or the ChatGPT desktop app](SETUP.md#5b-codex-or-the-chatgpt-desktop-app)

## Examples

These schematics were drawn by the tool, and the numbers come from its simulations in Multisim. The pictures are cut to the circuit.

### Transistor amplifier

> *Build a common emitter amplifier with a 2N2222A on 15 V: RB1 82k, RB2 15k, RC 4.7k, RE1 220 ohms, RE2 910 ohms with 100 uF
> across it, 4.7 uF at the input, 10 uF at the output, and a load of 27k. Then measure it.*

![Common emitter amplifier with a 2N2222A](docs/pictures/amplifier.png)

| Measured | Result |
|---|---|
| Collector current | 1.39 mA |
| Collector-emitter voltage | 6.87 V |
| Gain at 3 kHz | 16.0 V/V (24.1 dB), inverted |
| Bandwidth | 9.7 Hz to 13.8 MHz |
| Input resistance | 9.27 kohm |
| Largest clean output | 5.3 V peak |

### Active low-pass filter

> *Design an active low pass with a gain of 2 and a cutoff at 3.4 kHz.*

![Second-order active low pass with a gain stage](docs/pictures/low-pass-filter.png)

| Target | Asked for | Simulated |
|---|---|---|
| Gain | 2 V/V | 2.00 V/V |
| Cutoff (-3 dB) | 3.4 kHz | 3.37 kHz |

The answer also shows how each part was calculated. The op-amps are ideal unless you ask for a part number.

### Data selector with NAND gates

> *Build a circuit from one 74LS00 that passes D0 to Y when S is low, and D1 when S is high. Show its truth table.*

![Data selector made of the four gates of a 74LS00](docs/pictures/data-selector.png)

| S | D1 | D0 | Y |
|---|---|---|---|
| 0 | 0 | 0 | 0 |
| 0 | 0 | 1 | 1 |
| 0 | 1 | 0 | 0 |
| 0 | 1 | 1 | 1 |
| 1 | 0 | 0 | 0 |
| 1 | 0 | 1 | 0 |
| 1 | 1 | 0 | 1 |
| 1 | 1 | 1 | 1 |

### More requests to try

- *Measure C:\path\to\my circuit.ms14 and explain why the output clips.*
- *Here is a picture of a circuit. Rebuild it in Multisim.*
- *Change this amplifier until its gain is 30, and tell me what else changes.*
- *How does the ripple change when C1 goes from 100 uF to 1000 uF?*
- *Redraw this schematic neatly and save it as a new file.*

## Limits

- It works only on Windows, with Multisim on the same computer. The websites claude.ai and chatgpt.com cannot reach it.
- One sheet per design.
- **Logic circuits:** gates, flip-flops and 74 or 4000 series chips can be built, simulated and redrawn. Programmable logic (PLD),
  function generators, resistor packs and very large logic circuits cannot be redrawn. An open logic input counts as low in
  the simulation, so connect every unused input on a real board.
- A simulation is not a measurement. Check important results on the real circuit.

## License

[Apache License 2.0](LICENSE). Copyright 2026 London Yount. Copies and changed versions must keep the [NOTICE](NOTICE) file.
To cite the tool, use [CITATION.cff](CITATION.cff).

NI and Multisim are trademarks of National Instruments Corporation. This project is independent and is not affiliated with
or endorsed by NI.
