"""Saving a solution and loading it again without solving.

A result folder holds the complete solution in two files:

- `case.xml`: the case as it was solved, with all overrides applied.
- `solution.npz`: a NumPy archive without pickled objects. For every phase it has the arrays `<phase>/s` (fraction of the
  phase, nodes and midpoints alternating), `/T` (duration in s), `/r` (m) and `/v` (m/s) in East-North-Up axes at the pad,
  `/m` (kg), `/b` (body axis) and `/th` (throttle). `metadata` is JSON text with the format version, the order of the
  phases, payload, solver statistics, peaks and provenance.
"""
import json
import zipfile
from dataclasses import fields, replace
from pathlib import Path

import numpy as np

from . import config
from .ocp import PhaseData
from .problem import Mission, Result

FORMAT_VERSION = 1
CASE_FILE = "case.xml"
SOLUTION_FILE = "solution.npz"
ARRAYS = tuple(field.name for field in fields(PhaseData))


class SolutionFileError(ValueError):
    pass


def save(result: Result, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    metadata = {"format_version": FORMAT_VERSION, "phases": list(result.phases), "payload_kg": result.payload_kg,
                "stats": result.stats, "peaks": result.peaks, "provenance": result.provenance}
    arrays = {f"{name}/{array}": getattr(phase, array) for name, phase in result.phases.items() for array in ARRAYS}
    (folder / CASE_FILE).write_text(result.cfg.source_xml, encoding="utf-8")
    np.savez_compressed(folder / SOLUTION_FILE, metadata=json.dumps(metadata), **arrays)


def load(folder) -> Result:
    """The Result that was saved in a result folder."""
    folder = Path(folder)
    for file in (CASE_FILE, SOLUTION_FILE):
        if not (folder / file).is_file():
            raise SolutionFileError(f"{folder} holds no saved solution: {file} is missing")
    try:
        with np.load(folder / SOLUTION_FILE, allow_pickle=False) as archive:
            metadata = json.loads(str(archive["metadata"]))
            if metadata["format_version"] != FORMAT_VERSION:
                raise SolutionFileError(f"{folder / SOLUTION_FILE} has format version {metadata['format_version']}, "
                                        f"this lvtraj reads version {FORMAT_VERSION}")
            phases = {name: PhaseData(*(archive[f"{name}/{array}"] for array in ARRAYS)) for name in metadata["phases"]}
    except SolutionFileError:
        raise
    except (KeyError, ValueError, zipfile.BadZipFile) as error:
        raise SolutionFileError(f"{folder / SOLUTION_FILE} is damaged: {error}") from error
    phases = {name: replace(phase, T=float(phase.T)) for name, phase in phases.items()}
    case = config.load(folder / CASE_FILE)
    mission = Mission(case)
    if list(phases) != mission.phase_names:
        raise SolutionFileError(f"{folder}: the phases of {SOLUTION_FILE} do not fit {CASE_FILE}")
    mission.mesh = {name: np.diff(phase.s[::2]) for name, phase in phases.items()}
    return Result(case, phases, metadata["payload_kg"], metadata["stats"], mission, metadata["peaks"],
                  metadata["provenance"])
