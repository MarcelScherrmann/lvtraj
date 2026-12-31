# Changelog

Format: one section per version, newest first. Payload changes to the baseline are listed with their reason.

## Unreleased

- Every result folder has a `solve.log`, also when the case does not solve. New options `--quiet` and `--verbose`. In
  Python, messages go to the logger `lvtraj`; `Mission` no longer takes a `log` function (#15).
- A loaded case is a frozen, typed object (`case.py`), checked by mypy (#15). `sweep` works for counts such as
  `stage1/engine_count`.
- Flight phases are defined in one place, `phases.py` (#10). Links and boundary conditions, masses and path limits have
  their own modules, and `ocp.py` holds no physics any more. Results are unchanged.
- Every result folder holds the case as solved (`case.xml`), the full solution (`solution.npz`), and in `summary.json` the
  version, commit, libraries, solver settings and a schema version (#17). New: `lvtraj report FOLDER` and `--warm FOLDER`.
- `compare` checks the case again for each recovery mode. Before, a file set to `expendable` skipped the checks of the
  return burns.
- Duration bounds of all phases come from the new required section `phase_durations` (#1). It replaces
  `recovery/min_flip_s`. Results are unchanged.
- New baseline, approved by the owner on 2026-12-31. Payload changes: example -2.4 / -4.7 / 0.0 kg, second site
  -1.2 / -4.9 / -1.0 kg (expendable / downrange / rtls), mainly from the linear throttle (#34).
- Throttle is linear within each mesh interval, so its limits hold everywhere (#34). It was flown at 0.33 with a limit of
  0.40. Example payloads change by -2.4 / -4.7 / 0.0 kg against the baseline.
- The angle of attack limit is checked between mesh points as well, like the path limits (#34). It was exceeded by up to 8 %.
- Path limits are checked between mesh points too (#29). The mesh is refined where a limit is exceeded by more than the new
  required input `numerics/limit_tol_percent`, and the run fails if that does not help. Reported peaks are now taken
  along the trajectory. Example payloads change by at most 0.3 kg; q-alpha exceeded its limit by up to 11.6 % before.
- `scripts/check.py` runs everything CI checks; CI calls the same script (#28).
- Fails instead of continuing silently (#28): a solution beyond the end of an aerodynamic table, a table that does not start
  at Mach 0, a perigee above the atmosphere table, a heat flux limit without its factor. Limits on phases that are not
  flown are listed in `summary.json` (`limits_not_applied`) and in the printed summary.
- Agent documentation: `AGENTS.md` rewritten; `docs/` (architecture, formulation, validation, decisions, backlog);
  `.claude/` rules, skills, physics-reviewer agent, settings and edit hook.
- `scripts/diff_results.py` and `docs/baseline.json` (example and second-site baselines, recorded 2026-12-28).
- ruff added as a dev dependency (error rules only, no formatter).
- Fixed the five ruff findings present at 0.1.0 and removed their filter from the edit hook (#4). Separation time in
  `report.histories` is now computed from the phase durations before the loop.
- The injected errors run in CI, weekly and when physics, solver or tests change, with a time limit per error (#28).
- More ruff rules, mypy, and a test for the imports between modules (#28). Results are unchanged.
- Property tests check both dynamics at random states and sites against laws of mechanics (#28).
- `scripts/code_rules.py` checks names, comments and Markdown in CI and after every edit (#28).
- CI on GitHub Actions: ruff, the full test suite, and the example case compared with `docs/baseline.json` (#6).
- `scripts/diff_results.py` now also fails when a recovery mode is missing.
- `scripts/validate_change.py` checks mesh, starting guess and second launch site with one command (#28).
- Changes to protected files are listed in CI, and Claude Code asks before editing them (#28).
- Tests check the boundary conditions, links and limits of the solution in all recovery modes against independent formulas
  (`tests/test_solution.py`, `tests/reference.py`), and payload against the baseline. The comparison of the two physics
  implementations is tightened from 2 % to 0.5 %. `scripts/inject_errors.py` shows which test catches which error (#5).
- The collocation is tested alone on problems with known optimal solutions (`tests/test_ocp.py`, #7).
- Atmosphere above 86 km uses 58 rows of the published table instead of 18, so the NLP and the verification agree within
  0.5 % up to 478 km (before: up to 5 %). Fairing heat flux and its limit are reported. Payload changes by at most 0.2 kg
  (#9).
- NLP mass scales come from the vehicle instead of fixed values, so the result no longer depends on vehicle size (#8).
  Example payload changes by at most 0.2 kg.
- The attitude rate limit bounds the angle between neighbouring axis directions, not the chord; before, rtls reached
  10.18 deg/s at a limit of 10. Payload changes by at most 0.2 kg (#21).
- Except for the attitude rate limit, equations are unchanged, and so is the example case. Payload changes are given with the entries above.

## 0.1.0

- Branched 3-DoF ascent and first-stage return optimiser: Hermite-Simpson collocation, CasADi, IPOPT, mesh refinement,
  open-loop verification with independent numpy dynamics.
- Recovery modes expendable, downrange, rtls. CLI `solve`, `compare`, `sweep`.
- Example case `configs/generic_rtls.xml`: 23129 / 16185 / 11285 kg.
