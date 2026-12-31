"""PostToolUse hook for Edit|Write: fast check of the edited file only. Never runs solves or tests.

every file        -> scripts/code_rules.py (names, comments, Markdown)
.py               -> ruff check (rules from pyproject.toml)
configs/*.xml     -> lvtraj.config.load (XSD + cross-checks)
lvtraj/vehicle.xsd -> config.load of every configs/*.xml
Exit 2 with the message on stderr feeds the failure back to Claude; exit 0 otherwise.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR", Path(__file__).resolve().parents[2])).resolve()


def check_py(rel):
    exe = Path(sys.executable).with_name("ruff")
    cmd = [str(exe) if exe.exists() else "ruff", "check", "--output-format", "concise", "--no-cache", rel]
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=15)
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith(rel + ":")]
    return lines or ([p.stderr.strip()] if p.returncode not in (0, 1) else [])


def check_xml(files):
    sys.path.insert(0, str(ROOT))
    from lvtraj import config
    errs = []
    for f in files:
        try:
            config.load(ROOT / f)
        except Exception as e:                           # ConfigError, or a parse error from lxml
            errs.append(f"{f}: {type(e).__name__}: {e}")
    return errs


def check_code_rules(rel):
    command = [sys.executable, "scripts/code_rules.py", rel]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=15)
    return (result.stdout + result.stderr).splitlines() if result.returncode else []


def main():
    try:
        path = json.load(sys.stdin).get("tool_input", {}).get("file_path", "")
    except json.JSONDecodeError:
        return 0
    if not path:
        return 0
    p = Path(path).resolve()
    try:
        rel = p.relative_to(ROOT).as_posix()
    except ValueError:
        return 0                                         # outside the repository
    if not p.exists():
        return 0
    errs = []
    if rel.endswith(".py"):
        errs = check_py(rel)
    elif rel.startswith("configs/") and rel.endswith(".xml"):
        errs = check_xml([rel])
    elif rel == "lvtraj/vehicle.xsd":
        errs = check_xml(sorted(x.relative_to(ROOT).as_posix() for x in (ROOT / "configs").glob("*.xml")))
    errs += check_code_rules(rel)
    if errs:
        print(f"check_edit: {rel} has problems:\n" + "\n".join(errs), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
