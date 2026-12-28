# AGENTS.md

Working notes for an agent changing this repository. Usage and modelling limits are in `README.md`.

## Purpose

`lvtraj` maximises payload of a two-stage launcher with first-stage recovery, as one branched 3-DoF optimal control
problem. It is used offline for preliminary performance and design. Onboard guidance and 6-DoF are out of scope.

## Commands

```bash
uv run pytest                                                      # all tests, about 1 min
uv run pytest -k "not price and not infeasible"                    # skips two slow tests
uv run lvtraj solve configs/generic_rtls.xml --out results/rtls    # main smoke test, about 15 s
uv run lvtraj compare configs/generic_rtls.xml --out results       # all three modes
uv add <package>                                                   # updates pyproject.toml and uv.lock
```

## Rules

1. **No hidden assumptions.** Physical inputs belong in the XML with units in the name, never as code defaults.
2. **Fail, never fall back.** Raise `ConfigError`, `GuessError` or `SolveError`. Do not return a non-converged solution,
   loosen a tolerance or drop a constraint to make a case pass.
3. **Accept only `Solve_Succeeded`.** `acceptable_iter` is 0 on purpose.
4. **Change physics twice.** `models.rhs` (CasADi) and `verify.make_rhs` (numpy) are written separately so that mistakes
   show up. Do not make one call the other.
5. **Keep `ocp.py` generic.** Mission logic belongs in `problem.py`.
6. **Keep the NLP smooth.** No `abs`, `if` or unguarded `sqrt` on optimised quantities. Fit tables with splines.
7. **Example data stays invented.** Do not commit real vehicle data.

## Data flow

```
case.xml -> config.load -> Mission(cfg) -> Guess -> NLP: ascent only -> NLP: return only -> NLP: joint
         -> verify.interval_errors <-> mesh refinement -> Result -> report.write
```

| File | Role | Start at |
|---|---|---|
| `config.py`, `vehicle.xsd` | load, override, validate | `load`, `_check` |
| `models.py` | Earth, atmosphere, aero, thrust | `rhs`, `Frame`, `us76` |
| `ocp.py` | transcription, path limits, IPOPT | `NLP.add`, `NLP.solve` |
| `guess.py` | simulated starting guess | `Guess.ascent`, `Guess.back` |
| `problem.py` | phases, links, objective, solve order | `Mission.phase`, `Mission.build`, `Mission.solve` |
| `verify.py` | second dynamics, interval errors | `make_rhs`, `interval_errors` |
| `report.py` | histories, open-loop flight, files, plots | `histories`, `summary` |

## Conventions

- **Frame:** Earth-fixed East-North-Up axes at the launch pad, origin at the pad. `v` is Earth-relative, so it is also
  airspeed. Inertial velocity is `v + w x R` with `R = r + frame.R0`.
- **State:** `r` (3), `v` (3), `m`. **Controls:** body axis `b` (unit vector, thrust acts along `+b`), throttle `th`.
- **Engines-first flight:** `b` points against velocity. `Phase.aft=True` flips the sign in the alpha constraint.
- **Units:** SI in `Phase`, `PhaseData` and `models`. NLP variables are scaled by `SCALE_R` 1e5 m, `SCALE_V` 1e3 m/s,
  `SCALE_T` 100 s and `Phase.mass_scale`. In `Mission.build`, `at(...)` returns **scaled** values and `mass(...)`
  returns **kg**. The `1e5` and `1e3` factors there repeat the scales, so change them together.
- **Mesh:** `K` intervals give `2K+1` columns, alternating nodes (even) and midpoints (odd).
- **Constraint names:** path limits are named `phase:limit:id`. `NLP.solve` parses this to compute payload values.
- **Altitude in the NLP** is measured along the geocentric radius: exact at the surface, about 2 m off at 200 km.

## Phases

```
rise -> ascent -+-> s2_coast -> s2_burn1 -> s2_burn2 -> orbit
                +-> flip -> boostback -> coast -> entry -> aero -> landing
```

