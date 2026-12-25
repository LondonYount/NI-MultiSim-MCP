<!-- MultiSim MCP, developed by London Yount. https://github.com/LondonYount/NI-MultiSim-MCP | Copyright 2026 London Yount | Apache-2.0 -->
# Circuits by name

`design_circuit` knows these 59 circuits. Ask for one by name. Everything else is optional: gain, supply, load,
frequencies, part numbers, exact values and your own names. What you leave out is assumed, and the answer says so.

## Filters

- RC low pass
- RC high pass
- RC band pass
- Second-order RC low pass
- Second-order RC high pass
- RLC low pass
- RLC high pass
- RLC band pass
- Active low pass
- Active high pass
- Active band pass

## Rectifiers and diode circuits

- Half-wave rectifier
- Center-tap rectifier
- Center-tap rectifier with transformer
- Bridge rectifier
- Bridge rectifier with transformer
- Voltage doubler
- Clipper
- Clamper
- Diode test circuit

## Voltage regulators

- Zener regulator
- Series regulator

## Op-amp circuits

- Inverting amplifier
- Non-inverting amplifier
- Buffer
- Summing amplifier
- Difference amplifier
- Instrumentation amplifier
- Integrator
- Ideal integrator
- Lossy integrator
- Differentiator
- Ideal differentiator
- Pseudo differentiator

## Op-amp test circuits

- Offset voltage test
- Offset current test
- Offset voltage compensation

## Oscillators and switching

- Wien bridge oscillator
- Relaxation oscillator
- 555 oscillator
- Schmitt trigger

## BJT circuits

- Common emitter
- Common collector
- Common base
- Two-stage BJT amplifier
- BJT voltage divider bias
- BJT current source bias
- BJT transistor current source bias
- BJT current mirror bias
- Transistor current source
- BJT characterization

## MOSFET circuits

- Common source
- Common drain
- Two-stage MOSFET amplifier
- Two-stage MOSFET amplifier with transistor current source
- MOSFET voltage divider bias
- MOSFET characterization

## Transistor pairs

- Current mirror
- Differential pair

## Example requests

- *Common emitter with two NPN transistors, 40 dB, 12 V supply.*
- *Bridge rectifier for 9 V DC into 100 ohms with at most 5% ripple.*
- *555 oscillator at 10 kHz with a duty cycle of 75%.*
- *Second-order RC low pass at 1 kHz. Call the output Vout.*

If a target cannot be reached, the answer explains the limit and suggests a way around it.

A circuit that is not listed can still be built from a picture, a parts list or a netlist.

---

MultiSim MCP is developed by [London Yount](https://github.com/LondonYount) and licensed under the [Apache License 2.0](../LICENSE).
