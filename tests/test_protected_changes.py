"""Changes to protected files must be reported in CI and prompt the owner in Claude Code."""
import json
import re
import subprocess

import pytest

from conftest import ROOT
from scripts import protected_changes

FILES = {"docs/baseline.json": '{"payload_kg": 100.0}\n', "tests/test_a.py": "assert x <= 1.005\n",
         "configs/case.xml": "<mesh_tol_m>5</mesh_tol_m>\n<name>a</name>\n", ".claude/settings.json": "{}\n",
         "README.md": "text\n"}


@pytest.fixture
def repository(tmp_path, monkeypatch):
    for name, content in FILES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(content)
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
    for arguments in (["init", "-q", "-b", "main"], ["add", "."], [*identity, "commit", "-qm", "start"]):
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True)
    monkeypatch.setattr(protected_changes, "ROOT", tmp_path)
    return tmp_path


@pytest.mark.parametrize("name, old, new", [
    ("docs/baseline.json", "100.0", "101.0"), ("tests/test_a.py", "1.005", "1.05"),
    ("configs/case.xml", ">5<", ">50<"), (".claude/settings.json", "{}", '{"a": 1}')])
def test_changed_line_is_reported(repository, name, old, new):
    (repository / name).write_text(FILES[name].replace(old, new))
    text, weakened = protected_changes.report("main")
    assert weakened == [name]
    assert "-" + FILES[name].splitlines()[0] in text and new in text


def test_deleted_test_is_reported(repository):
    (repository / "tests/test_a.py").unlink()
    assert protected_changes.report("main")[1] == ["tests/test_a.py"]


def test_added_lines_are_listed_but_not_flagged(repository):
    with open(repository / "tests/test_a.py", "a") as file:
        file.write("assert y\n")
    text, weakened = protected_changes.report("main")
    assert not weakened and "tests/test_a.py" in text


def test_other_changes_are_not_reported(repository):
    (repository / "README.md").write_text("new\n")
    (repository / "configs/case.xml").write_text(FILES["configs/case.xml"].replace(">a<", ">b<"))
    text, weakened = protected_changes.report("main")
    assert not weakened and "None." in text


def test_claude_code_asks_before_editing_every_protected_file():
    rules = json.loads((ROOT / ".claude/settings.json").read_text())["permissions"]["ask"]
    asked = {match[1] for rule in rules if (match := re.fullmatch(r"Edit\(/(.+)\)", rule))}
    assert asked == {pattern for patterns in protected_changes.PROTECTED.values() for pattern in patterns}


def test_every_protected_pattern_matches_a_file():
    for patterns in protected_changes.PROTECTED.values():
        for pattern in patterns:
            assert any(path.is_file() for path in ROOT.glob(pattern.replace("**", "**/*"))), pattern
