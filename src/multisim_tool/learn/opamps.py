# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Op-amps: ideal rules, the usual circuits, and the limits of real ones."""

from .topic import Topic
from .writing import equations, symbols, test

TOPICS = (
    Topic(
        "ideal op-amp", "operational amplifier negative feedback virtual ground golden rules open loop",
        "An op-amp multiplies the small difference of its inputs by a huge gain A. With feedback to the minus input the output moves until "
        "that difference is almost zero. So for hand math: no current flows into the inputs, and both inputs have the same voltage.",
        equations("Vout = A*(Vplus - Vminus)", "error = 100*noise_gain/(A + noise_gain); percent of gain lost because A is finite"),
        symbols("Vout: output | V", "A: open-loop gain at this frequency", "Vplus: non-inverting input | V", "Vminus: inverting input | V",
                "error: gain error in percent", "noise_gain: 1 + R2/R1 of the circuit"),
        leaves_out="Finite gain and speed, the small input currents, the output resistance and the offset voltage.",
        mistakes=("Equal input voltages need negative feedback. With feedback to the plus input the output goes to a rail.",
                  "Equal voltage does not mean connected: no current flows from one input to the other."), see=("op-amp bandwidth", "slew rate", "op-amp output limits")),
    Topic(
        "inverting amplifier", "inverting op-amp gain r2/r1 virtual ground input resistance",
        "The plus input is grounded, so the minus input stays at 0 V. The input current Vin/R1 cannot enter the op-amp and flows through R2, "
        "which sets the output. With impedances instead of resistors the same ratio gives filters.",
        equations("gain = -R2/R1", "Vout = gain*Vin", "Rin = R1; the minus input is a virtual ground"),
        symbols("gain: closed-loop gain", "R1: from the input to the minus input | ohm", "R2: from the output to the minus input | ohm",
                "Vin: input | V", "Vout: output | V", "Rin: input resistance | ohm"),
        leaves_out="The source resistance, which adds to R1.", circuit="inverting amplifier", see=("op-amp bandwidth",)),
    Topic(
        "non-inverting amplifier", "non inverting op-amp buffer follower gain",
        "The signal goes to the plus input, and the feedback divider makes the minus input follow it. The input takes almost no current. "
        "Without R1 and with a wire for R2 it is a buffer with a gain of 1.",
        equations("gain = 1 + R2/R1", "Vout = gain*Vin"),
        symbols("gain: closed-loop gain", "R1: from the minus input to ground | ohm", "R2: from the output to the minus input | ohm", "Vin: input | V", "Vout: output | V"),
        mistakes=("The gain cannot be below 1. Use a divider in front, or an inverting stage.",), circuit="non-inverting amplifier"),
    Topic(
        "summing amplifier", "adder weighted sum mixer inverting several inputs",
        "Each input sends its own current into the virtual ground, so the inputs do not disturb each other, and the feedback resistor turns the sum into a voltage.",
        equations("Vout = -Rf*(V1/R1 + V2/R2)"),
        symbols("Vout: output | V", "Rf: feedback resistor | ohm", "V1: first input | V", "V2: second input | V", "R1: resistor of the first input | ohm", "R2: resistor of the second input | ohm"),
        leaves_out="Every extra input raises the noise gain 1 + Rf/(R1 parallel R2 ...) and so lowers the bandwidth.", circuit="summing amplifier"),
    Topic(
        "difference amplifier", "differential amplifier subtract common mode rejection cmrr instrumentation",
        "Both input paths get the same gain with opposite sign, so what both inputs share cancels. That needs equal resistor ratios R2/R1 and R4/R3. "
        "R3 leads from V2 to the plus input, R4 from there to ground.",
        equations("Vout = V2*(1 + R2/R1)*R4/(R3 + R4) - V1*R2/R1", "Ad = R2/R1; gain for the difference when both ratios are equal",
                  "Acm = (1 + R2/R1)*R4/(R3 + R4) - R2/R1; what is left for equal inputs"),
        symbols("Vout: output | V", "V1: input at R1, inverted | V", "V2: input at R3 | V", "R1: from V1 to the minus input | ohm", "R2: feedback | ohm",
                "R3: from V2 to the plus input | ohm", "R4: from the plus input to ground | ohm", "Ad: difference gain", "Acm: common-mode gain"),
        leaves_out="Resistor tolerance: 1% parts already leave a few hundredths of the shared signal.",
        mistakes=("The input resistances of the two inputs differ. Use an instrumentation amplifier when that matters.",), circuit="difference amplifier"),
    Topic(
        "instrumentation amplifier", "three op-amp instrumentation gain resistor rg",
        "Two buffers with gain drive a difference amplifier. One resistor RG between them sets the gain, and both inputs take almost no current. "
        "Shared voltage passes the first stage with a gain of 1 only.",
        equations("gain = (1 + 2*R1/RG)*R3/R2", "Vout = gain*(V2 - V1)"),
        symbols("gain: total gain", "R1: feedback resistor of each input op-amp | ohm", "RG: resistor between the two | ohm", "R2: input resistors of the difference stage | ohm",
                "R3: feedback resistor of the difference stage | ohm", "V1: negative input | V", "V2: positive input | V", "Vout: output | V"),
        circuit="instrumentation amplifier"),
    Topic(
        "integrator", "lossy integrator op-amp capacitor feedback low pass active filter",
        "The input current charges the feedback capacitor, so the output is the running sum of the input. A resistor R2 beside the capacitor "
        "keeps the DC gain finite, otherwise the smallest offset drives the output to a rail. The result is an active low-pass that integrates above its corner.",
        equations("fc = 1/(2*pi*R2*C)", "dc_gain = -R2/R1", "size = (R2/R1)/sqrt(1 + (f/fc)**2)", "phase = 180 - atan_deg(f/fc)"),
        symbols("fc: corner frequency | Hz", "R1: input resistor | ohm", "R2: beside the capacitor | ohm", "C: feedback capacitor | F", "dc_gain: gain at low frequency",
                "size: size of the gain at f", "phase: phase at f, inversion included | deg", "f: signal frequency | Hz"),
        mistakes=("It only integrates well above its corner. Keep the signal ten times higher.",), circuit="integrator"),
    Topic(
        "differentiator", "op-amp high pass capacitor input derivative",
        "The current through the input capacitor follows the speed of the input, and R2 turns it into the output. A resistor R1 in series with "
        "the capacitor stops the gain from rising for ever, which would amplify noise and can make the op-amp oscillate.",
        equations("fc = 1/(2*pi*R1*C)", "high_gain = -R2/R1", "size = (R2/R1)/sqrt(1 + (fc/f)**2)", "phase = -180 + atan_deg(fc/f)"),
        symbols("fc: corner frequency | Hz", "R1: in series with the capacitor | ohm", "R2: feedback resistor | ohm", "C: input capacitor | F", "high_gain: gain far above the corner",
                "size: size of the gain at f", "phase: phase at f, inversion included | deg", "f: signal frequency | Hz"),
        mistakes=("It only differentiates well below its corner.",), circuit="differentiator"),
    Topic(
        "op-amp bandwidth", "gain bandwidth product gbw unity gain frequency closed loop bandwidth open loop pole",
        "The open-loop gain of a common op-amp falls by 20 dB per decade from a few hertz on, so gain times frequency is constant. The closed "
        "loop follows its ideal gain up to where the open-loop gain meets the noise gain 1 + R2/R1. More gain means less bandwidth. "
        "An inverting stage has the same noise gain as a non-inverting one, so an inverting gain of 1 has only half of the GBW.",
        equations("GBW = A0*fopen", "noise_gain = 1 + R2/R1", "fclosed = GBW/noise_gain"),
        symbols("GBW: gain-bandwidth product | Hz", "A0: open-loop gain at DC", "fopen: open-loop corner | Hz", "noise_gain: gain seen by the plus input",
                "R1: from the minus input to the input or ground | ohm", "R2: feedback | ohm", "fclosed: closed-loop bandwidth | Hz"),
        leaves_out="Further poles of the op-amp near its unity-gain frequency.",
        mistakes=("Two equal stages in a row have only 0.64 of the bandwidth of one.",)),
    Topic(
        "slew rate", "slewing maximum rate of change v/us triangle distortion full power bandwidth",
        "An op-amp output can only change so fast. A sine is steepest where it crosses zero, with a slope of 2*pi*f times its peak. If that "
        "exceeds the slew rate the sine turns into a triangle. In a chain the stage with the largest output goes first.",
        equations("steepest = 2*pi*f*Vpeak", "fmax = SR/(2*pi*Vpeak); highest frequency for this output", "Vmax = SR/(2*pi*f); largest clean peak at this frequency"),
        symbols("SR: slew rate, 1 V/us is 1e6 | V/s", "f: signal frequency | Hz", "Vpeak: peak of the output | V", "steepest: slope the signal asks for | V/s",
                "fmax: limit of the frequency | Hz", "Vmax: limit of the peak | V"),
        tests=(test("SR", "steepest", "The op-amp can follow.", "The output is slew-limited: a triangle instead of a sine."),),
        mistakes=("It depends on the output amplitude, bandwidth does not. Check both.",)),
    Topic(
        "op-amp output limits", "saturation clipping supply rails output swing maximum input",
        "The output cannot reach beyond its supplies. Many op-amps stop 1 to 2 V before them, and the tops of the wave are cut off.",
        equations("Vlimit = Vsupply - headroom", "Vin_max = Vlimit/gain", "Ipeak = Vlimit/RL"),
        symbols("Vsupply: positive supply | V", "headroom: what the output stays away from the rail | V | 1.5", "Vlimit: largest output peak | V", "gain: size of the gain",
                "Vin_max: largest input peak | V", "RL: load | ohm", "Ipeak: current the output must supply | A"),
        leaves_out="The output current is limited too, often to about 25 mA. A small load clips earlier.",
        mistakes=("A single supply needs the signal lifted to half of it.",)),
    Topic(
        "op-amp dc errors", "input offset voltage input bias current input offset current compensation resistor output offset 741",
        "With no signal the output of a real op-amp is not quite zero. A small offset voltage acts in series with the plus input and is multiplied by the noise gain. "
        "Both inputs also take a small DC current, which drops a voltage across the feedback resistor. A resistor Rp at the plus input, equal to R1 parallel R2, cancels "
        "the common part, and only the difference of the two currents is left. All results are worst cases.",
        equations("noise_gain = 1 + R2/R1", "from_offset = Vos*noise_gain", "from_bias = Ibias*R2; without Rp", "Rp = parallel(R1, R2)", "from_difference = Ios*R2; with Rp"),
        symbols("noise_gain: gain seen by the plus input", "R1: from the minus input to the input or ground | ohm", "R2: feedback | ohm", "Vos: input offset voltage | V", "from_offset: output error from the offset voltage | V",
                "Ibias: average input current | A", "from_bias: output error from the input current | V", "Rp: resistor at the plus input | ohm", "Ios: difference of the input currents | A", "from_difference: output error from it | V"),
        leaves_out="Offset and currents change with temperature.",
        mistakes=("An integrator adds its offset up until it reaches a rail. It needs a resistor beside the capacitor.", "Every input needs a DC path, also behind a coupling capacitor.")),
    Topic(
        "finite open-loop gain", "gain error accuracy loop gain feedback real op-amp input output resistance",
        "The ideal gain formula assumes endless open-loop gain. What counts is the loop gain: the open-loop gain divided by the noise gain. It says how small the error is and how much "
        "feedback improves the resistances.",
        equations("noise_gain = 1 + R2/R1", "loop = A0/noise_gain", "error = 100/(1 + loop); in percent of the ideal gain", "gain = noise_gain/(1 + 1/loop); non-inverting", "inverting = -(R2/R1)/(1 + 1/loop)", "Rout = Ro/(1 + loop)"),
        symbols("noise_gain: gain seen by the plus input", "R1: from the minus input to the input or ground | ohm", "R2: feedback | ohm", "A0: open-loop gain at the signal frequency", "loop: loop gain", "error: missing gain in percent",
                "gain: real non-inverting gain", "inverting: real inverting gain", "Ro: output resistance of the op-amp alone | ohm", "Rout: output resistance with feedback | ohm"),
        mistakes=("A0 falls with frequency: use its value at the signal frequency, about GBW/f.",), see=("op-amp bandwidth",)),
    Topic(
        "common-mode rejection", "cmrr common mode rejection ratio resistor tolerance mismatch noise interference",
        "Interference that reaches both inputs alike should cancel. How well it does is the ratio of the gain for the difference to the gain for the shared part. In a difference amplifier "
        "from separate resistors their tolerance sets the limit, long before the op-amp does.",
        equations("CMRR = Ad/Acm", "CMRR_db = 20*log10(CMRR)", "worst = (1 + Ad)/(4*tolerance); worst case for four resistors"),
        symbols("CMRR: common-mode rejection ratio", "Ad: gain for the difference", "Acm: size of the gain for the shared part", "CMRR_db: the same in dB | dB", "worst: lowest CMRR", "tolerance: of the resistors, as a fraction such as 0.01"),
        see=("difference amplifier", "instrumentation amplifier")),
    Topic(
        "op-amp stage with two corners", "design a transfer function from a bode plot pole zero active filter stage inverting capacitors shelf",
        "An inverting stage with a capacitor beside each resistor has one zero and one pole, each set by its own pair. Bode plots built from straight pieces can be made by a chain of "
        "such stages, one for each zero and pole. Two inverting stages give the sign back.",
        equations("dc_gain = -R2/R1", "fzero = 1/(2*pi*R1*C1)", "fpole = 1/(2*pi*R2*C2)", "high_gain = -C1/C2", "size = (R2/R1)*sqrt((1 + (f/fzero)**2)/(1 + (f/fpole)**2))"),
        symbols("dc_gain: gain at low frequency", "R1: input resistor | ohm", "R2: feedback resistor | ohm", "C1: beside R1 | F", "C2: beside R2 | F", "fzero: the gain rises from here | Hz", "fpole: the gain falls from here | Hz",
                "high_gain: gain far above both", "size: size of the gain at f", "f: signal frequency | Hz"),
        leaves_out="The bandwidth of the op-amp, which must lie well above both corners.",
        mistakes=("Without C1 there is no zero: that is the lossy integrator.",), see=("bode plots", "integrator")),
)
