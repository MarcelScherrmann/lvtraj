---
paths:
  - "lvtraj/models.py"
  - "lvtraj/verify.py"
---

# Physics files

- Change `models.rhs` and `verify.make_rhs` separately, written independently (different form where possible, as
  the ECEF component gravity in `verify`). Neither may import or call the other's dynamics.
- Before writing code: show the equation, units and sign convention for both versions (AGENTS rule 7).
- After the change: `uv run pytest -k two_physics`, then the full `validate-change` skill. Its 2 % tolerance only
  catches gross errors, so also check that open-loop errors in `summary.json` did not grow
  (`scripts/diff_results.py`).
- Shared code is not cross-checked: constants, `Frame`, `us76`, `altitude`, aero tables. A change there needs an
  external reference value in a test (as `test_atmosphere_reference_values`), not agreement between the copies.
- `models.rhs` must stay smooth (splines, `V` regularised); `verify.make_rhs` may use exact piecewise formulas.
- A new output of `models.rhs` must be added to both the output list and the name list of the `ca.Function`.
- `guess.py` and `report.py` also use the numpy dynamics through `Mission.np_rhs`.
- Formulation reference: `docs/formulation.md`. Keep it in step in the same commit.
