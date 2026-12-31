"""Run the checks that a pull request must pass. CI runs the same script, one check per job.

    uv run --locked python scripts/check.py                # all checks, about 5 min
    uv run --locked python scripts/check.py lint test      # selected checks

Every selected check runs, also after a failure. Exit code 1 when any check fails.
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = "results/check"
CHECKS = {
    "lint": [["-m", "ruff", "check", "."], ["scripts/code_rules.py"], ["-m", "mypy"]],
    "test": [["-m", "pytest", "--durations=5"]],
    "baseline": [["-m", "lvtraj", "compare", "configs/generic_rtls.xml", "--out", RESULTS],
                 ["scripts/diff_results.py", RESULTS]],
}


def passes(check):
    """True when every command of the check exits with 0. Stops at the first one that does not."""
    for arguments in CHECKS[check]:
        print(f"\n[{check}] python {' '.join(arguments)}", flush=True)
        if subprocess.run([sys.executable, *arguments], cwd=ROOT).returncode != 0:
            return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("checks", nargs="*", metavar="check", help=f"any of: {', '.join(CHECKS)}; default: all")
    selected = parser.parse_args(argv).checks or list(CHECKS)
    unknown = [check for check in selected if check not in CHECKS]
    if unknown:
        parser.error(f"unknown check {', '.join(unknown)}; choose from {', '.join(CHECKS)}")
    failed = [check for check in selected if not passes(check)]
    print(f"\nFAILED: {', '.join(failed)}" if failed else f"\npassed: {', '.join(selected)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
