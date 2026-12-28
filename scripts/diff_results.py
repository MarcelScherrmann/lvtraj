"""Compare lvtraj results: two result folders, or one folder against docs/baseline.json.

A result folder is either the output of `lvtraj solve` (contains summary.json) or of `lvtraj compare`
(contains one sub-folder per recovery mode). Exit code 1 when any payload differs by more than --tol-kg,
or when a mode is missing on one side (the output of a single `solve` is compared for its own mode only).

    uv run python scripts/diff_results.py results                       # vs baseline case "example"
    uv run python scripts/diff_results.py results_site2 --case second_site
    uv run python scripts/diff_results.py results_before results_after
    uv run python scripts/diff_results.py results --write-baseline example   # only with owner approval
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "docs" / "baseline.json"


def extract(s):
    """The subset of summary.json that is compared and stored as baseline."""
    out = dict(payload_kg=round(s["payload_kg"], 1), liftoff_mass_kg=round(s["liftoff_mass_kg"], 1),
               staging={k: round(v, 2) for k, v in s["meco"].items()},
               phases={p["phase"]: dict(duration_s=round(p["duration_s"], 2),
                                        propellant_kg=round(p["propellant_kg"], 1)) for p in s["phases"]},
               active_limits={x["id"]: dict(peak=round(x["peak"], 4), phase=x["peak_phase"],
                                            payload_per_percent_kg=round(x["payload_gain_per_percent_kg"], 2))
                              for x in s["limits"] if x["active"]},
               open_loop={k: round(v, 3) for k, v in s["open_loop_check"].items()},
               mesh_error_m=round(s["solver"]["mesh_error_m"], 2))
    if "return_propellant_kg" in s:
        out["return_propellant_kg"] = round(s["return_propellant_kg"], 1)
    return out


def load_dir(path):
    path = Path(path)
    files = [path / "summary.json"] if (path / "summary.json").exists() else sorted(path.glob("*/summary.json"))
    if not files:
        sys.exit(f"no summary.json in {path} or its sub-folders")
    modes = {}
    for f in files:
        s = json.loads(f.read_text())
        modes[s["mode"]] = extract(s)
    return modes


def fmt(v):
    return "-" if v is None else (f"{v:.6g}" if isinstance(v, float) else str(v))


def row(name, a, b, width=34):
    d = ""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        d = f"{b - a:+.6g}"
    return f"  {name:<{width}}{fmt(a):>12}{fmt(b):>12}{d:>12}"


def compare(A, B, tol, labels):
    bad = []
    for mode in [m for m in ("expendable", "downrange", "rtls") if m in A or m in B]:
        a, b = A.get(mode), B.get(mode)
        print(f"\n[{mode}]{labels[0]:>41}{labels[1]:>12}{'delta':>12}")
        if a is None or b is None:
            print(f"  only in {'second' if a is None else 'first'}   <-- mode missing")
            bad.append(mode)
            continue
        dp = b["payload_kg"] - a["payload_kg"]
        flag = "   <-- above tolerance, explain" if not abs(dp) <= tol else ""
        print(row("payload_kg", a["payload_kg"], b["payload_kg"]) + flag)
        if flag:
            bad.append(mode)
        for k in ("liftoff_mass_kg", "return_propellant_kg", "mesh_error_m"):
            if k in a or k in b:
                print(row(k, a.get(k), b.get(k)))
        for k in a["staging"]:
            print(row(f"staging {k}", a["staging"][k], b["staging"].get(k)))
        for n in dict.fromkeys(list(a["phases"]) + list(b["phases"])):
            pa, pb = a["phases"].get(n, {}), b["phases"].get(n, {})
            print(row(f"{n} duration_s", pa.get("duration_s"), pb.get("duration_s")))
        for i in sorted(set(a["active_limits"]) | set(b["active_limits"])):
            la, lb = a["active_limits"].get(i), b["active_limits"].get(i)
            print(row(f"active {i} peak", la and la["peak"], lb and lb["peak"]))
            print(row(f"active {i} kg per %", la and la["payload_per_percent_kg"],
                      lb and lb["payload_per_percent_kg"]))
        for k in dict.fromkeys(list(a["open_loop"]) + list(b["open_loop"])):
            print(row(f"open loop {k}", a["open_loop"].get(k), b["open_loop"].get(k)))
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("first", help="result folder (or the 'before' folder when a second is given)")
    ap.add_argument("second", nargs="?", help="'after' result folder; omit to compare FIRST with the baseline")
    ap.add_argument("--case", default="example", help="baseline case name in docs/baseline.json")
    ap.add_argument("--tol-kg", type=float, default=5.0, help="payload difference that needs an explanation")
    ap.add_argument("--write-baseline", metavar="CASE",
                    help="store FIRST as baseline CASE. Changing a baseline needs the owner's approval.")
    ap.add_argument("--command", help="with --write-baseline: the lvtraj command that produced FIRST")
    a = ap.parse_args(argv)
    if a.write_baseline:
        data = json.loads(BASELINE.read_text()) if BASELINE.exists() else {"cases": {}}
        data["cases"][a.write_baseline] = dict(command=a.command, written=datetime.date.today().isoformat(),
                                               modes=load_dir(a.first))
        BASELINE.write_text(json.dumps(data, indent=1) + "\n")
        print(f"wrote case '{a.write_baseline}' to {BASELINE.relative_to(ROOT)}")
        return 0
    if a.second:
        A, B, labels = load_dir(a.first), load_dir(a.second), ("first", "second")
    else:
        cases = json.loads(BASELINE.read_text())["cases"]
        if a.case not in cases:
            sys.exit(f"no baseline case '{a.case}'; have {sorted(cases)}")
        A, B, labels = cases[a.case]["modes"], load_dir(a.first), ("baseline", "result")
        if (Path(a.first) / "summary.json").exists():     # output of `solve`: one mode only, by design
            A = {m: v for m, v in A.items() if m in B}
        print(f"baseline '{a.case}': {cases[a.case]['command']}")
    bad = compare(A, B, a.tol_kg, labels)
    if bad:
        print(f"\npayload differs by more than {a.tol_kg:g} kg, or mode missing, in: {', '.join(bad)}")
        return 1
    print(f"\nall payloads within {a.tol_kg:g} kg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
