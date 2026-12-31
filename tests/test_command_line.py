"""What the command line prints and writes, with the solver replaced."""
import logging

import pytest

from conftest import CASE
from lvtraj import __main__
from lvtraj.ocp import SolveError
from lvtraj.problem import LOG, Mission


@pytest.fixture
def unsolvable(monkeypatch):
    def solve(*_, **_options):
        LOG.info("first iterations")
        raise SolveError("no solution")
    monkeypatch.setattr(Mission, "solve", solve)


@pytest.mark.usefixtures("unsolvable")
@pytest.mark.parametrize("option, printed", [([], True), (["--quiet"], False)])
def test_failed_run_leaves_a_complete_log(tmp_path, capsys, option, printed):
    with pytest.raises(SystemExit, match="FAILED: no solution"):
        __main__.main(["solve", str(CASE), "--out", str(tmp_path), *option])
    assert (tmp_path / "solve.log").read_text() == "first iterations\nFAILED: no solution\n"
    assert ("first iterations" in capsys.readouterr().out) == printed


@pytest.mark.usefixtures("unsolvable")
@pytest.mark.parametrize("option, level", [([], logging.INFO), (["--verbose"], logging.DEBUG)])
def test_verbose_switches_the_solver_output(tmp_path, option, level):
    with pytest.raises(SystemExit):
        __main__.main(["solve", str(CASE), "--out", str(tmp_path), *option])
    assert logging.getLogger("lvtraj.ipopt").level == level
