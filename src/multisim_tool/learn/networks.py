# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Linear circuits: laws, dividers, equivalent sources, and how circuits answer to frequency."""

from .topic import Topic
from .writing import equations, symbols, test

TOPICS = (
    Topic(
        "ohms law and power", "ohm resistance voltage current power dissipation watt",
        "A resistor lets through a current in proportion to the voltage across it, and turns the product of both into heat.",
        equations("V = I*R", "P = V*I", "P = I**2*R"),
        symbols("V: voltage across the resistor | V", "I: current through it | A", "R: resistance | ohm", "P: power | W"),
        mistakes=("Use the voltage across the part, not the voltage of one end to ground.",
                  "Current flows into the end marked plus. Swap one arrow and the sign changes.")),
    Topic(
        "impedance", "reactance capacitor inductor complex frequency jw",
        "For sine waves a capacitor and an inductor obey Ohm's law too, with an impedance that depends on frequency. "
        "A capacitor blocks DC and passes high frequencies; an inductor does the opposite. Capacitor current runs 90 degrees "
        "ahead of its voltage, inductor current 90 degrees behind.",
        equations("w = 2*pi*f", "XC = 1/(w*C); size of a capacitor's impedance 1/(jwC)", "XL = w*L; size of an inductor's impedance jwL"),
        symbols("w: angular frequency in rad/s | Hz", "f: frequency | Hz", "C: capacitance | F", "L: inductance | H",
                "XC: size of the capacitor's impedance | ohm", "XL: size of the inductor's impedance | ohm"),
        leaves_out="Real capacitors and inductors also have some series resistance.",
        mistakes=("w is in rad/s and f in Hz: they differ by 2*pi.",), see=("complex numbers", "first-order filters")),
    Topic(
        "complex numbers", "phasor polar rectangular magnitude phase angle",
        "A sine wave of known frequency has only a size and a phase, so one complex number a + jb describes it. Multiplying "
        "multiplies the sizes and adds the phases; dividing divides the sizes and subtracts the phases. Add and subtract in a + jb form.",
        equations("size = sqrt(a**2 + b**2)", "phase = atan_deg(b/a); right as it stands only for a above zero"),
        symbols("a: real part", "b: imaginary part", "size: magnitude", "phase: angle | deg"),
        mistakes=("With a negative real part the arctangent is off by 180 degrees. Draw the point to see its quadrant.",)),
    Topic(
        "kirchhoffs laws", "kvl kcl node mesh loop nodal analysis",
        "Charge does not pile up in a node, so all currents leaving it add up to zero (KCL). Around any closed loop the voltages add "
        "up to zero (KVL). To solve a circuit: name the unknown node voltages, write KCL at each as (its voltage minus the "
        "neighbour's) / impedance, and solve the equations together. The equation here is for one node Vx with three resistors.",
        equations("Vx = (V1/R1 + V2/R2 + V3/R3)*parallel(R1, R2, R3); KCL at the node, solved for its voltage"),
        symbols("Vx: voltage of the shared node | V", "V1: far end of R1 | V", "V2: far end of R2 | V", "V3: far end of R3 | V",
                "R1: first resistor | ohm", "R2: second resistor | ohm", "R3: third resistor | ohm"),
        mistakes=("Choose one direction, such as leaving the node, and keep it for every term.",
                  "A node held by a voltage source needs no KCL equation: its voltage is known.")),
    Topic(
        "voltage divider", "series resistors divide voltage loading",
        "Parts in series carry the same current, so each takes a share of the voltage in proportion to its impedance.",
        equations("Vout = Vin*Rlow/(Rhigh + Rlow)", "I = Vin/(Rhigh + Rlow)", "Rout = parallel(Rhigh, Rlow); resistance seen by whatever is connected"),
        symbols("Vin: voltage across both | V", "Vout: voltage across the lower one | V", "Rhigh: from the input to the output | ohm",
                "Rlow: from the output to the reference | ohm", "I: current through both | A", "Rout: resistance seen from the output | ohm"),
        leaves_out="The current taken from the output. A load lies parallel to Rlow and pulls the output down.",
        mistakes=("The rule only holds while nothing takes current from the middle.",), see=("thevenin and norton",)),
    Topic(
        "current divider", "parallel resistors divide current",
        "Parts in parallel have the same voltage, so the smaller resistance takes the larger share of the current.",
        equations("I1 = Itotal*R2/(R1 + R2)", "I2 = Itotal*R1/(R1 + R2)", "V = Itotal*parallel(R1, R2)"),
        symbols("Itotal: current into both | A", "I1: current through R1 | A", "I2: current through R2 | A", "R1: first resistor | ohm",
                "R2: second resistor | ohm", "V: voltage across both | V"),
        mistakes=("The share of one branch has the other resistor on top.",)),
    Topic(
        "thevenin and norton", "equivalent circuit source resistance open circuit short circuit",
        "Seen from two terminals, any linear circuit behaves like one voltage source with a series resistance (Thevenin) or one current "
        "source with a parallel resistance (Norton). The open terminals give the voltage, the shorted terminals the current. "
        "For the resistance, set independent sources to zero: a voltage source becomes a wire, a current source a gap.",
        equations("Rth = Vopen/Ishort", "VL = Vopen*RL/(Rth + RL)", "IL = Vopen/(Rth + RL)"),
        symbols("Vopen: open-circuit voltage, the Thevenin voltage | V", "Ishort: short-circuit current, the Norton current | A",
                "Rth: equivalent resistance | ohm", "RL: load | ohm", "VL: voltage at the load | V", "IL: current in the load | A"),
        mistakes=("Dependent sources stay on when the resistance is worked out. Apply a test source instead.",)),
    Topic(
        "superposition", "several sources dc and ac separately linear",
        "In a linear circuit each source acts as if it were alone, and the results add up. That is why the DC solution and the small "
        "signal can be worked out one after the other and added at the end. The equation shows two sources that meet at one output.",
        equations("Vout = V1*R2/(R1 + R2) + V2*R1/(R1 + R2); each term has the other source replaced by a wire"),
        symbols("Vout: voltage where both resistors meet | V", "V1: source behind R1 | V", "V2: source behind R2 | V",
                "R1: first resistor | ohm", "R2: second resistor | ohm"),
        leaves_out="Diodes and transistors are not linear. For them it only works for small signals around a bias point.",
        mistakes=("Power does not add up this way, because it goes with the square of the voltage.",)),
    Topic(
        "sine through a circuit", "transfer function steady state response h(s) h(jw) output for a sine input",
        "A linear circuit turns a sine into a sine of the same frequency with another size and phase. The transfer function H(s) holds "
        "both: put s = j*2*pi*f, take its size and angle, multiply the amplitude by the size and add the angle to the phase. "
        "A DC part goes through separately, with the gain at zero frequency.",
        equations("Aout = size*Ain", "phase_out = phase_in + angle", "delay = -angle/(360*f); time by which the output is late", "size_db = 20*log10(size)"),
        symbols("Ain: amplitude at the input | V", "Aout: amplitude at the output | V", "size: size of H at this frequency", "size_db: the same in dB | dB",
                "angle: angle of H at this frequency | deg", "phase_in: phase of the input | deg | 0", "phase_out: phase of the output | deg",
                "f: frequency | Hz", "delay: time shift | s"),
        mistakes=("This is the answer after switch-on effects have died out.", "Do not mix degrees and radians in one sine.")),
    Topic(
        "first-order filters", "rc low pass high pass cutoff corner frequency time constant",
        "One capacitor with one resistance gives one corner frequency, where the output has fallen by 3 dB and the phase has moved by 45 "
        "degrees. Beyond it the output changes by a factor of 10 (20 dB) per decade. Output across the capacitor: low-pass. Across the resistor: high-pass.",
        equations("fc = 1/(2*pi*R*C)", "tau = R*C", "low = 1/sqrt(1 + (f/fc)**2); gain of the low-pass at f", "high = 1/sqrt(1 + (fc/f)**2); gain of the high-pass at f",
                  "low_phase = -atan_deg(f/fc)", "high_phase = atan_deg(fc/f)"),
        symbols("fc: corner frequency | Hz", "R: resistance the capacitor sees | ohm", "C: capacitance | F", "tau: time constant | s", "f: signal frequency | Hz",
                "low: low-pass gain", "high: high-pass gain", "low_phase: low-pass phase | deg", "high_phase: high-pass phase | deg"),
        leaves_out="The resistance of the source and the load. Both change the R that the capacitor sees.",
        mistakes=("At the corner the gain is 0.707, not 0.5.",), circuit="rc low pass", see=("bode plots",)),
    Topic(
        "bode plots", "bode magnitude phase slope decade pole zero sketch asymptote",
        "Write H(s) as a constant times factors (1 + s/w). Each factor below the line (a pole) bends the size down by 20 dB per decade "
        "from its corner on, each one above it (a zero) bends it up. A lone s above the line gives +20 dB per decade everywhere. "
        "Draw each factor with straight lines and add them. The phase of a pole goes from 0 to -90 degrees between a tenth of its corner and "
        "ten times its corner, that of a zero to +90. A minus sign adds 180 degrees and does not change the size.",
        equations("gain_db = 20*log10(gain)", "decades = log10(f2/f1)", "gain2_db = gain_db + slope*decades; along a straight piece of the plot"),
        symbols("gain: size of the gain in V/V", "gain_db: the same in dB | dB", "f1: where the gain is known | Hz", "f2: where it is wanted | Hz",
                "decades: factors of ten between them", "slope: dB per decade | dB | -20", "gain2_db: gain at f2 | dB"),
        leaves_out="The straight lines are 3 dB off at a corner, and more where two corners lie close together.",
        mistakes=("Use 20*log10 for voltages and 10*log10 for power.",)),
    Topic(
        "second-order rlc", "resonance quality factor q damping bandwidth rlc band pass series",
        "An inductor and a capacitor trade energy at one frequency, the resonance. There their impedances cancel. Q compares the stored with "
        "the lost energy: a high Q gives a narrow peak, Q below 0.5 gives two separate corners. The equations are for all three parts in series.",
        equations("f0 = 1/(2*pi*sqrt(L*C))", "Q = sqrt(L/C)/R", "BW = f0/Q; between the two -3 dB points of the band-pass", "f0 = sqrt(flow*fhigh)", "BW = fhigh - flow"),
        symbols("f0: resonance | Hz", "L: inductance | H", "C: capacitance | F", "R: total series resistance | ohm", "Q: quality factor", "BW: bandwidth | Hz",
                "flow: lower -3 dB frequency | Hz", "fhigh: upper -3 dB frequency | Hz"),
        leaves_out="The resistance of the coil and of the source, which lower Q.",
        mistakes=("The centre is the geometric mean of the corners, not the average.", "In a parallel circuit Q is R*sqrt(C/L), the other way round."),
        circuit="rlc band pass"),
    Topic(
        "peak rms and decibels", "rms peak to peak average decibel db conversion amplitude",
        "RMS is the DC voltage that would heat a resistor equally. For a sine it is the peak divided by the square root of 2.",
        equations("Vrms = Vpeak/sqrt(2); for a sine", "Vpp = 2*Vpeak", "P = Vrms**2/R", "gain_db = 20*log10(gain)"),
        symbols("Vpeak: from zero to the top | V", "Vrms: effective value | V", "Vpp: peak to peak | V", "P: average power | W", "R: resistance | ohm",
                "gain: voltage gain", "gain_db: voltage gain in dB | dB"),
        mistakes=("Mains voltage is given in RMS: 120 V has peaks of 170 V.", "Multisim's AC voltage source asks for the peak.")),
    Topic(
        "step response", "rc charging discharging square wave transient exponential settling rise time",
        "After a sudden change a circuit with one capacitor or coil moves to its new value along an exponential. After one time constant 63% of the way is done, "
        "after five it is practically there. A square wave is a step that repeats.",
        equations("tau = R*C", "v = Vend + (Vstart - Vend)*exp(-t/tau)", "rise = tau*ln(9); from 10% to 90%", "settled = 5*tau; less than 1% is missing"),
        symbols("tau: time constant | s", "R: resistance the capacitor sees | ohm", "C: capacitor | F", "v: voltage at time t | V", "Vend: final voltage | V", "Vstart: voltage at the start | V", "t: time since the step | s",
                "rise: rise time | s", "settled: time to settle | s"),
        mistakes=("The capacitor voltage cannot jump. Its current can.", "R is the resistance seen from the capacitor, with the sources set to zero."), circuit="rc low pass", see=("first-order filters",)),
    Topic(
        "factoring a second-order denominator", "quadratic polynomial second order denominator real poles complex poles split decompose",
        "A denominator 1 + a1*s + a2*s^2 has two poles. With Q below 0.5 they are real, and it splits into two first-order corners. Above 0.5 they are a complex pair, "
        "cannot be split, and the gain can show a peak. RC circuits without an amplifier always have real poles.",
        equations("f0 = 1/(2*pi*sqrt(a2))", "Q = sqrt(a2)/a1", "flow = f0*(1 - sqrt(1 - 4*Q**2))/(2*Q); only for real poles", "fhigh = f0*(1 + sqrt(1 - 4*Q**2))/(2*Q); only for real poles"),
        symbols("a1: factor of s | s", "a2: factor of s^2 | s^2", "f0: natural frequency | Hz", "Q: quality factor", "flow: lower corner | Hz", "fhigh: upper corner | Hz", "limit: border between real and complex poles | | 0.5"),
        tests=(test("Q", "limit", "A complex pair: keep the second-order form.", "Two real poles: split it into two corners."),),
        mistakes=("Divide so that the constant term is 1 before reading a1 and a2.",), see=("bode plots", "second-order rlc")),
)
