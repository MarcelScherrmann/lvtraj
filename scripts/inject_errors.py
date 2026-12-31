"""Check that the tests notice deliberate physics errors.

Each error is applied to a temporary copy of the repository. The fast tests run first, and the tests of whole solutions
only if the fast ones did not notice the error. An error counts as caught only if a test other than the baseline
comparison fails, because the baseline says that a result changed, not that it is wrong. When a case no longer solves,
the solution tests fail without having checked anything; the error then counts as caught only if another test fails too,
or if lvtraj itself rejected the solution because its second dynamics disagree or exceed a limit.
Exit code 1 when an error is not caught, when the tests do not finish in time, or when the unchanged code fails.

    uv run --locked python scripts/inject_errors.py                    # all errors
    uv run --locked python scripts/inject_errors.py --only inclination # names containing this text
    uv run --locked python scripts/inject_errors.py --part 1/6         # the first of six equal parts, as in CI
    uv run --locked python scripts/inject_errors.py --list

CI runs it weekly and for pull requests that change physics, solver or tests. Add an entry below with every new physics
test: an error that this test catches.
"""
import argparse
import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE_TEST = "test_payload_matches_baseline"
UNSOLVED = "case does not solve|SolveError|GuessError"
REJECTED_BY_THE_TOOL = r"after \d+ refinements: mesh error"
OWN_CHECK = "the check with the second dynamics in Mission.solve"
FAST_TESTS = (("tests/test_ocp.py", "tests/test_physics_properties.py", "tests/test_lvtraj.py"),
              ("-k", "not price and not infeasible and not injected"))
SOLUTION_TESTS = (("tests/test_solution.py",), ())
TIME_LIMIT_S = 25 * 60


class TestsDidNotRun(Exception):
    pass


