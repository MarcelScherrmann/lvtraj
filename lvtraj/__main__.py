"""Command line: python -m lvtraj {solve,compare,sweep} case.xml ..."""
import argparse
import csv
import sys
from pathlib import Path
from . import config, report, solution
from .config import ConfigError
from .guess import GuessError
from .ocp import SolveError
from .problem import Mission
from .solution import SolutionFileError


def _solve(case, warm):
    if warm and warm.cfg.recovery.mode != case.recovery.mode:
        raise ConfigError(f"the saved solution is for recovery mode {warm.cfg.recovery.mode}, the case for "
                          f"{case.recovery.mode}")
    return Mission(case).solve(warm=warm)


def _write(result, folder):
    solution.save(result, folder)
    return report.write(result, folder)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="lvtraj")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n, h in (("solve", "optimise one case"), ("compare", "expendable vs downrange vs rtls"),
                 ("sweep", "vary one input, warm-starting each point")):
        p = sub.add_parser(n, help=h)
        p.add_argument("case")
        p.add_argument("--out", default="results")
        if n != "compare":
            p.add_argument("--warm", metavar="FOLDER", help="start from the solution saved in this result folder")
        p.add_argument("--set", action="append", default=[], metavar="PATH=VALUE",
                       help="override an input, e.g. stage1/dry_mass_kg=26000 or "
                            "\"path_constraints/limit[@id='ascent_q']=30000\"")
    p.add_argument("--param", required=True, help="element path, e.g. stage1/dry_mass_kg")
    p.add_argument("--values", required=True, nargs="+", type=float)
    p = sub.add_parser("report", help="write the reports of a saved solution again, without solving")
    p.add_argument("folder", help="result folder of an earlier solve")
    a = ap.parse_args(argv)
    if a.cmd != "report" and any("=" not in s for s in a.set):
        ap.error("--set needs PATH=VALUE")
    try:
        if a.cmd == "report":
            print(report.text(report.write(solution.load(a.folder), a.folder)))
            return
        ov, out = dict(s.rsplit("=", 1) for s in a.set), Path(a.out)
        warm = solution.load(a.warm) if a.cmd != "compare" and a.warm else None
        if a.cmd == "solve":
            print(report.text(_write(_solve(config.load(a.case, ov), warm), out)))
        elif a.cmd == "compare":
            cfg, rows = config.load(a.case, ov), []
            for m in ("expendable", "downrange", "rtls"):
                rows.append(_write(Mission(config.with_mode(cfg, m)).solve(), out / m))
                print(report.text(rows[-1]))
            report.plot_compare(rows, out / "compare.png", cfg.name)
        else:
            res, pay = warm, []
            for v in a.values:
                cfg = config.load(a.case, ov | {a.param: v})
                res = _solve(cfg, res)
                solution.save(res, out / f"{v:.12g}")
                pay.append(res.payload_kg)
            out.mkdir(parents=True, exist_ok=True)
            with open(out / "sweep.csv", "w", newline="") as f:
                csv.writer(f).writerows([[a.param, "payload_kg"], *zip(a.values, pay, strict=True)])
            report.plot_sweep(a.values, pay, a.param, out / "sweep.png", f"{cfg.name} [{cfg.recovery.mode}]")
            for v, p_ in zip(a.values, pay, strict=True):
                print(f"  {a.param} = {v:<10g} payload {p_:9.1f} kg")
    except (ConfigError, GuessError, SolutionFileError, SolveError) as e:
        sys.exit(f"FAILED: {e}")


if __name__ == "__main__":
    main()