`downrange` drops `boostback`; `expendable` drops the lower branch. Fairing jettison is between the two S2 burns.

## Design decisions to keep in mind

- **Insertion** is posed as radius, speed and zero radial velocity at perigee. Constraining perigee and apogee radii
  is singular for circular orbits.
- **Unit-axis constraint** skips the first column of each phase, because linking already fixes it. Adding it back makes
  the constraints redundant.
- **q-alpha** is constrained squared to stay smooth at zero, hence the factor 2 in its payload value.
- **Limits cover every return phase** in the example. When coast and landing were left out, the optimiser produced a
  140 s landing burn. Check unconstrained phases whenever a result looks odd.
- **Return guess has a mass jump** between coast and entry, and its landing is kinematic. Both are deliberate; the NLP
  closes them.
- **Smoothing** of `b` and throttle (`smooth=1e-5`) only settles controls that payload barely depends on. Raising it
  biases the optimum.
- **Warm starts** pass primal values only and need the same recovery mode.

## Common changes

**New path-constraint quantity:** add it to the `quantity` list in `vehicle.xsd`; output it from `models.rhs` if
missing; add a branch in `NLP.add`; add a column to `COLS` and `histories`, and an entry in `QUANT`, in `report.py`; add
a test. If the constraint is not linear in the limit, correct its payload value in `Mission._run`.

**New input:** add it to `vehicle.xsd`, to the example XML, and to `_check` if it depends on other inputs. Integers also
go in `_INT` in `config.py`.

**New phase:** add the name to the XSD phase list, `ASCENT` or `RETURN`, and `_K`; define it in `_model` and `phase`; add
its links in `build`; add a guess; check the grouping in `report.py`. Return phases link in list order automatically.

**New physics:** change `models.rhs` and `verify.make_rhs`, then run `test_two_physics_implementations_agree`.

## Checking a change

1. Run `uv run pytest`.
2. Compare payload with the baseline below. Explain any change above 5 kg that you did not intend.
3. For solver or physics changes, repeat with `--set numerics/mesh_scale=2` and with `guess_meco_fpa_deg` at 30 and 50.
   Payload should stay within about 3 kg.
4. Look at `histories.png`. Check phase durations against their bounds.

Baseline for `configs/generic_rtls.xml`, version 0.1.0:

| Mode | Payload kg | Staging m/s | Open-loop insertion error | Open-loop touchdown error |
|---|---|---|---|---|
| expendable | 23129 | 2989 | 9 m | - |
| downrange | 16185 | 2395 | 5 m | 19 m |
| rtls | 11285 | 1769 | 4 m | 65 m |

Second site check: latitude 69.1, longitude 15.6, pad 69.1 / 15.55, orbit 200 x 500 km at 97.5 deg. Expected payload is
18791 kg expendable, 12623 kg downrange and 8657 kg rtls.

## Known issues

- [ ] `config.with_mode` does not re-run `_check`, so `compare` on a file set to `expendable` skips the burn checks.
- [ ] Phase duration bounds for ascent, S2 burns, flip, coast and aero are hard-coded in `Mission.phase`, which breaks
      rule 1. Downrange reaches the 120 s flip bound; flip and coast are both unpowered, so the effect should be small.
- [ ] `sweep` passes values as floats, so integer inputs such as `stage1/engine_count` fail validation.
- [ ] `Phase.branch` is unused.
- [ ] Limits apply at nodes and midpoints only, so small overshoots in between are possible.
- [ ] `Guess.ascent` always launches northbound.
- [ ] `verify.py` shares constants, frame, US76, altitude formula and aero tables with `models.py`. Errors in those stay
      hidden.
- [ ] Solutions are local optima and there is no automatic multi-start.

## Possible next steps

Not agreed with the owner. Confirm priority before starting.

- Heat-load limit (an extra integrated state) and an impact-point corridor constraint
- Optional entry burn, to compare burn sequences
- Thrust-dependent retropropulsion drag table instead of one factor
- Payload sensitivities to Isp, drag and dry mass, to replace fixed reserves
- Automatic multi-start
- Stage sizing as design variables
