"""The script that tests the tests must report tests that check nothing."""
import pytest

from scripts import inject_errors

ERROR = "J2 halved in both versions"
UNSOLVED = "ERROR tests/test_solution.py::test_touchdown - RuntimeError: the rtls example case does not solve\n"


@pytest.fixture
def outputs(monkeypatch):
    """Replaces pytest by fixed outputs for the fast tests and for the tests of whole solutions."""
    def use(*texts):
        remaining = list(texts)
        monkeypatch.setattr(inject_errors, "pytest_output", lambda *_: remaining.pop(0))
        return remaining
    return use


@pytest.mark.parametrize("solution_tests, expected", [
    ("", set()),
    ("FAILED tests/test_solution.py::test_payload_matches_baseline[rtls] - assert\n", {inject_errors.BASELINE_TEST}),
    (UNSOLVED, set()),
    (UNSOLVED.replace("solve", "solve: [rtls] after 3 refinements: mesh error 0.1 m (allowed: 5 m)"), {inject_errors.OWN_CHECK}),
    (UNSOLVED + "FAILED tests/test_solution.py::test_touchdown - assert 5 < 1\n", {"test_touchdown"})])
def test_failures_of_the_solution_tests(outputs, solution_tests, expected):
    outputs("", solution_tests)
    assert set(inject_errors.run(ERROR)[1]) == expected


def test_solution_tests_are_skipped_when_a_fast_test_notices(outputs):
    remaining = outputs("FAILED tests/test_lvtraj.py::test_constants - assert\n", "")
    assert inject_errors.run(ERROR)[1] == ["test_constants"] and len(remaining) == 1


def test_tests_that_do_not_finish_are_not_a_catch(monkeypatch):
    monkeypatch.setattr(inject_errors, "TIME_LIMIT_S", 0.01)
    _, failed, remark = inject_errors.run(ERROR)
    assert failed is None and "not finished" in remark


def test_parts_cover_every_error_once():
    names = list(inject_errors.ERRORS)
    parts = [inject_errors.selected(names, f"{index}/6") for index in range(1, 7)]
    assert sorted(name for part in parts for name in part) == sorted(names)
