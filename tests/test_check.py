"""The local check command and CI must not drift apart."""
import re

import pytest

from conftest import ROOT
from scripts import check


def test_ci_runs_every_check_in_a_job_of_the_same_name():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    jobs = re.split(r"^  (?=\w+:$)", workflow.split("\njobs:\n")[1], flags=re.MULTILINE)[1:]
    commands = {job.split(":")[0]: re.findall(r"scripts/check\.py (\w+)", job) for job in jobs}
    assert {job: names for job, names in commands.items() if names} == {name: [name] for name in check.CHECKS}


@pytest.mark.parametrize("exit_codes, expected", [((0, 0), 0), ((1, 0), 1), ((0, 1), 1)])
def test_any_failing_check_fails_the_command(monkeypatch, exit_codes, expected):
    commands = {f"check{i}": [["-c", f"raise SystemExit({code})"]] for i, code in enumerate(exit_codes)}
    monkeypatch.setattr(check, "CHECKS", commands)
    assert check.main([]) == expected


def test_unknown_check_is_rejected():
    with pytest.raises(SystemExit) as error:
        check.main(["lnit"])
    assert error.value.code != 0
