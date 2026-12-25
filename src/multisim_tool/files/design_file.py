# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Turn a `.ms14` into XML and back into something Multisim can open."""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from .expand import expand

MARK = b"MSMCompressedElectronicsWorkbenchXML"
TOTAL = struct.Struct("<Q")
LARGEST = 300_000_000  # Bytes. The largest designs need a tenth of this.
BLOCK = struct.Struct("<II")

_VALUE = re.compile(r'="[^"]*[\n\r\t][^"]*"')
_PROTECT = str.maketrans({"\n": "&#10;", "\r": "&#13;", "\t": "&#9;"})
_RESTORE = {"&#10;": "\n", "&#13;": "\r", "&#09;": "\t", "&#9;": "\t"}


class DesignFileError(ValueError):
    """The file is damaged or is not a Multisim design."""


def read_xml(path: str | Path) -> bytes:
    """Return the XML inside a compressed design file, exactly as stored."""
    data = Path(path).read_bytes()
    name = Path(path).name
    if not data.startswith(MARK):
        raise DesignFileError(f"{name} is not a compressed Multisim design.")
    try:
        (total,) = TOTAL.unpack_from(data, len(MARK))
        if total > LARGEST:
            raise ValueError(f"it claims to hold {total / 1e6:.0f} MB")
        position, blocks = len(MARK) + TOTAL.size, []
        while sum(map(len, blocks)) < total:
            size, packed = BLOCK.unpack_from(data, position)
            position += BLOCK.size
            block = expand(data[position : position + packed], size)
            if len(block) != size:
                raise ValueError("a block has the wrong length")
            blocks.append(block)
            position += packed
        xml = b"".join(blocks)
        if len(xml) != total:
            raise ValueError("the design has the wrong length")
    except (ValueError, struct.error) as error:
        raise DesignFileError(f"{name} is damaged: {error}.") from error
    return xml


def read_design(path: str | Path) -> ET.Element:
    """Return the design in a `.ms14` or `.xml` file as an XML tree."""
    file = Path(path)
    raw = file.read_bytes() if file.suffix.lower() == ".xml" else read_xml(file)
    text = raw.decode("utf-8-sig").replace("\0", "")
    text = _VALUE.sub(lambda value: value[0].translate(_PROTECT), text)
    try:
        return ET.fromstring(text)
    except ET.ParseError as error:
        raise DesignFileError(f"{file.name} does not contain valid XML: {error}.") from error


def write_xml(design: ET.Element, path: str | Path) -> Path:
    """Write XML that Multisim opens. Ask Multisim to save it as `.ms14`."""
    text = ET.tostring(design, encoding="unicode")
    for code, character in _RESTORE.items():
        text = text.replace(code, character)
    file = Path(path)
    file.write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n{text}', "utf-8", newline="")
    return file
