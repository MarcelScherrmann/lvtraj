# Validation

How to tell whether a change is still physically right. The procedure is the `validate-change` skill
(`.claude/skills/validate-change/SKILL.md`); this file holds the numbers and the reasons.

## Baselines

The baseline numbers are in [baseline.json](baseline.json), one entry per case: `example` (the example case
`configs/generic_rtls.xml`) and `second_site`. Each holds, per mode, payload, staging state, phase durations, active
limits with their payload value, open-loop errors and mesh error. The command that produced each case is stored with
it. Print a comparison with:

```bash
uv run lvtraj compare configs/generic_rtls.xml --out <dir>
uv run python scripts/diff_results.py <dir>                       # vs case "example"; exit 1 if payload moved > 5 kg
uv run python scripts/diff_results.py <before> <after>            # two result folders
```

Recorded 2026-12-28 at version 0.1.0 (lvtraj 0.1.0, casadi 3.8.2, numpy 2.5.5, scipy 1.18.1). Headline values:
example 23129 / 16185 / 11285 kg (expendable / downrange / rtls), second site 18791 / 12623 / 8657 kg. Changing
`baseline.json` (`--write-baseline`) needs the owner's approval and a CHANGELOG entry saying why.

## Acceptance thresholds

| Check | Threshold | Source |
|---|---|---|
| Payload versus baseline, unintended change | 5 kg; explain anything above | owner, `test_payload_matches_baseline` |
| `--set numerics/mesh_scale=2` | within 3 kg of the example result (2026-12-28: +0 / -2 / +1 kg) | `scripts/validate_change.py` |
| `guess_meco_fpa_deg` 30 and 50 | within 3 kg (2026-12-28: identical) | `scripts/validate_change.py` |
| Mesh error | `numerics/mesh_tol_m` (5 m in the example), else `SolveError` | `Mission.solve` |
| Path limit exceeded between mesh points | `numerics/limit_tol_percent` (0.5 % in the example), else `SolveError` | `Mission.solve`, `test_path_limits` |
| Open-loop touchdown position | < 200 m (test); baseline 10 m downrange, 66 m rtls | `test_open_loop_flight` |
| Open-loop insertion velocity | < 0.5 m/s (test); baseline 0.01-0.02 m/s | `test_open_loop_flight` |
| Reported peak versus limit | <= 1.005 x limit | `test_path_limits` |

Open-loop errors are dominated by mesh density: with `mesh_scale=2` the rtls touchdown error falls from 65 m to 4 m.
A larger error at unchanged mesh points to a mismatch between `models.rhs` and `verify.make_rhs`, or to a control
that changes quickly between collocation points.

## Continuous integration

`.github/workflows/ci.yml` runs `scripts/check.py` on every pull request and on `main`, one job
per check: `lint`, `test` and `baseline`. The comparison table is in the run summary; `summary.json`,
trajectories and plots are kept for 30 days as the artifact `baseline-results`. CI does not run the mesh, guess and
second-site checks, so run `scripts/validate_change.py` for solver and physics changes.
On 2026-12-28 the GitHub runner reproduced all three baseline payloads to 0.1 kg.

## What the tests check

**`tests/test_solution.py`** solves the example case in all three modes and checks the result against
`tests/reference.py`, where constants and formulas are written out independently of `lvtraj`. Only `us76` is shared, and
`fly_intervals` integrates the dynamics of the package.

| Test | Checks |
|---|---|
| `test_phases_flown` | exact phase list per mode |
| `test_insertion_orbit`, `test_insertion_elliptic_orbit` | perigee, apogee (100 m) and inclination (0.001 deg) from orbital elements; the second solves 200 x 500 km, expendable |
| `test_liftoff_state`, `test_stage2_masses`, `test_stage1_final_mass` | start state; staging and fairing mass steps, residuals and reserve, 1 kg |
| `test_propellant_flow_and_throttle` | mass used against integrated throttle, 1 kg; throttle limits |
| `test_branches_are_continuous` | position, velocity, axis and mass across every link |
| `test_altitude_floor` | no column below ground |
| `test_attitude_rate` | angle between neighbouring columns, 1.001 x limit |
| `test_angle_of_attack` | `ascent`, `entry`, `aero`, 0.05 deg |
| `test_path_limits` | every limit in every phase it names, 1.005 x limit |
| `test_reported_peaks` | peak and phase of every limit in `report.summary`, rel 1e-3 |
| `test_reported_acceleration` | sensed axial acceleration at every column, 1e-3 g |
| `test_reported_landing_site` | rtls landing site in `report.summary` |
| `test_fairing_heat_flux` | free-molecular flux after jettison, 1.005 x limit, and its value in `report.summary` |
| `test_touchdown` | site or zero height, velocity, tilt |
| `test_phase_durations` | separation coast, minimum flip, burn durations |
| `test_open_loop_flight` | open-loop insertion and touchdown errors |
| `test_scaling_follows_the_vehicle` | ascent, return and joint NLP are identical for a vehicle with masses, thrusts and areas 100 times smaller, 1e-9 |
| `test_similar_small_vehicle_solves_to_the_same_payload` | the same vehicle solved end to end, rtls, rel 1e-5 |
| `test_payload_matches_baseline` | payload within 5 kg of [baseline.json](baseline.json) |

**`tests/test_ocp.py`** checks the transcription (`ocp.NLP`) alone, on problems with known optimal solutions:

