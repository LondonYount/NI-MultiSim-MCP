# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Every kind of part we know, and where to get it."""

from __future__ import annotations

from typing import NamedTuple

from .logic import BASIC_LOGIC, CHIP, CLOCK, LOOKERS, basic_place


class Seed(NamedTuple):
    """A part inside one of the samples installed with Multisim."""

    file: str
    name: str


class Swap(NamedTuple):
    """A part in Multisim's database."""

    group: str
    family: str
    name: str


_SMALL = "TRANSISTORS_VIRTUAL"
START = "npn"  # Swaps begin with this part.

KINDS: dict[str, Seed | Swap] = {
    # Passive parts
    "resistor": Seed("Troubleshooting3.ms14", "RESISTOR_VIRTUAL"),
    "capacitor": Seed("ActiveBandPassFilter.ms14", "CAPACITOR_VIRTUAL"),
    "polarized capacitor": Seed("Getting Started 1.ms14", "CAP_ELECTROLIT_VIRTUAL"),
    "inductor": Seed("Get Circuit Image.ms14", "INDUCTOR_VIRTUAL"),
    "potentiometer": Seed("FrequencyDivider.ms14", "POTENTIOMETER_VIRTUAL"),
    "switch": Swap("Basic", "SWITCH", "SPST"),
    "two-way switch": Seed("Getting Started 1.ms14", "SPDT"),
    "transformer": Seed("DiodeRectifierwithLinearRegulators.ms14", "1P1S"),
    # Supplies and grounds
    "ground": Seed("5VRelay.ms14", "GROUND"),
    "vcc": Seed("5VRelay.ms14", "VCC"),
    "vdd": Seed("DC Sweep - CMOS Inverter.ms14", "VDD"),
    "vee": Seed("summer.ms14", "VEE"),
    "vss": Seed("DigitalComponentOutputs.ms14", "VSS"),
    "dc voltage": Seed("Troubleshooting3.ms14", "DC_POWER"),
    # Signal sources
    "ac voltage": Seed("TransferFunction.ms14", "AC_VOLTAGE"),
    "pulse voltage": Seed("DC Sweep - CMOS Inverter.ms14", "PULSE_VOLTAGE"),
    "clock voltage": Seed("FrequencyDivider.ms14", "CLOCK_VOLTAGE"),
    "piecewise voltage": Seed("ThermalModelSimulations.ms14", "PIECEWISE_LINEAR_VOLTAGE"),
    "dc current": Seed("Norton.ms14", "DC_CURRENT"),
    "ac current": Swap("Sources", "SIGNAL_CURRENT_SOURCES", "AC_CURRENT"),
    "pulse current": Swap("Sources", "SIGNAL_CURRENT_SOURCES", "PULSE_CURRENT"),
    "triangle voltage": Swap("Sources", "SIGNAL_VOLTAGE_SOURCES", "TRIANGULAR_VOLTAGE"),
    "piecewise current": Swap("Sources", "SIGNAL_CURRENT_SOURCES", "PIECEWISE_LINEAR_CURRENT"),
    "clock current": Swap("Sources", "SIGNAL_CURRENT_SOURCES", "CLOCK_CURRENT"),
    "voltage-controlled voltage": Swap("Sources", "CONTROLLED_VOLTAGE_SOURCES", "VOLTAGE_CONTROLLED_VOLTAGE_SOURCE"),
    "voltage-controlled current": Swap("Sources", "CONTROLLED_CURRENT_SOURCES", "VOLTAGE_CONTROLLED_CURRENT_SOURCE"),
    "current-controlled voltage": Swap("Sources", "CONTROLLED_VOLTAGE_SOURCES", "CURRENT_CONTROLLED_VOLTAGE_SOURCE"),
    "current-controlled current": Swap("Sources", "CONTROLLED_CURRENT_SOURCES", "CURRENT_CONTROLLED_CURRENT_SOURCE"),
    "arbitrary voltage": Seed("TransformerModels.ms14", "ABM_VOLTAGE"),
    "arbitrary current": Seed("TransformerModels.ms14", "ABM_CURRENT"),
    # Diodes
    "diode": Swap("Diodes", "DIODES_VIRTUAL", "DIODE"),
    "zener": Swap("Diodes", "DIODES_VIRTUAL", "ZENER"),
    "led": Swap("Diodes", "LED", "LED_red"),
    "bridge rectifier": Seed("BridgeRectifierWFilter.ms14", "1B4B42"),
    # Transistors
    "npn": Seed("ELVISBreadboardDiffAmp.ms14", "BJT_NPN"),
    "pnp": Swap("Transistors", _SMALL, "BJT_PNP"),
    "nmos": Swap("Transistors", _SMALL, "MOS_N"),
    "pmos": Swap("Transistors", _SMALL, "MOS_P"),
    "nmos with body": Swap("Transistors", _SMALL, "MOS_N_4T"),
    "pmos with body": Swap("Transistors", _SMALL, "MOS_P_4T"),
    "n-jfet": Swap("Transistors", _SMALL, "JFET_N"),
    "p-jfet": Swap("Transistors", _SMALL, "JFET_P"),
    "scr": Swap("Diodes", "SCR", "2N1599"),
    "igbt": Swap("Transistors", "IGBT", "IRG4BC10UD"),
    # Integrated circuits
    "op-amp": Swap("Analog", "ANALOG_VIRTUAL", "OPAMP_3T_VIRTUAL"),
    "op-amp with supplies": Swap("Analog", "ANALOG_VIRTUAL", "OPAMP_5T_VIRTUAL"),
    "comparator": Swap("Analog", "ANALOG_VIRTUAL", "COMPARATOR_VIRTUAL"),
    "555 timer": Swap("Mixed", "TIMER", "LM555CN"),
    # Logic parts
    **{kind: Swap(*basic_place(name)) for kind, name in BASIC_LOGIC.items()},
    CLOCK: Swap("Sources", "DIGITAL_SOURCES", "DIGITAL_CLOCK"),
    CHIP: Swap("TTL", "74LS", "74LS00N"),
    "logic probe": Swap("Indicators", "PROBE", LOOKERS["logic probe"]),
    "hex display": Swap("Indicators", "HEX_DISPLAY", LOOKERS["hex display"]),
}

