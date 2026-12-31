"""Check the ground rules for names, comments and Markdown (issue #28).

    uv run --locked python scripts/code_rules.py                   # all files
    uv run --locked python scripts/code_rules.py lvtraj/ocp.py     # selected files
    uv run --locked python scripts/code_rules.py --shrink          # drop exceptions that are no longer needed

Violations that existed when the rules were introduced are listed in code_rules_exceptions.json. The list may only shrink.
Exit code 1 when a violation is not in it.
"""
import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EXCEPTIONS = "scripts/code_rules_exceptions.json"
AGENTS_MAX_LINES = 110
MARKDOWN_THAT_STAYS = ("README.md", "AGENTS.md", "CLAUDE.md", ".claude/agents/", ".github/")
SHORT_NAMES_KNOWN_EVERYWHERE = {"np", "ca", "plt", "_"}
COMMENT_IS_ALLOWED = re.compile(r"(Source|Equation): \S")
SUPPRESSION = re.compile(r"(noqa|type: ignore|pragma)\b")
SUPPRESSION_WITH_REASON = re.compile(r"(noqa: [A-Z]+\d+(, ?[A-Z]+\d+)*|type: ignore\[[\w, -]+\]  #) \(.{10,}\)")
PINNED_ACTION = re.compile(r"uses: \S+@[0-9a-f]{40}\s+# v[\d.]+$")
ADVICE = {
    "comment": "use a clearer name, a test or the docstring; only '# Source: ...' and '# Equation: ...' are allowed",
    "suppression": "name the rule and the reason: '# noqa: E402 (reason)' or '# type: ignore[code]  # (reason)'",
    "name": "use a word with its unit or frame, or define the symbol in the docstring as `x`",
    "markdown": "put the fact into code, a docstring or a check; judgment calls go into AGENTS.md",
}


def comment_problem(text):
    """The rule that a comment breaks, or None. `text` is without the comment marker."""
    if SUPPRESSION.match(text):
        return None if SUPPRESSION_WITH_REASON.match(text) else "suppression"
    return None if COMMENT_IS_ALLOWED.match(text) else "comment"


def python_comments(source):
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and not (token.start[0] == 1 and token.string.startswith("#!")):
            yield token.start[0], token.string.lstrip("#").strip()


def xml_comments(source):
    for match in re.finditer(r"<!--(.*?)-->", source, re.DOTALL):
        yield source.count("\n", 0, match.start()) + 1, " ".join(match[1].split())


def hash_comments(source):
    for number, line in enumerate(source.splitlines(), 1):
        match = re.search(r"(?:^|\s)#\s*(.*)$", re.sub(r"\"[^\"]*\"|'[^']*'", "", line))
        if match and not PINNED_ACTION.search(line):
            yield number, match[1]


COMMENTS = {".py": python_comments, ".xml": xml_comments, ".xsd": xml_comments, ".yml": hash_comments,
            ".yaml": hash_comments, ".toml": hash_comments}


def bound_names(node):
    """Names that this syntax node itself introduces."""
    if isinstance(node, ast.Name | ast.Attribute) and isinstance(node.ctx, ast.Store):
        yield node.id if isinstance(node, ast.Name) else node.attr
    elif isinstance(node, ast.arg):
        yield node.arg
    elif isinstance(node, ast.FunctionDef | ast.ClassDef | ast.ExceptHandler) and node.name:
        yield node.name
    elif isinstance(node, ast.alias) and node.asname:
        yield node.asname


def short_names(node: Any, scope="", defined=frozenset()):
    """(line, scope and name) of every name of one or two letters that no surrounding docstring defines as `name`."""
    child: Any
    for child in ast.iter_child_nodes(node):
        for name in bound_names(child):
            if len(name.strip("_")) <= 2 and name not in SHORT_NAMES_KNOWN_EVERYWHERE | defined:
                yield child.lineno, f"{scope}{name}"
        if isinstance(child, ast.FunctionDef | ast.ClassDef):
            symbols = set(re.findall(r"`(\w+)`", ast.get_docstring(child) or ""))
            yield from short_names(child, f"{scope}{child.name}.", defined | symbols)
        else:
            yield from short_names(child, scope, defined)


def violations(name, source):
    """(rule, line, what) for one file. `name` is its path from the repository root."""
    suffix = Path(name).suffix
    if suffix == ".md" and not name.startswith(MARKDOWN_THAT_STAYS):
        yield "markdown", 1, name
    if name == "AGENTS.md" and len(source.splitlines()) > AGENTS_MAX_LINES:
        yield "markdown", AGENTS_MAX_LINES, f"more than {AGENTS_MAX_LINES} lines in AGENTS.md"
    if suffix in COMMENTS:
        for line, text in COMMENTS[suffix](source):
            if rule := comment_problem(text):
                yield rule, line, text
    if suffix == ".py":
        tree = ast.parse(source)
        symbols = frozenset(re.findall(r"`(\w+)`", ast.get_docstring(tree) or ""))
        for line, what in short_names(tree, defined=symbols):
            yield "name", line, what


def repository_files():
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, check=True,
                            capture_output=True, text=True).stdout
    return [name for name in listed.split("\0")[:-1] if (ROOT / name).is_file()]


def load_exceptions():
    return json.loads((ROOT / EXCEPTIONS).read_text())


def check(names, exceptions):
    """Print every violation that is not an exception. Returns their number and the exceptions that are still needed."""
    count = 0
    needed: dict[str, dict[str, set[str]]] = {}
    for name in sorted(names):
        if Path(name).suffix not in {".md", *COMMENTS}:
            continue
        for rule, line, what in violations(name, (ROOT / name).read_text()):
            if what in exceptions.get(name, {}).get(rule, []):
                needed.setdefault(name, {}).setdefault(rule, set()).add(what)
            else:
                count += 1
                print(f"{name}:{line}: {rule} not allowed: {what!r}. Instead, {ADVICE[rule]}")
    return count, {name: {rule: sorted(whats) for rule, whats in rules.items()} for name, rules in needed.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", help="paths from the repository root; default: all files")
    parser.add_argument("--shrink", action="store_true", help="remove exceptions that are no longer needed")
    arguments = parser.parse_args(argv)
    if arguments.shrink and arguments.files:
        parser.error("--shrink needs all files")
    exceptions = load_exceptions()
    count, needed = check(arguments.files or repository_files(), exceptions)
    if arguments.shrink:
        (ROOT / EXCEPTIONS).write_text(json.dumps(needed, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    elif not arguments.files:
        total, still = (sum(len(whats) for rules in listed.values() for whats in rules.values())
                        for listed in (exceptions, needed))
        print(f"{count} new violations, {still} known ones" + (f", {total - still} exceptions no longer needed: "
              "run scripts/code_rules.py --shrink" if total > still else ""))
    return 1 if count else 0


if __name__ == "__main__":
    sys.exit(main())