| Test | Problem | Checks |
|---|---|---|
| `test_soft_landing_with_two_phases` | vertical landing: coast, then full thrust | switching time 1 ms, propellant 0.2 kg; tests links and free durations, not optimality |
| `test_soft_landing_finds_bang_bang_throttle` | the same with free throttle in one phase | the optimiser finds off, then full, by itself |
| `test_linear_tangent_steering` | fastest climb to height and horizontal speed | climb time 0.1 ms, steering law |
| `test_convergence_order` | the same on 8, 16 and 32 intervals | order 4 within 0.2 |
| `test_value_of_active_limit` | climb at an acceleration limit | reported value of the limit, rel 1e-5 |
| `test_attitude_rate_limits_the_angle` | turn by 120 deg at 10 deg/s, on 1, 2 and 8 intervals | 12 s within 0.1 ms on every mesh |
| `test_attitude_rate_with_very_large_steps` | step that allows more than half a turn | still solves |
| `test_unsolvable_problem_raises` | landing that cannot stop in the allowed time | `SolveError` |

**`tests/test_lvtraj.py`** checks parts of the package:

| Test | Checks | Does not catch |
|---|---|---|
| `test_atmosphere_reference_values` | `us76` at 4 altitudes, rel 3e-3; sound speed at 2 | |
| `test_atmosphere_between_knots` | both versions against 39 rows of NASA TM-X-74335 that are not knots, rel 5e-3 and 3e-3; against each other from 0 to 478 km, rel 5e-3 | altitudes above 478 km |
| `test_constants` | Earth constants, `G0`, `J2`, Sutton-Graves | whether the reference value itself suits the case |
| `test_geodetic_round_trip` | ECEF/geodetic conversion, 1e-3 | |
| `test_two_physics_implementations_agree` | `models.rhs` vs `verify.make_rhs`, 7 phases x 40 random states below 86 km: gravity and frame terms 1e-8 m/s2, sensed acceleration rel 5e-3 | errors in shared code (see below) |
| `test_constraint_price_matches_finite_difference` | reported payload value of `return_q` and `return_q_alpha` vs +-1 % re-solves, rel 0.04 (slow) | other limits' values |
| `test_iip_matches_integration` | `report.iip` vs drag-free integration, < 1.5 km | |
| `test_bad_input_fails` | 4 invalid inputs raise `ConfigError` | |
| `test_physics_properties.py` | both dynamics at random states and launch sites: free motion against the gradient of the potential in an inertial frame, directions of thrust and air force, propellant flow | |
| `test_injected_errors_still_match_the_code` | every entry of `scripts/inject_errors.py` matches the code once | |
| `test_infeasible_limit_fails_loudly` | heat limit 500 W/m2 raises `SolveError` (slow) | |

**Do the tests notice errors?** `uv run python scripts/inject_errors.py` applies deliberate physics errors one at a
time to a temporary copy and reports which test catches each. Run it after changing the tests, and add an entry with
every new constraint. When a case no longer solves, the script says so: the solution tests have then checked nothing,
and the error counts as caught only through another test. Last full run: 2026-12-30, all caught.

The full suite takes about 2 minutes on the 8-core WSL machine used on 2026-12-28. `-k "not price and not infeasible"`
skips the two slow tests. The filter matches test names: when adding a slow test, extend the expression in
`AGENTS.md` instead of choosing a name to fit it.

**Testing a new input or limit.** `--set` only overrides elements that already exist (exactly one match), so it cannot
add a limit. Copy the example case to a scratch folder or `results/`, edit the copy, and solve that. In a test, write a
temporary XML (pytest `tmp_path`). Do not add case files to `configs/` without the owner's agreement.

## Plausibility checks on a result

1. **Phase durations against bounds** ([formulation phase table](formulation.md#phase-table-missionphase)). In the
   baseline, rtls `flip` sits at `min_flip_s` = 12 s, and downrange `flip` at the second site at its hard-coded 120 s upper
   bound. In downrange the split between `flip` and `coast` is arbitrary: 12.7 s or 119.9 s of flip change payload by
   0.2 kg. Any other phase at a bound needs an explanation.
2. **Active limits** and their payload value (`summary.json` `limits`). A limit that becomes active or inactive is a
   change to explain.
3. **`unconstrained_peaks`**: quantities in phases without a limit. Baseline rtls: S2 coast q-alpha 5.2 kPa deg, ascent
   heat flux 22 kW/m2. When return phases were left unconstrained, the optimiser once produced a 140 s landing burn
   (author's report; unverified, and not possible with the current 45 s landing bound).
4. **Staging trends**: rtls stages slower and steeper than downrange, downrange slower than expendable
   (1769 / 2395 / 2989 m/s; 39.3 / 22.6 / 20.4 deg).
5. **`histories.png`**: throttle chatter, axis flips, limits touched only at single columns.
6. **Mass**: return propellant (31.1 t downrange, 66.7 t rtls) and touchdown mass at `s1_end`.

## What is NOT validated

- No comparison with an external trajectory tool, flight data or published performance. Agreement between the two
  physics implementations is self-consistency, not truth.
- Code shared by `models` and `verify`: constants, `Frame`, `us76` (the NLP splines are fitted to it), altitude formula, aero tables and their
  interpolation. An error there passes every check.
- Aero tables, `drag_factor` 0.3 for retropropulsion and all vehicle data are invented.
- Heat flux is a cold-wall stagnation-point estimate; no base, plume or integrated heat load.
- Altitude and attitude rate limits between collocation points (path and angle of attack limits are checked there, these are not).
- Global optimality: only two guess variations are checked, no multi-start.
- Atmosphere above 478 km: NLP and `us76` differ by up to 14 % (see [formulation](formulation.md#atmosphere-modelsus76-modelsln_rho-modelsln_p-modelssound)).
- Southbound launches (`Guess.ascent` always guesses northbound).
- `sweep` with integer inputs fails (see [backlog](backlog.md)).
