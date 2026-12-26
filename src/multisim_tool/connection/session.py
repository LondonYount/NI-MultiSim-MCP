# MultiSim MCP, developed by London Yount
# https://github.com/LondonYount/NI-MultiSim-MCP
# Copyright 2026 London Yount. SPDX-License-Identifier: Apache-2.0

"""Every call we make to Multisim's automation interface."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pythoncom
import pywintypes
from win32com.client import VARIANT, gencache

from .turns import PICTURE, turn

OPENS = {".ms14", ".ms13", ".ms12", ".ms11", ".ms10", ".ms9", ".ms8", ".xml", ".png"}
PICTURES = {".png": 0, ".jpg": 1, ".bmp": 2}
SWEEPS = {"decade": 0, "octave": 1, "linear": 2}
KINDS = {"all": 0, "voltage": 1, "current": 2, "power": 3, "digital": 4}
DATABASES = {"master": 0, "corporate": 1, "user": 2}
RAW = 0
STOPPED = 0
POLL_MS = 250


class Session:
    def __init__(self) -> None:
        self._app = gencache.EnsureDispatch("MultisimInterface.MultisimApp")
        self._app.LogFile = "none"
        self._app.Connect()
        self._open_circuit: Any = None

    def run(self, name: str, values: dict[str, Any]) -> Any:
        request: Callable[..., Any] | None = getattr(self, f"do_{name}", None)
        if request is None:
            raise ValueError(f"Unknown request '{name}'.")
        try:
            return request(**values)
        except pywintypes.com_error as error:
            raise RuntimeError(self._reason(error)) from error

    def quit(self) -> None:
        self._open_circuit = None
        self._app.Disconnect()

    @property
    def _circuit(self) -> Any:
        if self._open_circuit is None:
            raise RuntimeError("No circuit is open.")
        return self._open_circuit

    def _reason(self, error: pywintypes.com_error) -> str:
        for source in (self._open_circuit, self._app):
            try:
                if source is not None and (text := str(source.LastErrorMessage).strip()):
                    return text
            except pywintypes.com_error:
                continue  # Fall back to the error itself.
        return f"Multisim error: {error.strerror}"

    # Files

    def do_open(self, path: str) -> dict[str, Any]:
        file = Path(path).resolve()
        if file.suffix.lower() not in OPENS:
            raise ValueError(f"Multisim cannot open '{file.suffix}' files this way.")
        if not file.is_file():
            raise FileNotFoundError(f"File not found: {file}")
        self._open_circuit = None
        self._open_circuit = self._app.OpenFile(str(file))
        return self.do_about()

    def do_new(self) -> dict[str, Any]:
        self._open_circuit = None
        self._open_circuit = self._app.NewFile()
        return self.do_about()

    def do_about(self) -> dict[str, Any]:
        circuit = self._circuit
        return {
            "name": circuit.CircuitName,
            "file": circuit.FileName,
            "version": self._app.VersionInfo,
        }

    def do_save(self, path: str, overwrite: bool = False) -> str:
        return self._circuit.SaveAs(_target(path, {".ms14"}, overwrite))

    def do_picture(self, path: str, overwrite: bool = False) -> str:
        file = _target(path, set(PICTURES), overwrite)
        with turn(PICTURE):
            return self._circuit.GetCircuitImage(PICTURES[Path(file).suffix.lower()], file)

    def do_snippet(self, path: str, zoom: float = 100.0, overwrite: bool = False) -> str:
        with turn(PICTURE):
            return self._circuit.SaveDesignAsSnippet(_target(path, {".png"}, overwrite), zoom)

    # What is in the circuit

    def do_parts(self) -> list[str]:
        return _names(self._circuit.EnumComponents(0))

    def do_inputs(self) -> list[str]:
        return _names(self._circuit.EnumInputs(KINDS["all"]))

    def do_outputs(self, kind: str = "all") -> list[str]:
        return _names(self._circuit.EnumOutputs(_choice(kind, KINDS, "kind of output")))

    def do_variants(self) -> list[str]:
        return _names(self._circuit.EnumVariants())

    def do_parameters(self) -> list[str]:
        return _names(self._circuit.EnumCircuitParameters(0))

    def do_sections(self, part: str) -> list[str]:
        return list(self._circuit.EnumSections(part) or ())

    def do_replace(
        self, part: str, group: str, family: str, name: str,
        model: str = "", section: str = "", database: str = "master",
    ) -> str:
        """Swap a part for one from the user's database. Returns its name on the sheet."""
        if database not in DATABASES:
            raise ValueError(f"Unknown database '{database}'. Use one of: {', '.join(DATABASES)}.")
        return str(self._circuit.ReplaceComponent(part, section, DATABASES[database], group, family, name, model))

    def do_netlist_report(self) -> str:
        return self._circuit.ReportNetlist(False, 0)

    def do_parts_report(self, real_parts: bool) -> str:
        return self._circuit.ReportBOM(real_parts, 0)

    def do_get_value(self, part: str) -> float:
        return self._circuit.RLCValue(part)

    def do_set_value(self, part: str, value: float) -> None:
        self._circuit.SetRLCValue(part, float(value))

    # Simulation

    def do_dc(self, outputs: Sequence[str], seconds: float) -> dict[str, float]:
        self._circuit.DoDCOperatingPoint(_texts(outputs))
        found = self._collect(outputs, seconds)
        return {name: data[1][0] for name, data in found.items()}

    def do_ac(
        self,
        outputs: Sequence[str],
        start: float,
        stop: float,
        points: int,
        seconds: float,
        sweep: str = "decade",
    ) -> dict[str, list[list[float]]]:
        """Each output gives three rows: frequency, real part, imaginary part."""
        kind = _choice(sweep, SWEEPS, "sweep")
        self._circuit.DoACSweep(kind, int(points), start, stop, _texts(outputs))
        return self._collect(outputs, seconds)

    def do_transient(
        self, outputs: Sequence[str], duration: float, samples: int, seconds: float
    ) -> dict[str, list[list[float]]]:
        """Each output gives two rows: time, value."""
        for name in outputs:
            self._circuit.SetOutputRequest(name, RAW, samples / duration, int(samples), False)
        self._circuit.RunSimulation(duration, False)
        return {name: data[:2] for name, data in self._collect(outputs, seconds).items()}

    def do_commands(self, file: str, log: str, seconds: float) -> str:
        """Run a file of simulator commands. The open circuit is ignored."""
        if not Path(file).is_file():
            raise FileNotFoundError(f"File not found: {file}")
        self._circuit.DoCommandLine(file, log)
        limit = time.monotonic() + seconds
        while self._circuit.SimulationState != STOPPED:
            self._wait(limit, seconds)
        return Path(log).read_text(encoding="utf-8", errors="replace")

    def _collect(self, outputs: Sequence[str], seconds: float) -> dict[str, list[list[float]]]:
        """Wait for every output; report the ones that never arrive."""
        circuit, found = self._circuit, {}
        limit = time.monotonic() + seconds
        while True:
            stopped = circuit.SimulationState == STOPPED
            for name in outputs:
                if name not in found and circuit.OutputReady(name):
                    data, _ = circuit.GetOutputData(name)
                    found[name] = [list(row) for row in data]
            missing = [name for name in outputs if name not in found]
            if not missing:
                return found
            if stopped:
                reason = str(circuit.LastErrorMessage).strip()
                raise RuntimeError(f"No result for {', '.join(missing)}. {reason}".strip())
            self._wait(limit, seconds)

    def _wait(self, limit: float, seconds: float) -> None:
        if time.monotonic() > limit:
            self._circuit.StopSimulation()
            raise RuntimeError(f"The simulation did not finish within {seconds:g} s.")
        self._circuit.WaitForNextOutput(False, POLL_MS)


def _texts(values: Sequence[str]) -> VARIANT:
    """A list Multisim accepts: it wants texts, not a list of anything."""
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, list(values))


def _names(values: Any) -> list[str]:
    return [str(value) for value in values or ()]


def _choice(value: str, choices: dict[str, int], what: str) -> int:
    if value not in choices:
        raise ValueError(f"Unknown {what} '{value}'. Use one of: {', '.join(choices)}.")
    return choices[value]


def _target(path: str, kinds: set[str], overwrite: bool) -> str:
    file = Path(path).resolve()
    if file.suffix.lower() not in kinds:
        raise ValueError(f"'{file.name}' must end in {' or '.join(sorted(kinds))}.")
    if file.exists() and not overwrite:
        raise FileExistsError(f"{file} already exists.")
    file.parent.mkdir(parents=True, exist_ok=True)
    return str(file)
