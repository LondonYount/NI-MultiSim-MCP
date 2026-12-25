# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Bipolar transistors: regions, bias, small signals and the basic amplifiers."""

from .topic import Topic
from .writing import BETA, VBE, VT, equations, symbols, test

IC, VCC, RE_SMALL = "IC: collector current | A", "VCC: supply | V", "re: small-signal emitter resistance | ohm"
SATURATION = "VCEsat: collector-emitter voltage in saturation | V | 0.2"
TOPICS = (
    Topic(
        "bjt regions", "bipolar npn pnp active saturation cutoff operating region mode",
        "The base-emitter junction decides whether a transistor conducts, the collector voltage whether it amplifies. Cutoff: the base-emitter junction is not "
        "forward biased and nothing flows. Active: it conducts and the collector is far enough away; the collector current is beta times the base current and "
        "hardly depends on the collector voltage. Saturation: the collector has come down to the emitter, and the current is set by the outside circuit. "
        "A PNP does the same with all voltages and currents turned round.",
        equations("IC = beta*IB; in the active region only", "IE = IC + IB", "alpha = beta/(beta + 1)", "VCE = VC - VE"),
        symbols(IC, BETA, "IB: base current | A", "IE: emitter current | A", "alpha: IC/IE", "VC: collector voltage | V", "VE: emitter voltage | V", "VCE: collector-emitter voltage | V", SATURATION),
        tests=(test("VCE", "VCEsat", "Active, if the base-emitter junction conducts.", "Saturated: IC is smaller than beta*IB, and the stage no longer amplifies."),),
        leaves_out="In the active region the current still rises slightly with VCE (Early effect).",
        mistakes=("Assume active, solve, then check VCE. Without that check the numbers mean nothing.",), see=("bjt bias",)),
    Topic(
        "bjt bias", "voltage divider bias operating point quiescent dc collector current base current negligible beta independent",
        "The divider fixes the base voltage, the emitter follows 0.7 V below, and the emitter resistor turns that into the current. If the divider carries at "
        "least ten times the base current, beta hardly matters. A drop of about 1 V across RE makes the current insensitive to VBE too: 0.1 V then "
        "changes it by only 10%. For two supplies count all voltages from the negative one.",
        equations("VB = VCC*RB2/(RB1 + RB2); base current neglected", "VE = VB - VBE", "IE = VE/RE", "IC = IE; the base current is neglected", "IB = IC/beta", "VCE = VCC - IC*RC - VE",
                  "ratio = VCC/(RB1 + RB2)/IB; divider current compared with the base current",
                  "ICfull = beta*(VB - VBE)/(parallel(RB1, RB2) + (beta + 1)*RE); with the base current"),
        symbols(VCC, "RB1: from the supply to the base | ohm", "RB2: from the base to ground | ohm", "RC: collector resistor | ohm", "RE: emitter resistor | ohm", "VB: base voltage | V", VBE,
                "VE: emitter voltage | V", "IE: emitter current | A", IC, "IB: base current | A", BETA, "VCE: collector-emitter voltage | V", SATURATION,
                "ratio: how much larger the divider current is", "enough: ratio that makes the base current negligible | | 10", "ICfull: collector current without neglecting the base current | A"),
        tests=(test("VCE", "VCEsat", "The transistor is active.", "Saturated: lower RC or the current."),
               test("ratio", "enough", "The base current is negligible.", "The base current matters: use the full result, or a stiffer divider.")),
        leaves_out="The base current, which makes the real current a little smaller.",
        mistakes=("VBE is 0.7 V only while the transistor conducts.",), circuit="common emitter", see=("bjt regions", "bjt small signal")),
    Topic(
        "current source and mirror", "bjt current mirror bias current reference matched transistors",
        "Two equal transistors with the same base-emitter voltage carry the same current. A resistor sets the current in the first, which has collector and base "
        "tied together, and the second copies it whatever its collector voltage is, as long as it stays active.",
        equations("Iref = (Vtotal - VBE)/R", "Iout = Iref/(1 + 2/beta); two base currents are taken from the reference"),
        symbols("Vtotal: voltage across resistor and transistor | V", VBE, "R: reference resistor | ohm", "Iref: reference current | A", "Iout: copied current | A", BETA),
        leaves_out="The Early effect: the copy grows a little with its collector voltage.",
        mistakes=("Both transistors must have the same temperature and size.", "It is a current sink with NPNs and a source with PNPs."), circuit="current mirror"),
    Topic(
        "bjt small signal", "gm transconductance re rpi hybrid pi t model early voltage output resistance ro",
        "For a few millivolts at the base a transistor is linear: the collector current moves by gm times the base-emitter signal. The pi model puts rpi between base "
        "and emitter, the T model puts re into the emitter. Both give the same answers; the T model is quicker when there is a resistor in the emitter. "
        "To draw the small-signal circuit, ground the DC supplies and short the large capacitors. A PNP has the same model.",
        equations("gm = IC/VT", "re = VT/IC; more exactly VT/IE, which is 1% less at beta = 100", "rpi = beta/gm", "ro = VA/IC", "highest = gm*ro; largest gain one transistor can have"),
        symbols("gm: transconductance | A/V", IC, VT, RE_SMALL, "rpi: resistance into the base with the emitter grounded | ohm", BETA, "ro: output resistance | ohm", "VA: Early voltage | V", "highest: intrinsic gain"),
        leaves_out="The capacitances inside the transistor, and the small series resistances of base and emitter.",
        mistakes=("gm comes from the DC current, so solve the bias first.", "The base-emitter signal must stay below about 5 mV for low distortion."), see=("bjt resistances",)),
    Topic(
        "bjt resistances", "impedance looking into base emitter collector reflection rule input output resistance",
        "What stands in the emitter looks beta + 1 times larger from the base, and what stands at the base looks beta + 1 times smaller from the emitter. "
        "The collector looks like an open end. With these three rules most amplifiers can be solved by inspection.",
        equations("into_base = (beta + 1)*(re + ZE)", "into_emitter = re + ZB/(beta + 1)", "base_to_collector = -ZC/(re + ZE)", "base_to_emitter = ZE/(re + ZE)", "emitter_to_collector = ZC/(re + ZB/(beta + 1))"),
        symbols("into_base: resistance into the base | ohm", "into_emitter: resistance into the emitter | ohm", BETA, RE_SMALL, "ZE: everything from emitter to signal ground | ohm", "ZB: everything from base to signal ground | ohm",
                "ZC: everything from collector to signal ground | ohm", "base_to_collector: gain", "base_to_emitter: gain", "emitter_to_collector: gain"),
        leaves_out="ro, which matters when ZC is very large, as with a current source for a load."),
    Topic(
        "common emitter amplifier", "ce amplifier voltage gain emitter degeneration bypass capacitor",
        "Signal into the base, output at the collector, inverted. The gain is the resistance at the collector divided by the resistance in the emitter. A resistor left "
        "unbypassed in the emitter lowers the gain, but makes it steadier, raises the input resistance and lowers the distortion.",
        equations("re = VT/IC", "RLeff = parallel(RC, RL)", "gain = -RLeff/(re + REac)", "Rin = parallel(RB, (beta + 1)*(re + REac))", "Rout = RC",
                  "ceiling = IC*RC/VT; largest gain, without load and with REac = 0", "total = gain*Rin/(RS + Rin)"),
        symbols(RE_SMALL, VT, IC, "RC: collector resistor | ohm", "RL: load | ohm", "RLeff: both in parallel | ohm", "REac: resistance in the emitter that the signal sees | ohm", "gain: base to output",
                "RB: RB1 and RB2 in parallel | ohm", BETA, "Rin: input resistance | ohm", "Rout: output resistance | ohm", "ceiling: largest possible gain", "RS: source resistance | ohm", "total: gain from the source"),
        leaves_out="ro in parallel with RC, and the resistance inside the transistor.",
        mistakes=("With a bypass capacitor across all of RE, REac is 0, but RE still sets the bias.", "The gain depends on the DC drop across RC, not on beta."),
        circuit="common emitter", see=("swing and distortion", "coupling capacitors")),
    Topic(
        "common collector amplifier", "emitter follower buffer cc amplifier low output resistance",
        "Signal into the base, output at the emitter. The output follows the input with a gain just below 1 and is not inverted. The input resistance is high and the output "
        "resistance low, so it stands between a gain stage and a heavy load.",
        equations("re = VT/IC", "RLeff = parallel(RE, RL)", "gain = RLeff/(re + RLeff)", "Rin = parallel(RB, (beta + 1)*(re + RLeff))", "Rout = parallel(RE, re + parallel(RB, RS)/(beta + 1))",
                  "Vdown = IC*RLeff; largest negative peak before the transistor runs out of current"),
        symbols(RE_SMALL, VT, IC, "RE: emitter resistor | ohm", "RL: load | ohm", "RLeff: both in parallel | ohm", "gain: base to output", "RB: base resistors in parallel | ohm", BETA, "Rin: input resistance | ohm",
                "RS: source resistance | ohm", "Rout: output resistance | ohm", "Vdown: limit of the negative peak | V"),
        mistakes=("A follower cannot pull the output below what its DC current allows: small loads need more bias current.",), circuit="common collector"),
    Topic(
        "common base amplifier", "cb amplifier low input resistance non-inverting",
        "Signal into the emitter, base grounded for signals, output at the collector. Same gain as a common emitter but not inverted, with a very low input resistance.",
        equations("re = VT/IC", "RLeff = parallel(RC, RL)", "gain = RLeff/re", "Rin = parallel(RE, re)", "Rout = RC", "total = gain*Rin/(RS + Rin)"),
        symbols(RE_SMALL, VT, IC, "RC: collector resistor | ohm", "RL: load | ohm", "RLeff: both in parallel | ohm", "gain: emitter to output", "RE: emitter resistor | ohm", "Rin: input resistance | ohm",
                "Rout: output resistance | ohm", "RS: source resistance | ohm", "total: gain from the source"),
        mistakes=("Most of the signal is lost in the source resistance unless that is well below re.",), circuit="common base"),
    Topic(
        "swing and distortion", "thd clipping headroom output swing harmonic distortion exponential maximum output",
        "The collector can rise until the transistor turns off and fall until it saturates. The smaller of the two is the largest clean peak. Well before that the exponential "
        "curve already distorts: the second harmonic grows with the signal between base and emitter.",
        equations("up = IC*parallel(RC, RL)", "down = VCE - VCEsat; for a small resistance in the emitter", "clean = min(up, down)",
                  "vbe = Vpeak*VT/(IC*RC); part of the signal across the junction, without a load", "thd = 100*vbe/(4*VT)*re/(re + REac)", "re = VT/IC"),
        symbols(IC, "RC: collector resistor | ohm", "RL: load | ohm", "up: room upwards | V", "VCE: DC collector-emitter voltage | V", SATURATION, "down: room downwards | V", "clean: largest peak | V", "Vpeak: peak of the output | V", VT,
                "vbe: peak signal from base to emitter | V", RE_SMALL, "REac: resistance in the emitter that the signal sees | ohm", "thd: total harmonic distortion in percent"),
        leaves_out="Harmonics above the second. It holds for small distortion.",
        mistakes=("A low distortion number does not mean that there is no clipping. Check both.",), see=("common emitter amplifier",)),
    Topic(
        "multistage amplifier", "cascade two stage three stage loading gain product buffer how many stages",
        "The total gain is the product of the stages, each measured with the next one connected. The input resistance of a stage is part of the load of the stage before it. "
        "Use gain stages until the gain is reached with little distortion, and a follower if the load is small compared with the collector resistor.",
        equations("loss = Rin2/(Rout1 + Rin2)", "gain = A1*loss*A2; A1 and A2 without load at their outputs", "gain_db = 20*log10(abs(gain))"),
        symbols("Rout1: output resistance of the first stage | ohm", "Rin2: input resistance of the second | ohm", "loss: part that gets across", "A1: gain of the first stage, unloaded", "A2: gain of the second stage",
                "gain: total gain", "gain_db: total gain in dB | dB"),
        mistakes=("Do not count the loading twice: either load the first stage or use the loss factor.", "Two inverting stages give an output in phase.",), circuit="common emitter"),
    Topic(
        "coupling capacitors", "low frequency cutoff coupling bypass capacitor emitter capacitor size",
        "Each coupling capacitor sees the resistance on its left plus the one on its right, and forms a high-pass with it. A bypass capacitor sees the small resistance at the "
        "emitter, so it must be the largest. When several corners lie close together the total one is higher than each.",
        equations("f1 = 1/(2*pi*C1*(RS + Rin))", "f2 = 1/(2*pi*C2*(Rout + RL))", "f3 = 1/(2*pi*CE*Remitter)", "fsafe = f1 + f2 + f3; the real corner is not above this estimate"),
        symbols("f1: corner of the input capacitor | Hz", "C1: input capacitor | F", "RS: source resistance | ohm", "Rin: input resistance | ohm", "f2: corner of the output capacitor | Hz", "C2: output capacitor | F",
                "Rout: output resistance | ohm", "RL: load | ohm", "f3: corner of the bypass capacitor | Hz", "CE: bypass capacitor | F", "Remitter: resistance it sees, about re plus what is in series with it | ohm",
                "fsafe: cautious estimate of the lower cutoff | Hz"),
        mistakes=("The bypass capacitor sees re, not RE.",)),
    Topic(
        "miller effect", "high frequency upper cutoff collector base capacitance bandwidth",
        "A capacitance between input and output of an inverting stage looks larger from the input by one plus the gain, because its other end moves the opposite way. It usually "
        "sets the upper cutoff of a common emitter or common source stage.",
        equations("Cin = Cx + Cf*(1 + gain)", "fhigh = 1/(2*pi*Rsource*Cin)"),
        symbols("Cin: capacitance seen at the input | F", "Cx: capacitance from input to ground | F", "Cf: capacitance from input to output | F", "gain: size of the gain", "Rsource: resistance that drives the input | ohm", "fhigh: upper cutoff | Hz"),
        leaves_out="The capacitance at the output."),
    Topic(
        "differential pair", "long tailed pair differential amplifier tail current",
        "Two equal transistors share one tail current. A difference between the bases moves current from one side to the other, while a voltage on both bases changes almost nothing.",
        equations("IC = Itail/2", "re = VT/IC", "gain = RC/re; difference in, difference out", "single = RC/(2*re); difference in, one collector out", "common = RC/(2*Rtail); same signal on both, one collector", "CMRR = single/common"),
        symbols("Itail: tail current | A", IC, RE_SMALL, VT, "RC: each collector resistor | ohm", "gain: differential gain", "single: gain to one collector", "Rtail: resistance of the tail | ohm", "common: common-mode gain", "CMRR: how much better the difference gets through"),
        leaves_out="Unequal transistors, which add an offset of a few millivolts.",
        mistakes=("It is linear only for differences up to about 20 mV.",), circuit="differential pair"),
    Topic(
        "measuring a transistor", "bjt characterization curve tracer beta early voltage saturation current from measurements output characteristic",
        "Two points on the output curve at the same base current give the Early voltage, one gives beta, and one base voltage gives the scale current. Measure in the active region.",
        equations("beta = IC1/IB", "go = (IC2 - IC1)/(VCE2 - VCE1); slope of the curve", "ro = 1/go", "VA = IC1/go - VCE1", "IS = IC1/exp(VBE/VT)"),
        symbols("beta: current gain IC/IB", "IC1: current at VCE1 | A", "IB: base current | A", "IC2: current at VCE2 | A", "VCE1: lower collector voltage | V", "VCE2: higher collector voltage | V", "go: output conductance | A/V",
                "ro: output resistance | ohm", "VA: Early voltage | V", "IS: scale current | A", VBE, VT),
        leaves_out="The transistor warms up during the measurement, which raises the current.",
        mistakes=("beta varies widely between parts of the same type. A good design does not depend on it.",), see=("bjt small signal",)),
    Topic(
        "amplifier design steps", "how to design a common emitter amplifier from specifications supply swing gain input resistance scaling",
        "Start with the voltages. Give the emitter resistor about 1 V for a steady bias, keep room for the swing, and give the rest to RC: that allows the most gain with the least distortion. "
        "Compare the wanted gain with the ceiling. Choose the current from the supply limit, make the base divider carry ten times the base current, and lower the gain with a resistor in "
        "the emitter. Multiplying every resistor by the same factor raises both resistances and leaves gain and swing alone.",
        equations("VRC = VCC - Vpeak - VRE - VCEsat; the most RC may drop", "ceiling = VRC/VT; largest gain without a load", "RC = VRC/IC", "RE = VRE/IC", "Rtotal = VCC*beta/(stiff*IC); RB1 + RB2", "REac = RC/gain - VT/IC; resistance in the emitter for the signal", "supply = IC*(1 + stiff/beta); supply current"),
        symbols(VCC, "Vpeak: wanted peak of the output | V", "VRE: across the emitter resistor | V | 1", SATURATION, "VRC: across the collector resistor | V", "ceiling: largest possible gain", VT, IC, "RC: collector resistor | ohm", "RE: emitter resistor | ohm", BETA,
                "stiff: divider current compared with the base current | | 10", "Rtotal: both base resistors in series | ohm", "gain: size of the wanted gain, load not counted", "REac: resistance in the emitter that the signal sees | ohm", "supply: supply current | A"),
        tests=(test("ceiling", "gain", "One stage can reach the gain.", "One stage is not enough: add a second."), test("VRC", "Vpeak", "There is room for the swing.", "The output clips: raise the supply or accept less swing.")),
        leaves_out="The load, which lowers the gain. A small load needs a follower.",
        mistakes=("Reaching the ceiling exactly leaves no room to lower the distortion.",), circuit="common emitter", see=("common emitter amplifier", "swing and distortion", "multistage amplifier")),
)
