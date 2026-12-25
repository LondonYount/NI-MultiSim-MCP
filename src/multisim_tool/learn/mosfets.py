# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""MOSFETs: regions, bias, small signals and the basic amplifiers."""

from .topic import Topic
from .writing import equations, symbols, test

ID, K, VTH, VOV = "ID: drain current | A", "k: process constant times W/L | A/V^2", "Vt: threshold voltage, as a size for a PMOS | V", "Vov: overdrive voltage | V"
GM = "gm: transconductance | A/V"
TOPICS = (
    Topic(
        "mosfet regions", "nmos pmos cutoff triode linear active saturation overdrive drain current square law",
        "The gate voltage above the threshold, the overdrive, creates the channel. Below the threshold no current flows. With a small drain voltage the channel is a resistor "
        "(triode region). Once the drain voltage exceeds the overdrive the channel is pinched off at the drain, and the current depends only on the gate (active region, also "
        "called saturation). The gate takes no DC current. For a PMOS use VSG, VSD and the size of Vt.",
        equations("Vov = VGS - Vt", "k = kp*W/L", "ID_active = k/2*Vov**2", "ID_triode = k*(Vov*VDS - VDS**2/2)", "Ron = 1/(k*Vov); resistance of the channel at small VDS"),
        symbols("VGS: gate-source voltage | V", VTH, VOV, K, "kp: process constant | A/V^2", "W: channel width | m", "L: channel length | m", "VDS: drain-source voltage | V", "ID_active: current if active | A", "ID_triode: current if in triode | A", "Ron: on-resistance | ohm"),
        tests=(test("VGS", "Vt", "A channel exists.", "Cutoff: no current."), test("VDS", "Vov", "Active: use ID_active.", "Triode: use ID_triode.")),
        leaves_out="Channel-length modulation, the body effect, and a small current below the threshold.",
        mistakes=("Saturation of a MOSFET is the amplifying region. For a bipolar transistor the same word means the opposite.",), see=("mosfet bias",)),
    Topic(
        "mosfet bias", "gate divider source resistor operating point quadratic dc drain current",
        "The gate takes no current, so the divider is exact. Gate voltage = VGS + RS*ID, and the current goes with the square of the overdrive: together a quadratic equation. Of its "
        "two answers only the one with VGS above the threshold is real. For two supplies count from the negative one.",
        equations("VG = VDD*RG2/(RG1 + RG2)", "Vov = (sqrt(1 + 2*k*RS*(VG - Vt)) - 1)/(k*RS); the possible answer of the quadratic", "ID = k/2*Vov**2", "VGS = Vt + Vov", "VDS = VDD - ID*(RD + RS)"),
        symbols("VDD: supply | V", "RG1: from the supply to the gate | ohm", "RG2: from the gate to ground | ohm", "VG: gate voltage | V", VOV, K, "RS: source resistor | ohm", VTH, ID, "VGS: gate-source voltage | V", "RD: drain resistor | ohm", "VDS: drain-source voltage | V"),
        tests=(test("VDS", "Vov", "The transistor is active.", "Triode: the square law does not hold. Lower RD or the current."),),
        leaves_out="The body effect, which raises the threshold when the source is not tied to the body.",
        mistakes=("Check VDS against the overdrive, not against 0.2 V.",), circuit="common source"),
    Topic(
        "mosfet current mirror", "mos current mirror w/l ratio copy",
        "Same gate-source voltage, so the currents go with W/L. The first transistor has gate and drain tied together and is therefore always active. The second must keep its drain above the overdrive.",
        equations("Iref = (Vtotal - VGS)/R", "Iref = k1/2*(VGS - Vt)**2", "Iout = Iref*ratio"),
        symbols("Vtotal: voltage across resistor and transistor | V", "VGS: gate-source voltage | V", "R: reference resistor | ohm", "Iref: reference current | A", "k1: constant times W/L of the first | A/V^2", VTH, "Iout: copied current | A", "ratio: W/L of the second divided by that of the first"),
        leaves_out="Channel-length modulation: the copy grows a little with its drain voltage.",
        mistakes=("Compare W/L, not W alone.",), circuit="current mirror"),
    Topic(
        "mosfet small signal", "gm transconductance output resistance lambda pi model t model",
        "For signals well below twice the overdrive the drain current moves by gm times the gate-source signal. There is no input current. In the T model 1/gm stands in the source, the place re has in a bipolar transistor.",
        equations("gm = 2*ID/Vov", "gm = k*Vov", "gm = sqrt(2*k*ID)", "ro = 1/(lam*ID)", "highest = gm*ro"),
        symbols(GM, ID, VOV, K, "ro: output resistance | ohm", "lam: channel-length modulation, lambda | 1/V", "highest: largest gain of one transistor"),
        leaves_out="The body effect and the capacitances.",
        mistakes=("At the same current a MOSFET has a much smaller gm than a bipolar transistor, so less gain.",)),
    Topic(
        "common source amplifier", "cs amplifier mosfet gain source degeneration",
        "Signal into the gate, output at the drain, inverted. The gain is the resistance at the drain divided by 1/gm plus what is left in the source. The input resistance is only that of the bias resistors.",
        equations("RLeff = parallel(RD, RL)", "gain = -RLeff/(1/gm + RSac)", "Rin = parallel(RG1, RG2)", "Rout = RD", "ceiling = 2*ID*RD/Vov; largest gain, without load and with RSac = 0", "gm = 2*ID/Vov"),
        symbols("RD: drain resistor | ohm", "RL: load | ohm", "RLeff: both in parallel | ohm", GM, "RSac: resistance in the source that the signal sees | ohm", "gain: gate to output", "RG1: upper gate resistor | ohm", "RG2: lower gate resistor | ohm",
                "Rin: input resistance | ohm", "Rout: output resistance | ohm", ID, VOV, "ceiling: largest possible gain"),
        leaves_out="ro in parallel with RD, and the body effect.",
        mistakes=("Less overdrive gives more gain, but also less room for the input signal.",), circuit="common source"),
    Topic(
        "common drain amplifier", "source follower buffer cd amplifier",
        "Signal into the gate, output at the source. The gain is below 1, noticeably lower than with a bipolar follower because 1/gm is larger.",
        equations("RLeff = parallel(RS, RL)", "gain = RLeff/(1/gm + RLeff)", "Rin = parallel(RG1, RG2)", "Rout = parallel(RS, 1/gm)"),
        symbols("RS: source resistor | ohm", "RL: load | ohm", "RLeff: both in parallel | ohm", GM, "gain: gate to output", "RG1: upper gate resistor | ohm", "RG2: lower gate resistor | ohm", "Rin: input resistance | ohm", "Rout: output resistance | ohm"),
        leaves_out="The body effect, which lowers the gain further.", circuit="common drain"),
    Topic(
        "common gate amplifier", "cg amplifier low input resistance",
        "Signal into the source, gate grounded for signals, output at the drain, not inverted. The input resistance is low, about 1/gm.",
        equations("RLeff = parallel(RD, RL)", "gain = gm*RLeff", "Rin = parallel(RS, 1/gm)", "Rout = RD", "total = gain*Rin/(Rsource + Rin)"),
        symbols("RD: drain resistor | ohm", "RL: load | ohm", "RLeff: both in parallel | ohm", GM, "gain: source to output", "RS: source resistor | ohm", "Rin: input resistance | ohm", "Rout: output resistance | ohm", "Rsource: resistance of the signal source | ohm", "total: gain from the signal source")),
    Topic(
        "mosfet distortion", "square law second harmonic distortion thd gate signal",
        "The square law produces a second harmonic that grows with the gate-source signal compared with the overdrive.",
        equations("part = 1/(1 + gm*RSac); share of the input between gate and source", "thd = 100*vin*part**2/(4*Vov)"),
        symbols("part: share of the input signal at the transistor", GM, "RSac: resistance in the source that the signal sees | ohm", "vin: peak of the gate signal | V", VOV, "thd: distortion in percent"),
        leaves_out="Higher harmonics, which the source resistor adds in small amounts.",
        mistakes=("More overdrive lowers distortion and gain together.",)),
    Topic(
        "measuring a mosfet", "mosfet characterization threshold voltage process constant lambda from measurements extract",
        "In the active region the square root of the current is a straight line over the gate voltage. Two points give its slope, which is the constant k, and its crossing with zero, which is "
        "the threshold. Tie drain and gate together: then the transistor is always active. Two drain voltages at one gate voltage give lambda.",
        equations("k = 2*((sqrt(I2) - sqrt(I1))/(VGS2 - VGS1))**2", "Vt = VGS1 - sqrt(2*I1/k)", "lam = (Ib/Ia - 1)/(VDSb - VDSa*Ib/Ia)"),
        symbols(K, "I1: current at VGS1 | A", "I2: current at VGS2 | A", "VGS1: lower gate voltage | V", "VGS2: higher gate voltage | V", VTH, "lam: channel-length modulation, lambda | 1/V", "Ia: current at VDSa | A", "Ib: current at VDSb | A",
                "VDSa: lower drain voltage | V", "VDSb: higher drain voltage | V"),
        mistakes=("Points below or close to the threshold do not fit the straight line.",), see=("mosfet regions",)),
)
