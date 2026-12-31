---
paths:
  - "lvtraj/ocp.py"
  - "lvtraj/problem.py"
---

# NLP files

- Before writing code that changes a constraint, scaling, the objective or the solve order: show the equations,
  scaling and tests first (AGENTS rule 7).
- `ocp.py` knows no phase or mission names. Mission logic goes in `problem.py`.
- Smooth only: no `abs`, `if`, `max`/`fmax` or unguarded `sqrt` on decision variables. Square a constraint instead of
  taking a norm, then correct its payload value in `Mission._run` (`docs/decisions/0004-q-alpha-squared.md`).
- Scaling: write constraints in `Mission.build` in SI units (`pos`, `vel`, `mass`) and pass `scale=` to `NLP.con` so that
  the result is of order 1. Mass scales come from the vehicle, never from a literal; `test_scaling_follows_the_vehicle`
  checks this.
- Path limits are named `phase:limit:id`; `NLP.solve` groups multipliers by the id after the last colon.
- Every new phase needs explicit duration bounds from the XML (rule 1); the existing hard-coded ones are a known
  issue, not a pattern.
- Never change `acceptable_iter`, `constr_viol_tol`, `ipopt_tol`, `mesh_tol_m` or `limit_tol_percent` to make a case pass.
- The unit-axis constraint skips column 0 on purpose (`docs/decisions/0003-unit-axis-skips-first-column.md`).
- Check that a new constraint covers every phase it should; unconstrained phases get exploited
  (`docs/decisions/0005-limits-on-all-return-phases.md`).
