"""One example of everything that the rules for names, comments and Markdown forbid, and of everything they allow."""
import json

import pytest

from scripts import code_rules


@pytest.mark.parametrize("name, source, rule, what", [
    ("a.py", "speed = 1  # fast\n", "comment", "fast"),
    ("a.py", "# ---- physics ----\n", "comment", "---- physics ----"),
    ("a.py", "# speed = 1\n", "comment", "speed = 1"),
    ("a.py", "import os  # noqa\n", "suppression", "noqa"),
    ("a.py", "import os  # noqa: F401\n", "suppression", "noqa: F401"),
    ("a.py", "speed = f()  # type: ignore\n", "suppression", "type: ignore"),
    ("a.xml", "<a>\n<!-- some\n text --></a>", "comment", "some text"),
    ("a.toml", "size = 1  # large\n", "comment", "large"),
    ("a.yml", "- run: x  # why\n", "comment", "why"),
    ("a.py", "q = 1\n", "name", "q"),
    ("a.py", "def flow(m):\n    pass\n", "name", "flow.m"),
    ("a.py", "def flow():\n    for i in range(3):\n        pass\n", "name", "flow.i"),
    ("a.py", "class Tank:\n    def fill(self):\n        self.m = 1\n", "name", "Tank.fill.m"),
    ("a.py", "import math as mt\n", "name", "mt"),
    ("a.py", "def flow():\n    \"\"\"Defines `m` only.\"\"\"\n    m, q = 1, 2\n", "name", "flow.q"),
    ("docs/notes.md", "text\n", "markdown", "docs/notes.md"),
    ("AGENTS.md", "line\n" * 111, "markdown", "more than 110 lines in AGENTS.md"),
])
def test_forbidden(name, source, rule, what):
    assert [(found_rule, found) for found_rule, _, found in code_rules.violations(name, source)] == [(rule, what)]


@pytest.mark.parametrize("name, source", [
    ("a.py", "# Source: NASA TM-X-74335, Table I\n"),
    ("a.py", "# Equation: q = rho V^2 / 2\n"),
    ("a.py", "import os  # noqa: F401 (imported for its side effects)\n"),
    ("a.py", "speed = f()  # type: ignore[no-any-return]  # (f comes without types)\n"),
    ("a.py", "text = '# not a comment'\n"),
    ("a.py", "def pressure(rho, speed_m_s):\n    \"\"\"Dynamic pressure `q` in Pa.\"\"\"\n    q = 1\n"),
    ("a.py", "import numpy as np\nfor _ in range(3):\n    pass\n"),
    ("a.xml", "<a><!-- Source: datasheet --></a>"),
    ("a.toml", "name = 'a # b'\n"),
    ("a.yml", "- uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1\n"),
    ("README.md", "text\n"), (".claude/agents/reviewer.md", "text\n"),
])
def test_allowed(name, source):
    assert list(code_rules.violations(name, source)) == []


@pytest.fixture
def repository(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / code_rules.EXCEPTIONS).write_text(json.dumps({"a.py": {"name": ["m", "q"]}}))
    (tmp_path / "a.py").write_text("m = 1\n")
    monkeypatch.setattr(code_rules, "ROOT", tmp_path)
    monkeypatch.setattr(code_rules, "repository_files", lambda: ["a.py"])
    return tmp_path


def test_known_violation_passes_and_a_new_one_fails(repository, capsys):
    assert code_rules.main([]) == 0
    (repository / "a.py").write_text("m = 1\nh = 2\n")
    assert code_rules.main([]) == 1
    assert "a.py:2: name not allowed: 'h'. Instead, use a word" in capsys.readouterr().out


def test_shrink_only_removes_exceptions(repository):
    (repository / "a.py").write_text("m = 1\nh = 2\n")
    code_rules.main(["--shrink"])
    assert code_rules.load_exceptions() == {"a.py": {"name": ["m"]}}
