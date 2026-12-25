# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Write the gain of a circuit as a formula in s, from its poles and zeros.

The determinant of the network is a polynomial in s with the poles as roots. Times the gain it has the zeros as roots.
Both are searched directly, because the coefficients of such polynomials lose too many digits.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ..design.sums import engineering
from ..draw.request import Wanted
from .network import Device, Network
from .stages import View

MOST_REACTIVE = 8  # Beyond that nobody reads the formula.
SLOWEST, FASTEST = 1e-3, 1e10  # rad/s. Outside lie leaks and the resistance of ideal sources.
SAME = 1e-4  # A pole and a zero this close cancel.
AGREES = 0.02
FAR_OFF = 0.1  # From Multisim's gain. Then no formula is better than this one.
FLAT = 1e-3
TURN = 2 * math.pi
_SIMPLE = {"resistor", "capacitor", "polarized capacitor", "inductor"}


def transfer(view: View) -> dict[str, Any] | None:
    """None when there is no signal path, nothing that depends on frequency, or no trustworthy formula."""
    path = view.path
    reactive = [part for part in view.parts.values() if part.kind in ("capacitor", "polarized capacitor", "inductor")]
    parts, devices = list(view.parts.values()), view.network.devices
    if not path or path.source not in view.parts or not 0 < len(reactive) <= MOST_REACTIVE or not all(_is_known(part, devices) for part in parts):
        return None
    coils = sum(part.kind == "inductor" for part in reactive)

    def at(s: complex) -> tuple[complex, complex, float]:
        """Gain, and determinant as a number times e to a power."""
        volts, head, power = Network(parts, devices, s / (2j * math.pi)).solved(path.source)
        drive = volts.get(path.start) or 1
        return volts.get(path.end, 0) / drive, head * s**coils * drive, power

    base = at(1e3 + 1e3j)[2]
    poles = _roots(lambda s: _scaled(*at(s)[1:], base), len(reactive))
    zeros = _roots(lambda s: (found := at(s))[0] * _scaled(*found[1:], base), len(reactive))
    poles, zeros = _without_pairs(poles, zeros)
    constant = _constant(lambda s: at(s)[0], poles, zeros)
    if constant is None:
        return None
    hertz = view.hertz
    now = _value(2j * math.pi * hertz, constant, poles, zeros)
    seen = view.measured.get("v_per_v")
    if seen and abs(abs(now) / seen - 1) > FAR_OFF:  # Something matters that the formula leaves out.
        return None
    shown = {
        "of": f"V({path.end})/V({path.start})", "formula": _formula(constant, poles, zeros),
        "poles": [_root_text(root) for root in _one_of_pair(poles)], "zeros": [_root_text(root) for root in _one_of_pair(zeros)],
        "at_this_frequency": f"{engineering(hertz, 'Hz')}: size {abs(now):.4g}, angle {math.degrees(cmath.phase(now)):.1f} deg",
        "note": "Small signals only. Op-amps are ideal, and the capacitances inside transistors are left out, so the upper cutoff of an amplifier is not in it."
        if devices or any(part.kind.startswith("op-amp") for part in parts) else "",
    }
    if any(pole.real > SLOWEST for pole in poles):
        shown["unstable"] = "A pole has a positive real part: the circuit oscillates or runs to a rail."
    return {key: value for key, value in shown.items() if value}


def _is_known(part: Wanted, devices: Mapping[str, Device]) -> bool:
    """The network leaves out what it does not know, and a formula without that part would be wrong."""
    is_source = part.kind.endswith(("voltage", "current")) and "controlled" not in part.kind and len(part.nets) == 2
    return part.kind in _SIMPLE or is_source or part.name in devices or part.kind == "op-amp"


def _scaled(head: complex, power: float, base: float) -> complex:
    return head * math.exp(min(max(power - base, -600), 600))


def _roots(function: Callable[[complex], complex], most: int) -> list[complex]:
    """Muller's method. Roots already found are divided out, and complex ones come in pairs."""
    found: list[complex] = []

    def rest(s: complex) -> complex:
        value = function(s)
        for root in found:
            value /= (s - root) / (abs(root) + 1) or 1e-300
        return value

    while len(found) < most and not _is_flat(rest):
        root = next((root for start in range(0, 11) if (root := _muller(rest, 10.0**start)) is not None), None)
        if root is None:
            break
        if abs(root) < SLOWEST:
            found.append(0j)  # Its rounding noise would look like a complex pair.
        elif abs(root.imag) < 1e-6 * abs(root):
            found.append(complex(root.real, 0))
        else:
            found += [root, root.conjugate()]
    return [root for root in found if abs(root) < FASTEST]