# name: (file in lvtraj/, original text, replacement). The original text must occur exactly once.
ERRORS = {
    "fixed stage 2 mass scale": ("problem.py", "self.scale_s2 = self.s2_wet", "self.scale_s2 = 1e4"),
    "fixed payload scale": ("problem.py", "self.scale_payload = 0.1 * self.s2_wet", "self.scale_payload = 1e4"),
    "one constraint not scaled": ("problem.py", "mass(a, -1) - mass(b, 0), scale=self.scale_s1)",
                                  "mass(a, -1) - mass(b, 0), scale=1e4)"),
    "Hermite coefficient 1/7": ("ocp.py", "h / 8 * (f0 - f1)", "h / 7 * (f0 - f1)"),
    "Simpson midpoint weight 3.9": ("ocp.py", "(f0 + 4 * fm + f1)", "(f0 + 3.9 * fm + f1)"),
    "limit value halved": ("ocp.py", "price.get(lid, 0.0) + float(", "price.get(lid, 0.0) + 0.5 * float("),
    "heat flux constant / 10": ("models.py", "SUTTON_GRAVES = 1.7415e-4", "SUTTON_GRAVES = 1.7415e-5"),
    "heat flux with V^2.5": ("ocp.py", '["V"] ** 3 / val', '["V"] ** 2.5 / val'),
    "limits not checked between points": ("problem.py", "worst <= tol and worst_excess <= excess_tol", "worst <= tol"),
    "angle of attack not checked between points": ("problem.py", 'peak["alpha_deg"] / alpha_max_deg - 1', "0"),
    "throttle not linear": ("ocp.py", "th[1::2] - 0.5 * (th[:-1:2] + th[2::2]))", "0 * th[1::2])"),
    "peaks only at mesh points": ("verify.py", "np.linspace(0, 1, 21)", "np.linspace(0, 1, 2)"),
    "heat flux column wrong": ("report.py", 'at["heat_flux_W_m2"]', '0.1 * at["heat_flux_W_m2"]'),
    "heat flux wrong in report": ("verify.py", "heat_k * np.sqrt(rho)", "0.1 * heat_k * np.sqrt(rho)"),
    "inclination fixed at 60 deg": ("problem.py", "np.cos(np.radians(c.orbit.inclination_deg))",
                                    "np.cos(np.radians(60.0))"),
    "perigee speed 2 % low": ("problem.py", "vp = np.sqrt(M.MU", "vp = 0.98 * np.sqrt(M.MU"),
    "attitude rate not limited": ("ocp.py", "if p.rate_max:", "if False:"),
    "attitude rate limits the chord": ("ocp.py", "self.con(p.name + \":rate\", angle ** 2", "self.con(p.name + \":rate\", diff"),
    "angle of attack not limited": ("ocp.py", "if p.alpha_max_deg is not None:", "if False:"),
    "stage 2 residual ignored": ("problem.py", "c.stage2.dry_mass_kg + c.stage2.residual_kg + pay",
                                 "c.stage2.dry_mass_kg + pay"),
    "stage 1 residual ignored": ("problem.py", "self.s1_dry + s1.residual_kg", "self.s1_dry"),
    "fairing not dropped": ("problem.py", "mass(\"s2_burn1\", -1) + c.stage2.fairing_mass_kg", "mass(\"s2_burn1\", -1)"),
    "fairing heat flux not limited": ("problem.py", "c.ascent.fairing_heat_flux_W_m2,\n                  -np.inf, 1)",
                                      "c.ascent.fairing_heat_flux_W_m2,\n                  -np.inf, np.inf)"),
    "apogee ignored": ("problem.py", "vp = np.sqrt(M.MU * (2 / rp - 2 / (rp + ra)))", "vp = np.sqrt(M.MU / rp)"),
    "5 kg gained at return links": ("problem.py", "mass(a, -1) - mass(b, 0), scale", "mass(a, -1) - mass(b, 0) + 5, scale"),
    "descent aero table in ascent": ("problem.py", "s1.engine_count, s1.aero_ascent", "s1.engine_count, s1.aero_descent"),
    "longitude sign in report": ("report.py", "t + s * d.T, la, lo, h,", "t + s * d.T, la, -lo, h,"),
    "report shows the smallest peak": ("report.py", "n = max(peak, key=", "n = min(peak, key="),
    "wrong ratio of specific heats": ("models.py", "GAMMA = 287.05287, 1.4", "GAMMA = 287.05287, 1.2"),
    "J2 halved in both versions": ("models.py", "J2 = 1.08262982e-3", "J2 = 0.54131491e-3"),
    "G0 wrong in both versions": ("models.py", "G0 = 9.80665", "G0 = 10.0"),
    "J2 sign, NLP only": ("models.py", "j = 1.5 * J2", "j = -1.5 * J2"),
    "rotation reversed in the south": ("models.py", "self.w = OMEGA * self.k", "self.w = OMEGA * self.k * np.sign(la)"),
    "no Coriolis, NLP only": ("models.py", "fict = -2 * ca.cross(w, v)", "fict = 0 * ca.cross(w, v)"),
    "Earth rotation halved": ("models.py", "OMEGA = 7.292115e-5", "OMEGA = 3.6460575e-5"),
    "US76 lapse rate": ("models.py", "-6.5, 0, 1, 2.8", "-6.5, 0, 1, 3.4"),
    "wrong density at 110 km": ("models.py", "(110, 9.708e-8)", "(110, 1.05e-7)"),
    "axial force 2 % high, NLP only": ("models.py", "CA = drag_factor *", "CA = 1.02 * drag_factor *"),
    "drag factor ignored": ("problem.py", "s1.aero_descent, b.drag_factor", "s1.aero_descent, 1.0"),
    "sensed acceleration without drag": ("models.py", "thrust / m + ca.dot(Fa, b) / m, h]", "thrust / m, h]"),
    "landing tilt not limited": ("problem.py", "np.cos(np.radians(c.recovery.max_landing_tilt_deg))", "-1.0"),
    "touchdown speed x 5": ("problem.py", "+ c.recovery.touchdown_speed_m_s * u", "+ 5 * c.recovery.touchdown_speed_m_s * u"),
    "landing 1 km off the pad": ("problem.py", "rf - self.pad, scale", "rf - self.pad - 500, scale"),
}