# Families to look in when only a part number is given, by kind.
FAMILIES: dict[str, tuple[tuple[str, str], ...]] = {
    "npn": (("Transistors", "BJT_NPN"),),
    "pnp": (("Transistors", "BJT_PNP"),),
    "nmos": (("Transistors", "MOS_ENH_N"), ("Transistors", "POWER_MOS_N")),
    "pmos": (("Transistors", "MOS_ENH_P"), ("Transistors", "POWER_MOS_P")),
    "n-jfet": (("Transistors", "JFET_N"),),
    "p-jfet": (("Transistors", "JFET_P"),),
    "diode": (("Diodes", "DIODE"), ("Diodes", "SWITCHING_DIODE"), ("Diodes", "SCHOTTKY_DIODE")),
    "zener": (("Diodes", "ZENER"),),
    "led": (("Diodes", "LED"),),
    "bridge rectifier": (("Diodes", "FWB"),),
    "scr": (("Diodes", "SCR"),),
    "igbt": (("Transistors", "IGBT"),),
    "op-amp": (("Analog", "OPAMP"),),
    "comparator": (("Analog", "COMPARATOR"),),
    "555 timer": (("Mixed", "TIMER"),),
    **dict.fromkeys(BASIC_LOGIC, (("Misc Digital", "TIL"),)),
    CHIP: (("TTL", "74LS"), ("TTL", "74STD"), ("CMOS", "74HC_4V"), ("CMOS", "CMOS_5V")),  # The number tells which.
    "logic probe": (("Indicators", "PROBE"),),
    "hex display": (("Indicators", "HEX_DISPLAY"),),
}

# Common part numbers, so a netlist may use them without a model.
REAL_PARTS: dict[str, str] = {
    **dict.fromkeys(("2N3904", "2N4401", "2N2222", "2N2222A", "2N4124", "BC547BP", "BC337", "TIP31C"), "npn"),
    **dict.fromkeys(("2N3906", "2N4403", "2N2907A", "2N4126", "BC327", "TIP32C"), "pnp"),
    **dict.fromkeys(("2N7000", "2N7002", "BS170", "IRF510", "IRF540"), "nmos"),
    **dict.fromkeys(("IRF9510", "IRF9540"), "pmos"),
    **dict.fromkeys(("1N4148", "1N914", "1N4001", "1N4002", "1N4003", "1N4004", "1N4005", "1N4006", "1N4007"), "diode"),
    **dict.fromkeys(("1N4728A", "1N4729A", "1N4730A", "1N4731A", "1N4732A", "1N4733A", "1N4734A", "1N4735A",
                     "1N4736A", "1N4737A", "1N4738A", "1N4739A", "1N4740A", "1N4741A", "1N4742A"), "zener"),
}

# Multisim's netlist names the model of an op-amp, not the part. One part for each model.
OPAMP_MODELS: dict[str, str] = {
    "LM741/NS": "LM741CN", "MC1458_3": "UA741CP", "TL071": "TL071CP", "TL081/TI": "TL081CP", "LF441/MC": "TL061CP",
    "LF356/NS": "LF356N", "LF351_5": "LF351N", "LM318/NS": "LM318N", "OP07C_2": "OP07CP", "OP27_2": "OP27GP",
}
# How makers list the pins of an op-amp model.
OPAMP_ORDER = ("IN+", "IN-", "VS+", "VS-", "OUT")
