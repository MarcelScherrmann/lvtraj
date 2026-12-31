"""List changes to the files that decide whether a result counts as correct, so that nobody weakens a check unnoticed.

    uv run --locked python scripts/protected_changes.py origin/main      # this branch compared with main

Prints Markdown. In GitHub Actions it also adds a warning to every file that changes or removes existing lines.
The exit code is 0 whatever it finds: the owner decides, see issue #28.
"""
import argparse
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROTECTED = {
    "Baseline": ("docs/baseline.json",),
    "Tests": ("tests/**",),
    "CI": (".github/**",),
    "Lint, test and dependency settings": ("pyproject.toml", "uv.lock"),
    "Agent hooks, permissions and instructions": (".claude/**", "CLAUDE.md", "AGENTS.md"),
    "Check scripts": ("scripts/**",),
}
TOLERANCE = re.compile(r"tol|acceptable_iter|max_iter|max_refinements")
SOLVER_FILES = ("lvtraj/**", "configs/**")
MAX_LINES_SHOWN = 40


def git(*arguments):
    return subprocess.run(["git", *arguments], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def changed_lines(base, patterns):
    """{file: (removed lines, added lines)} between the common ancestor with base and the working tree."""
    ancestor = git("merge-base", base, "HEAD").strip()
    pathspecs = [f":(top,glob){pattern}" for pattern in patterns]
    changes = {}
    for name in git("diff", "--no-renames", "--name-only", "-z", ancestor, "--", *pathspecs).split("\0")[:-1]:
        diff = git("diff", "--no-renames", "--no-color", "--no-ext-diff", "--unified=0", ancestor, "--",
                   f":(top,literal){name}")
        body = [line for hunk in re.split(r"^@@.*\n", diff, flags=re.MULTILINE)[1:] for line in hunk.splitlines()]
        changes[name] = tuple([line[1:] for line in body if line.startswith(sign)] for sign in "-+")
    return changes


def report(base):
    """The Markdown report, and the files in which existing lines were changed or removed."""
    sections, weakened = [], []
    groups = {group: changed_lines(base, patterns) for group, patterns in PROTECTED.items()}
    tolerances = {name: tuple([line for line in lines if TOLERANCE.search(line)] for lines in change)
                  for name, change in changed_lines(base, SOLVER_FILES).items()}
    groups["Solver tolerances"] = {name: change for name, change in tolerances.items() if any(change)}
    for group, changes in groups.items():
        if not changes:
            continue
        sections.append(f"\n### {group}\n")
        for name, (removed, added) in changes.items():
            if not removed:
                sections.append(f"- `{name}`: {len(added)} lines added, no existing line changed")
                continue
            weakened.append(name)
            shown = [f"-{line}" for line in removed] + [f"+{line}" for line in added]
            hidden = len(shown) - MAX_LINES_SHOWN
            more = [f"... {hidden} more lines"] if hidden > 0 else []
            sections.append(f"- `{name}`: **{len(removed)} existing lines changed or removed**, {len(added)} added\n")
            sections += ["  ````diff", *(f"  {line}" for line in shown[:MAX_LINES_SHOWN] + more), "  ````"]
    title = "## Changes to protected files\n"
    return "\n".join([title, *sections] if sections else [title, "None."]), weakened


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base", help="branch or commit to compare with, such as origin/main")
    text, weakened = report(parser.parse_args().base)
    print(text)
    if "GITHUB_ACTIONS" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            summary.write(text + "\n")
        for name in weakened:
            print(f"::warning file={name}::Protected file: existing lines changed or removed. Needs the owner's approval.")


if __name__ == "__main__":
    main()