def _is_flat(function: Callable[[complex], complex]) -> bool:
    """All roots are divided out: what is left is a constant, and its rounding noise has no meaning."""
    seen = [function(size * (1 + 1j)) for size in (1e1, 1e3, 1e5, 1e7)]
    return all(abs(value - seen[1]) <= FLAT * abs(seen[1]) for value in seen)


def _muller(function: Callable[[complex], complex], size: float) -> complex | None:
    a, b, c = complex(-size, 0.1 * size), complex(-1.3 * size, 0.2 * size), complex(-0.8 * size, -0.1 * size)
    fa, fb, fc = function(a), function(b), function(c)
    for _ in range(80):
        if fc == 0:
            return c
        first, second = _slope(a, b, fa, fb), _slope(b, c, fb, fc)
        if first is None or second is None or c == a:
            return None
        bend = (second - first) / (c - a)
        lean = second + bend * (c - b)
        turn = cmath.sqrt(lean * lean - 4 * fc * bend)
        below = lean + turn if abs(lean + turn) > abs(lean - turn) else lean - turn
        if below == 0:
            return None
        step = -2 * fc / below
        a, b, c, fa, fb = b, c, c + step, fb, fc
        if not cmath.isfinite(c) or abs(c) > 1e14:
            return None
        fc = function(c)
        if abs(step) < 1e-10 * (abs(c) + 1e-6):
            return c
    return None


def _slope(a: complex, b: complex, fa: complex, fb: complex) -> complex | None:
    return (fb - fa) / (b - a) if a != b else None


def _without_pairs(poles: Sequence[complex], zeros: Sequence[complex]) -> tuple[list[complex], list[complex]]:
    left, kept = list(poles), []
    for zero in zeros:
        twin = next((pole for pole in left if abs(pole - zero) <= SAME * max(abs(pole), abs(zero), SLOWEST)), None)
        if twin is None:
            kept.append(zero)
        else:
            left.remove(twin)
    return left, kept


def _value(s: complex, constant: float, poles: Sequence[complex], zeros: Sequence[complex]) -> complex:
    value = complex(constant)
    for zero in zeros:
        value *= 1 - s / zero if zero else s
    for pole in poles:
        value /= 1 - s / pole if pole else s
    return value


def _constant(gain: Callable[[complex], complex], poles: Sequence[complex], zeros: Sequence[complex]) -> float | None:
    """The factor in front, if the formula agrees with the network at all frequencies that matter."""
    corners = [abs(root) for root in (*poles, *zeros) if root] or [1e3]
    low, high = math.log10(min(corners)) - 1, math.log10(max(corners)) + 1
    places = [10 ** (low + (high - low) * i / 24) * 1j for i in range(25)]
    real, shape = [gain(s) for s in places], [_value(s, 1.0, poles, zeros) for s in places]
    if not any(real):
        return None
    top = max(range(25), key=lambda i: abs(real[i]))
    factor = real[top] / shape[top]
    if abs(factor.imag) > AGREES * abs(factor):
        return None
    loud = [i for i in range(25) if abs(real[i]) > 1e-6 * abs(real[top])]
    return factor.real if all(abs(factor.real * shape[i] - real[i]) <= AGREES * abs(real[i]) for i in loud) else None


def _one_of_pair(roots: Sequence[complex]) -> list[complex]:
    return sorted((root for root in roots if root.imag >= 0), key=abs)


def _root_text(root: complex) -> str:
    if not root:
        return "at 0"
    if not root.imag:
        return f"{engineering(abs(root) / TURN, 'Hz')} ({'-' if root.real < 0 else '+'}{engineering(abs(root), 'rad/s')})"
    return f"pair at {engineering(abs(root) / TURN, 'Hz')}, Q = {abs(root) / (2 * abs(root.real)):.3g}" if root.real else f"pair at {engineering(abs(root) / TURN, 'Hz')} on the axis"


def _formula(constant: float, poles: Sequence[complex], zeros: Sequence[complex]) -> str:
    above, below = _factors(zeros), _factors(poles)
    top = " * ".join([f"{constant:.4g}", *above])
    return f"H(s) = {top}" + (f" / ({' * '.join(below)})" if len(below) > 1 else f" / {below[0]}" if below else "")


def _factors(roots: Sequence[complex]) -> list[str]:
    """One factor for each corner, as 1 + s/w. A complex pair becomes one factor of second order."""
    found = []
    for root in _one_of_pair(roots):
        if not root:
            found.append("s")
        elif not root.imag:
            found.append(f"(1 {'+' if root.real < 0 else '-'} s/{abs(root):.4g})")
        else:
            middle = -2 * root.real / abs(root) ** 2
            found.append(f"(1 {'+' if middle >= 0 else '-'} {abs(middle):.4g}*s + s^2/{abs(root) ** 2:.4g})")
    return found