def pytest_output(folder, files, options):
    """Output of the given test files in a copy of the repository. Raises TestsDidNotRun when they did not finish."""
    command = [sys.executable, "-m", "pytest", "-q", "--tb=line", "-rfE", "-p", "no:cacheprovider", *files, *options]
    try:
        result = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=TIME_LIMIT_S,
                                env=dict(os.environ, OMP_NUM_THREADS="1", COLUMNS="400"))
    except subprocess.TimeoutExpired:
        raise TestsDidNotRun(f"tests not finished after {TIME_LIMIT_S / 60:.0f} min") from None
    if result.returncode not in (0, 1):
        raise TestsDidNotRun((result.stdout + result.stderr).strip().splitlines()[-1])
    return result.stdout


def run(name):
    """(name, names of the failed tests, remark) for one error, or for the unchanged code when the name is None."""
    with tempfile.TemporaryDirectory(prefix="lvtraj_inject_") as folder:
        for copied in ("lvtraj", "tests", "configs", "docs", "scripts"):
            shutil.copytree(ROOT / copied, Path(folder) / copied, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "pyproject.toml", folder)
        if name:
            file, old, new = ERRORS[name]
            path = Path(folder) / "lvtraj" / file
            code = path.read_text()
            if code.count(old) != 1:
                return name, None, f"original text occurs {code.count(old)} times in {file}: update this script"
            path.write_text(code.replace(old, new))
        failed, remark = set(), ""
        for files, options in (FAST_TESTS, SOLUTION_TESTS):
            try:
                output = pytest_output(folder, files, options)
            except TestsDidNotRun as problem:
                return name, None, str(problem)
            if re.search(REJECTED_BY_THE_TOOL, output):
                failed.add(OWN_CHECK)
            elif re.search(UNSOLVED, output):
                remark = "the case does not solve; "
            failed |= {test for test, reason in re.findall(r"^(?:FAILED|ERROR) \S+::(\w+)\S*(.*)$", output, re.M)
                       if not re.search(UNSOLVED, reason)}
            if name and failed - {BASELINE_TEST}:
                break
    return name, sorted(failed), remark


def selected(names, part):
    """Every n-th name, starting at the i-th, for the part "i/n"."""
    index, count = (int(number) for number in part.split("/"))
    if not 1 <= index <= count:
        raise ValueError(f"part {part} does not exist")
    return names[index - 1::count]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="run only errors whose name contains this text")
    ap.add_argument("--part", default="1/1", metavar="I/N", help="run only the I-th of N equal parts")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    names = selected([n for n in ERRORS if a.only in n], a.part)
    if a.list:
        print("\n".join(names))
        return 0
    if not names:
        sys.exit(f"no error matches '{a.only}'")
    missed = []
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for name, failed, problem in pool.map(run, [None] + names):
            if failed is None:
                result, ok = f"NOT RUN: {problem}", False
            elif name is None:
                result, ok = ("tests pass", True) if not failed else (f"FAILS: {', '.join(failed)}", False)
            else:
                real = [t for t in failed if t != BASELINE_TEST]
                ok = bool(real)
                n = f"{len(real)} tests, e.g. " if len(real) > 4 else ""
                result = f"{problem}caught by {n}{', '.join(real[:4])}" if ok else (
                    f"{problem}NOT CAUGHT" + (", only the baseline changed" if failed else ""))
            print(f"{name or '(unchanged code)':<34}{result}", flush=True)
            if not ok:
                missed.append(name or "(unchanged code)")
    print(f"\n{len(names) + 1 - len(missed)} of {len(names) + 1} as expected")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
