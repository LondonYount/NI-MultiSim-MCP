# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Expand data compressed in the PKWARE DCL format, which `.ms14` files use."""

from __future__ import annotations

# Code length of every symbol, one hex digit each. Fixed by the format.
LETTER_LENGTHS = (
    "bcccccccc87cc7ccccccccccccdccccc4a8caca87789767876777787788cb79b"
    "c676657886b967667b66679899b8b9c8c566656665b756556a55558788abbccc"
    "ddddddddddddddddddddddddddddddddddddddddddddddddcccccccccccccccc"
    "ccccccccccccccccccccccccccccccccdcdddcdddcddddcdddcccddddddddddd"
)
COPY_LENGTHS = "2333444555566677"
DISTANCE_LENGTHS = "2445555666666666666666777777777777777777777777778888888888888888"

COPY_START = (3, 2, 4, 5, 6, 7, 8, 9, 10, 12, 16, 24, 40, 72, 136, 264)
COPY_EXTRA_BITS = (0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8)
END_MARK = 519
SHORT_COPY = 2  # Copies of two bytes store their distance in fewer bits.
WINDOW_BITS = (4, 5, 6)


def _table(lengths: str) -> tuple[list[tuple[int, int]], int]:
    """Map the next bits of the stream straight to (symbol, bits used)."""
    sizes = [int(digit, 16) for digit in lengths]
    width = max(sizes)
    table = [(0, 0)] * (1 << width)
    code = previous = 0
    for size, symbol in sorted((size, symbol) for symbol, size in enumerate(sizes)):
        code <<= size - previous
        previous = size
        # Codes are stored inverted, highest bit first.
        first = int(format(code ^ ((1 << size) - 1), f"0{size}b")[::-1], 2)
        for index in range(first, 1 << width, 1 << size):
            table[index] = (symbol, size)
        code += 1
    return table, (1 << width) - 1


LETTERS, LETTER_MASK = _table(LETTER_LENGTHS)
COPIES, COPY_MASK = _table(COPY_LENGTHS)
DISTANCES, DISTANCE_MASK = _table(DISTANCE_LENGTHS)


def expand(data: bytes, most: int = 1 << 30) -> bytes:
    """Return the original bytes, at most `most`. Raises ValueError if the data is damaged."""
    if len(data) < 2 or data[0] > 1 or data[1] not in WINDOW_BITS:
        raise ValueError("not PKWARE DCL data")
    coded_letters, window_bits = data[0] == 1, data[1]
    out = bytearray()
    bits = held = 0  # `bits` holds the next `held` bits of the stream.
    position, total = 2, len(data)
    while True:
        # One step needs at most 1 + 7 + 8 + 8 + 6 = 30 bits.
        if held < 32:
            chunk = data[position : position + 8]
            bits |= int.from_bytes(chunk, "little") << held
            position += 8
            held += 64  # Past the end these are zeros; checked below.
        if not bits & 1:
            if coded_letters:
                symbol, size = LETTERS[bits >> 1 & LETTER_MASK]
            else:
                symbol, size = bits >> 1 & 0xFF, 8
            out.append(symbol)
            bits >>= size + 1
            held -= size + 1
        else:
            symbol, size = COPIES[bits >> 1 & COPY_MASK]
            extra = COPY_EXTRA_BITS[symbol]
            bits >>= size + 1
            length = COPY_START[symbol] + (bits & (1 << extra) - 1)
            bits >>= extra
            held -= size + 1 + extra
            if length == END_MARK:
                if position * 8 - held > total * 8:
                    raise ValueError("the compressed data ends too early")
                return bytes(out)
            symbol, size = DISTANCES[bits & DISTANCE_MASK]
            low = SHORT_COPY if length == SHORT_COPY else window_bits
            bits >>= size
            distance = (symbol << low | bits & (1 << low) - 1) + 1
            bits >>= low
            held -= size + low
            start = len(out) - distance
            if start < 0:
                raise ValueError("a copy starts before the data")
            if distance >= length:
                out += out[start : start + length]
            else:  # The copy overlaps itself: repeat the pattern.
                pattern = out[start:]
                out += (pattern * (length // distance + 1))[:length]
        if len(out) > most:
            raise ValueError("a block is longer than it says")
        if position - held // 8 > total + 8:
            raise ValueError("the compressed data ends too early")
