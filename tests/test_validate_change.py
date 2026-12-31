"""The validation command must fail when a payload moves too far or a case does not solve."""
import pytest

from lvtraj.ocp import SolveError
from scripts import validate_change


@pytest.fixture
def payloads(monkeypatch):
    """Replaces the solver: recorded baseline payloads plus a chosen difference, for one kind of override."""
    def use(changed_override=None, difference_kg=0.0, fails=False):
        def solve(mode, overrides):
            case = "second_site" if any(key.startswith("launch_site/") for key in overrides) else "example"
            if changed_override in overrides or (changed_override is None and not overrides):
                if fails:
                    raise SolveError("no solution")
                return validate_change.recorded_payloads_kg(case)[mode] + difference_kg
            return validate_change.recorded_payloads_kg(case)[mode]
        monkeypatch.setattr(validate_change, "solve_payload_kg", solve)
    return use


def test_unchanged_payloads_pass(payloads, capsys):
    payloads()
    assert validate_change.main([]) == 0
    assert capsys.readouterr().out.count("ok") == 15


@pytest.mark.parametrize("override, difference_kg, exit_code", [
    (None, 5.5, 1), ("launch_site/latitude_deg", -5.5, 1), ("launch_site/latitude_deg", 4.5, 0),
    ("numerics/mesh_scale", 3.5, 1), ("numerics/mesh_scale", 2.5, 0), ("numerics/guess_meco_fpa_deg", -3.5, 1)])
def test_payload_difference(payloads, override, difference_kg, exit_code):
    payloads(override, difference_kg)
    assert validate_change.main([]) == exit_code


@pytest.mark.parametrize("override", [None, "launch_site/latitude_deg", "numerics/mesh_scale"])
def test_case_that_does_not_solve_fails(payloads, override):
    payloads(override, fails=True)
    assert validate_change.main([]) == 1
