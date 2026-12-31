"""A result folder must hold everything that is needed to explain, reload and repeat the result."""
import json

import numpy as np
import pytest

from conftest import CASE, quiet_mission
from lvtraj import __main__, __version__, config, provenance, report, solution


@pytest.fixture
def saved(solutions, tmp_path):
    result = solutions("rtls")
    solution.save(result, tmp_path)
    return result, tmp_path


def summary(result):
    return json.dumps(report.summary(result, report.histories(result)))


def test_loaded_solution_gives_the_same_summary(saved):
    result, folder = saved
    assert summary(solution.load(folder)) == summary(result)


def test_loaded_solution_is_the_same_warm_start(saved):
    result, folder = saved
    without_refinement = {"numerics/max_refinements": 0, "numerics/limit_tol_percent": 100}
    from_memory, from_file = (quiet_mission(without_refinement).solve(warm=start)
                              for start in (result, solution.load(folder)))
    assert from_file.payload_kg == pytest.approx(from_memory.payload_kg, abs=1e-6)


def test_saved_case_contains_the_overrides(tmp_path):
    case = config.load(CASE, {"stage1/dry_mass_kg": 26000, "recovery/mode": "downrange"})
    (tmp_path / "case.xml").write_text(case.source_xml)
    assert config.load(tmp_path / "case.xml") == case


def test_summary_says_what_produced_it(solutions):
    recorded = json.loads(summary(solutions("rtls")))
    assert recorded["schema_version"] == report.SUMMARY_SCHEMA_VERSION
    assert recorded["provenance"]["lvtraj_version"] == __version__
    assert set(recorded["provenance"]["libraries"]) == {"casadi", "numpy", "scipy"}
    assert recorded["solver"]["ipopt_options"]["ipopt.acceptable_iter"] == 0


def test_commit_of_another_repository_is_not_recorded(monkeypatch):
    """An installed package can lie inside the repository of another project."""
    monkeypatch.setattr(provenance, "_git", lambda *_: "/some/other/project")
    assert provenance.collect()["git_commit"] is None and provenance.collect()["git_modified"] is None


def test_other_recovery_mode_is_checked_again():
    case = config.load(CASE, {"recovery/mode": "expendable", "recovery/entry/engines": 20})
    with pytest.raises(config.ConfigError, match="more engines than installed"):
        config.with_mode(case, "rtls")


@pytest.mark.parametrize("damage, message", [
    (lambda folder: (folder / "solution.npz").unlink(), "is missing"),
    (lambda folder: (folder / "solution.npz").write_bytes(b"text"), "damaged"),
    (lambda folder: np.savez(folder / "solution.npz", metadata=json.dumps({"format_version": 99})), "format version 99"),
    (lambda folder: (folder / "case.xml").write_text(config.with_mode(config.load(CASE), "downrange").source_xml),
     "do not fit")])
def test_unusable_folder_is_rejected(saved, damage, message):
    _, folder = saved
    damage(folder)
    with pytest.raises(solution.SolutionFileError, match=message):
        solution.load(folder)


def test_warm_start_from_another_mode_is_rejected(saved):
    _, folder = saved
    with pytest.raises(SystemExit, match="recovery mode rtls, the case for downrange"):
        __main__.main(["solve", str(CASE), "--set", "recovery/mode=downrange", "--warm", str(folder)])


def test_report_command_writes_the_reports_again(saved, capsys):
    result, folder = saved
    __main__.main(["report", str(folder)])
    assert json.loads((folder / "summary.json").read_text()) == json.loads(summary(result))
    assert (folder / "histories.png").is_file() and "payload" in capsys.readouterr().out
