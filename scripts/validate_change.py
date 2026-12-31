"""Show that a change to the solver or the physics does not make results depend on the mesh or the starting guess.

    uv run --locked python scripts/validate_change.py            # about 8 min
    uv run --locked python scripts/validate_change.py "second site" "mesh twice as fine"

Solves the example case in all recovery modes for each check and compares the payload with docs/baseline.json. Every
selected check runs, also after a failure. Exit code 1 when a payload differs by more than the tolerance or a case fails.
"""
import argparse
import json
import shlex
import sys
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lvtraj import config
from lvtraj.guess import GuessError
from lvtraj.ocp import SolveError
from lvtraj.problem import Mission

EXAMPLE_CASE = ROOT / "configs/generic_rtls.xml"
BASELINE = json.loads((ROOT / "docs/baseline.json").read_text())["cases"]
RECOVERY_MODES = ("expendable", "downrange", "rtls")
BASELINE_TOLERANCE_KG = 5.0
SENSITIVITY_TOLERANCE_KG = 3.0


def overrides_in_command(command):
    """The `--set PATH=VALUE` options of a recorded lvtraj command as {path: value}."""
    arguments = shlex.split(command)
    assignments = [value for option, value in pairwise(arguments) if option == "--set"]
    return dict(assignment.rsplit("=", 1) for assignment in assignments)


def solve_payload_kg(mode, overrides):
    case = config.load(EXAMPLE_CASE, overrides | {"recovery/mode": mode})
    return Mission(case, log=lambda message: None).solve().payload_kg


def recorded_payloads_kg(case):
    return {mode: BASELINE[case]["modes"][mode]["payload_kg"] for mode in RECOVERY_MODES}


def solved_payloads_kg(overrides):
    """{mode: payload, or the error when the case does not solve}."""
    payloads_kg = {}
    for mode in RECOVERY_MODES:
        try:
            payloads_kg[mode] = solve_payload_kg(mode, overrides)
        except (GuessError, SolveError) as error:
            payloads_kg[mode] = error
    return payloads_kg


def agrees(check, solved_kg, reference_kg, tolerance_kg):
    """Print one line per mode. True when all modes solve and are within the tolerance."""
    all_agree = True
    for mode, payload in solved_kg.items():
        if isinstance(payload, Exception):
            line, within_tolerance = f"FAILED: {payload}", False
        else:
            difference_kg = payload - reference_kg[mode]
            within_tolerance = abs(difference_kg) <= tolerance_kg
            verdict = "ok" if within_tolerance else f"ABOVE {tolerance_kg:g} kg"
            line = f"{payload:10.1f} kg {difference_kg:+7.1f} kg  {verdict}"
        print(f"{check:<22}{mode:<12}{line}", flush=True)
        all_agree &= within_tolerance
    return all_agree


def main(argv=None):
    sensitivity_checks = {"mesh twice as fine": {"numerics/mesh_scale": 2},
                          "first guess 30 deg": {"numerics/guess_meco_fpa_deg": 30},
                          "first guess 50 deg": {"numerics/guess_meco_fpa_deg": 50}}
    names = ["example", "second site", *sensitivity_checks]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("checks", nargs="*", metavar="check", help=f"any of: {', '.join(names)}; default: all")
    selected = parser.parse_args(argv).checks or names
    unknown = [check for check in selected if check not in names]
    if unknown:
        parser.error(f"unknown check {', '.join(unknown)}; choose from: {', '.join(names)}")

    results: list[bool] = []
    example_kg: dict[str, float | Exception] = {}
    if "example" in selected or set(selected) & set(sensitivity_checks):
        example_kg = solved_payloads_kg({})
        results.append(agrees("example", example_kg, recorded_payloads_kg("example"), BASELINE_TOLERANCE_KG))
    if "second site" in selected:
        solved_kg = solved_payloads_kg(overrides_in_command(BASELINE["second_site"]["command"]))
        results.append(agrees("second site", solved_kg, recorded_payloads_kg("second_site"), BASELINE_TOLERANCE_KG))
    for check, overrides in sensitivity_checks.items():
        if check not in selected:
            continue
        if any(isinstance(payload, Exception) for payload in example_kg.values()):
            print(f"{check:<22}NOT RUN: the example does not solve", flush=True)
            results.append(False)
            continue
        results.append(agrees(check, solved_payloads_kg(overrides), example_kg, SENSITIVITY_TOLERANCE_KG))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
