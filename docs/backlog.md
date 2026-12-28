# Backlog

## Known issues

Confirmed against the code at 0.1.0 unless marked otherwise. Items with a GitHub issue number (`#n`) are agreed
with the owner and to be worked on; the issue holds the plan.

- [ ] **Hard-coded duration bounds** (#1) in `Mission.phase` break rule 1: `rise` 0.5-60 s, `ascent` 20-400 s, S2 burns
      5-900 s, `flip` upper 120 s, `coast` 5-1200 s, `aero` 5-600 s. Downrange `flip` sits at 120 s in the baseline
      (and at the second site); flip and coast are both unpowered, so the effect should be small (unverified).
- [ ] **`config.with_mode` does not re-run `_check`**, so `compare` on a file set to `expendable` skips the burn
      checks (confirmed: an expendable file with 20 entry engines loads and runs as rtls).
- [ ] **`sweep` passes values as floats**, so integer inputs such as `stage1/engine_count` fail XSD validation
      (confirmed: `'9.0' is not a valid value`).
- [ ] **Tests do not guard payload**: `test_rtls_solution` accepts 9-13 t. Regressions are caught only by
      `scripts/diff_results.py` against [baseline.json](baseline.json).
- [ ] **Physics agreement test is loose**: rel 2 % in `test_two_physics_implementations_agree` misses
      percent-level coefficient errors.
- [ ] **Shared code between `models` and `verify`** (constants, `Frame`, `us76`, altitude formula, aero tables) is
      not cross-checked.
- [ ] **NLP atmosphere above 100 km** differs from `us76` by up to 5 % (cubic versus linear interpolation in
      `ln rho` between table knots).
- [ ] **`axial_accel_g` limit is two-sided** (#3) in `NLP.add` (-L <= a <= L), but the comments in `vehicle.xsd` and the
      example XML call every limit an upper bound. Intent unverified; document or change with the owner.
- [ ] **Limits naming an absent phase are skipped silently** (`Mission.phase`, `report.summary`), e.g. a limit on
      `boostback` only in downrange mode. Conflicts with "fail, never fall back".
- [ ] **Sutton-Graves heat flux is assembled in `ocp.NLP.add`** (via `Phase.heat_k`), mission physics in the
      generic module (rule 5). Reported heat flux in `report.histories` is a third copy, and `verify.make_rhs`
      computes no path quantities, so heat flux is not cross-checked.
- [ ] **Limits apply at nodes and midpoints only**, so small overshoots in between are possible.
- [ ] **`Guess.ascent` always launches northbound.**
- [ ] **Local optima, no automatic multi-start.**
- [ ] **`Phase.branch` is set but never read.**
- [ ] **ruff findings present at 0.1.0** (#4; filtered by `.claude/hooks/check_edit.py`, remove the filter entry when
      fixed): unused imports `make_rhs` in `guess.py`, `PhaseData` in `problem.py`, `casadi` in the tests;
      `tsep` in `report.histories` is flagged F821/F841 but works because `ascent` precedes `flip` in the loop.
- [ ] `test_iip_matches_integration` builds `make_rhs` twice and mutates the loaded aero table (harmless).

## Agreed features

- [ ] **Heat-load limit** (#2). First decide between Simpson quadrature of the flux over the columns in
      `Mission.build` and an extra integrated state (see the `add-path-constraint` skill); record it in
      `docs/decisions/`.

## Ideas, not agreed with the owner

Confirm priority before starting any of these.

- Impact-point corridor constraint
- Optional entry burn, to compare burn sequences
- Thrust-dependent retropropulsion drag table instead of one factor
- Payload sensitivities to Isp, drag and dry mass, to replace fixed reserves
- Automatic multi-start
- Stage sizing as design variables
