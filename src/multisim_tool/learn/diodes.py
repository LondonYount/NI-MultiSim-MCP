# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Diodes and the way from mains to DC."""

from .topic import Topic
from .writing import VT, equations, symbols, test

VD = "VD: voltage of a conducting diode | V | 0.7"
TOPICS = (
    Topic(
        "diode models", "diode ideal constant voltage drop 0.7 on off exponential piecewise",
        "A diode lets current through in one direction. Three models, from rough to fine: a one-way switch; a switch that costs 0.7 V; and the "
        "exponential curve. By hand: assume the diode is off, work out the voltage it would see, and turn it on if that is above 0.7 V. Then "
        "replace it by a 0.7 V source and check that its current runs forward. The equations are for a source, a resistor and a diode in series.",
        equations("I = (Vin - VD)/R"),
        symbols("Vin: source | V", VD, "R: series resistor | ohm", "I: diode current | A"),
        tests=(test("Vin", "VD", "The diode conducts.", "The diode is off: no current, and the resistor drops nothing."),),
        leaves_out="The real drop grows by about 60 mV for every ten times more current and falls by 2 mV per degree.",
        mistakes=("A negative current in the result means that the assumed state was wrong.",), see=("diode equation",)),
    Topic(
        "diode equation", "exponential shockley saturation current thermal voltage emission coefficient",
        "Every extra 60 mV or so gives ten times more current. The scale current IS is tiny and depends on the diode and the temperature.",
        equations("ID = IS*(exp(VD/(n*VT)) - 1)", "rd = n*VT/ID; slope at the bias point, for small signals"),
        symbols("ID: diode current | A", "IS: saturation current | A", "VD: diode voltage | V", "n: emission coefficient, 1 to 2 | | 1", VT, "rd: small-signal resistance | ohm"),
        leaves_out="The resistance of the diode itself, and breakdown in reverse.",
        mistakes=("The thermal voltage is 25 mV at 17 degrees and 25.85 mV at 27, which Multisim uses. The exponential makes that visible.",)),
    Topic(
        "small-signal diode", "dynamic resistance rd small signal ac attenuator",
        "Around its bias current a diode acts like a resistor. First find the DC current with all AC sources at zero, then replace the diode by rd and "
        "all DC sources by their zero value: supplies become ground. The last equation is for a signal through R into the diode.",
        equations("rd = n*VT/ID", "vout = vin*rd/(R + rd)"),
        symbols("rd: small-signal resistance | ohm", "n: emission coefficient | | 1", VT, "ID: DC current | A", "vin: small input signal | V", "vout: signal across the diode | V", "R: series resistor | ohm"),
        leaves_out="It holds for a few millivolts across the diode. Beyond about 10 mV the curve bends noticeably."),
    Topic(
        "half-wave rectifier", "rectifier single diode piv",
        "One diode passes the positive half of the wave, less its own drop. In the other half it has to block the whole negative peak.",
        equations("Vout = Vs - VD; peak at the output", "PIV = Vs; without a capacitor", "Vdc = Vout/pi; average without a capacitor, for peaks well above VD"),
        symbols("Vs: peak of the secondary | V", VD, "Vout: peak of the output | V", "PIV: reverse voltage the diode must stand | V", "Vdc: average output | V"),
        mistakes=("With a capacitor at the output the reverse voltage nearly doubles: Vs plus the held output.",), circuit="half-wave rectifier", see=("filter capacitor",)),
    Topic(
        "full-wave rectifiers", "bridge center tap full wave rectifier piv transformer",
        "Both halves of the wave are used, so the ripple has twice the line frequency. A center tap needs two diodes and loses one drop, but each diode "
        "must block nearly twice the peak. A bridge needs four diodes, loses two drops, and each blocks one peak only.",
        equations("Vtap = Vs - VD; peak output with a center tap, Vs is one half", "PIVtap = 2*Vs - VD", "Vbridge = Vs - 2*VD; peak output with a bridge", "PIVbridge = Vs - VD"),
        symbols("Vs: peak of the secondary, or of one half | V", VD, "Vtap: peak output with a center tap | V", "PIVtap: reverse voltage there | V",
                "Vbridge: peak output with a bridge | V", "PIVbridge: reverse voltage there | V"),
        mistakes=("Source and output of a bridge cannot share a ground: that shorts one diode.",), circuit="bridge rectifier"),
    Topic(
        "filter capacitor", "ripple smoothing reservoir capacitor diode peak current conduction angle",
        "The capacitor is charged near each peak and feeds the load in between. While it feeds the load alone its voltage falls almost in a straight "
        "line. A larger capacitor gives less ripple, but the diodes then conduct for a shorter time with higher current peaks.",
        equations("IL = Vp/RL", "Vr = IL/(pulses*f*C)", "ripple = 100*Vr/Vp", "Iavg = IL*(1 + 2*pi/pulses*sqrt(Vp/(2*Vr))); average current while the diodes conduct",
                  "Imax = IL*(1 + 4*pi/pulses*sqrt(Vp/(2*Vr))); at the start of each pulse"),
        symbols("Vp: peak output | V", "RL: load | ohm", "IL: load current | A", "Vr: ripple, peak to peak | V", "ripple: ripple in percent of the peak", "f: line frequency | Hz | 60",
                "pulses: 1 for half-wave, 2 for full-wave and bridge | | 2", "C: filter capacitor | F", "Iavg: diode current while conducting | A", "Imax: peak diode current | A"),
        leaves_out="It assumes a ripple of less than about 10%, and no resistance in transformer and diodes, which makes the current peaks look too high.",
        mistakes=("Use the largest load current: that is the smallest load resistance.",), circuit="bridge rectifier"),
    Topic(
        "dc power supply", "ac adapter transformer turns ratio design supply regulator",
        "Work backwards from the load: the output plus the diode drops gives the peak of the secondary, that gives the turns ratio, and the ripple gives the capacitor.",
        equations("Vs = Vout + drops*VD", "turns = Vline*sqrt(2)/Vs; primary to secondary", "RL = Vout/Imax", "C = 1/(2*f*RL*ripple); full-wave, ripple as a fraction such as 0.05"),
        symbols("Vout: wanted peak output | V", "drops: 2 for a bridge, 1 for a center tap, where Vs is one half | | 2", VD, "Vs: peak of the secondary | V", "Vline: line voltage, RMS | V | 120",
                "turns: turns ratio", "Imax: largest load current | A", "RL: smallest load resistance | ohm", "f: line frequency | Hz | 60", "ripple: peak-to-peak ripple as a fraction of the output", "C: filter capacitor | F"),
        mistakes=("With a center tap the whole secondary has twice the voltage of one half, so the full ratio is half as large.",), circuit="bridge rectifier"),
    Topic(
        "zener regulator", "zener breakdown voltage regulator shunt",
        "A zener diode in reverse keeps its voltage nearly constant while its current changes. The series resistor takes the difference to the input, "
        "and the diode takes whatever current the load leaves over.",
        equations("IS = (Vin - VZ)/R", "IL = VZ/RL", "IZ = IS - IL", "PZ = VZ*IZ"),
        symbols("Vin: unregulated input | V", "VZ: zener voltage | V", "R: series resistor | ohm", "IS: current through the resistor | A", "RL: load | ohm", "IL: load current | A", "IZ: zener current | A", "PZ: heat in the zener | W"),
        tests=(test("IZ", "0", "The zener regulates.", "Nothing is left for the zener: the output drops below VZ."),),
        mistakes=("Check the lowest input with the largest load, and the heat at the highest input without load.",)),
    Topic(
        "limiter", "clipper clipping circuit transfer curve piecewise output versus input clamp",
        "A resistor followed by a diode to a fixed voltage limits the output. Below the limit the diode is off and the output follows the input. Above it the diode conducts and holds the "
        "output. For the curve of output against input, find the input at which each diode turns on, and work out one straight line for each side.",
        equations("Vlimit = Vref + VD", "Vfree = Vin*RL/(R + RL); output while the diode is off", "Vturn = Vlimit*(R + RL)/RL; input at which it turns on", "I = (Vin - Vlimit)/R - Vlimit/RL; diode current above that"),
        symbols("Vref: voltage behind the diode | V", VD, "Vlimit: highest output | V", "Vin: input | V", "R: series resistor | ohm", "RL: load | ohm", "Vfree: output without the diode | V", "Vturn: turn-on input | V", "I: diode current | A"),
        tests=(test("Vfree", "Vlimit", "The diode conducts: the output stays at Vlimit.", "The diode is off: the output is Vfree."),),
        leaves_out="The corner is rounded, because a diode turns on gradually.",
        mistakes=("For the negative side turn the diode and all signs round.", "A DC sweep of the input shows the whole curve."), see=("diode models",)),
    Topic(
        "precision rectifier", "superdiode op-amp diode rectifier inside the feedback loop",
        "With the diode inside the feedback loop the op-amp supplies the diode drop, and even millivolts are rectified. For positive inputs the output equals the input times the gain. "
        "For negative inputs the diode opens the loop, the output stays at zero, and the op-amp runs to its negative rail.",
        equations("Vout = Vin*(1 + R2/R1); for positive inputs", "Vopamp = Vout + VD", "dead = VD/A0; input needed to turn the diode on"),
        symbols("Vin: input | V", "R1: from the minus input to ground | ohm", "R2: feedback from the output | ohm", "Vout: output behind the diode | V", VD, "Vopamp: output of the op-amp | V", "A0: open-loop gain | | 100000", "dead: dead zone at the input | V"),
        leaves_out="The time the op-amp needs to come back from the rail, which limits it to low frequencies.",
        mistakes=("Take the feedback from behind the diode, not from the op-amp.",), see=("half-wave rectifier",)),
)
