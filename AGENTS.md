# AGENTS.md

Instructions for coding agents in this repository. Usage and modelling limits are in [README.md](README.md).

## Purpose

`lvtraj` maximises the payload of a two-stage launcher with first-stage recovery, posed as one branched 3-DoF optimal
control problem (CasADi, IPOPT). It is used offline for preliminary performance and design work. Onboard guidance
and 6-DoF are out of scope.

The main risk is a run that converges and passes the tests but is physically wrong. The tests cover the example case
only: compare every change with the baseline ([docs/validation.md](docs/validation.md)).

## Commands

```bash
uv run --locked python scripts/check.py                             # everything CI checks, about 5 min
uv run pytest                                                      # all tests, about 2 min
uv run pytest -k "not price and not infeasible"                    # skips the two slow tests
uv run lvtraj solve configs/generic_rtls.xml --out results/rtls    # smoke test, about 15 s
uv run lvtraj compare configs/generic_rtls.xml --out results       # all three modes, about 40 s
uv run python scripts/diff_results.py results                      # compare with docs/baseline.json
uv run python scripts/diff_results.py before/ after/               # compare two result folders
uv run --locked python scripts/validate_change.py                   # mesh, guess and second site, about 8 min
uv run --locked python scripts/inject_errors.py --only inclination  # do the tests notice errors? all of them run in CI
uv run --locked python scripts/check.py lint                       # ruff, code rules, types; a few seconds
```

`results/` is git-ignored. Write before and after runs to separate folders.

## Rules

1. **No hidden assumptions.** Physical inputs come from the XML, with units in the element name. No defaults in code.
   Existing violations are listed in [docs/backlog.md](docs/backlog.md); do not add more.
2. **Fail, never fall back.** Raise `ConfigError`, `GuessError` or `SolveError`. Never return a non-converged
   solution. Never loosen a tolerance, a test bound or a constraint, or drop one, to get a pass.
3. **Accept only `Solve_Succeeded`.** `acceptable_iter` is 0 on purpose.
4. **Change physics twice.** Make physics changes separately in `models.rhs` (CasADi) and `verify.make_rhs` (numpy).
   Neither may call the other.
5. **Keep `ocp.py` generic.** Mission logic belongs in `phases.py`, `conditions.py` and `limits.py`.
6. **Keep the NLP smooth.** No `abs`, `if`, `max` or unguarded `sqrt` on optimised quantities. Fit tables with
   splines. The one accepted exception is clamping a table argument to its range (`models.SXSpline`).
7. **Plan physics and NLP changes first.** Before writing code that changes equations, constraints, scaling or the
   objective, show the owner the equations, the scaling and the tests you will add, and wait for agreement.
8. **Report before and after.** For any change that can affect a solution, report payload, staging state, phase
   durations and active constraints before and after (`scripts/diff_results.py`).
9. **Explain payload changes.** Explain any unintended payload change above 5 kg. Do not move on until it is
   explained.
10. **Invented data only.** Never commit real vehicle or company data. Example data stays invented.
11. **Ask first** before adding a dependency, pushing, or changing an existing line in a protected file (baseline, tests, CI,
    settings, check scripts; `scripts/protected_changes.py`). Such a change gets its own commit.
12. **The code is the documentation.** Names explain themselves, with unit or frame. `scripts/code_rules.py` enforces the
    rules for names, comments and Markdown; its list of exceptions may only shrink.
13. **One topic per branch, small commits.** Update docs and `CHANGELOG.md` in the same commit as the change.

## Architecture map

```
case.xml -> config.load -> Mission(cfg) -> Guess -> NLP: ascent only -> NLP: return only -> NLP: joint
         -> verify.interval_errors, interval_peaks <-> mesh refinement -> Result -> report.write
```

| File | Role | Start at |
|---|---|---|
| `config.py`, `vehicle.xsd` | load, override, validate | `load`, `_check` |
| `models.py` | Earth, atmosphere, aero, thrust (CasADi) | `rhs`, `Frame`, `us76` |
| `ocp.py` | generic transcription, path limits, IPOPT | `NLP.add`, `NLP.solve` |
| `guess.py` | simulated starting guess | `Guess.ascent`, `Guess.back` |
| `phases.py` | everything that defines a flight phase | `all_phases` |
| `conditions.py`, `limits.py`, `masses.py` | links, boundary conditions, objective; path limits; masses | `MissionConditions` |
| `problem.py` | solve order, refinement | `Mission.build`, `Mission.solve` |
| `verify.py` | second dynamics, interval errors | `make_rhs`, `interval_errors` |
| `report.py` | histories, open-loop flight, files, plots | `histories`, `summary`, `open_loop` |

Phases: `rise -> ascent`, then `s2_coast -> s2_burn1 -> s2_burn2` and `flip -> boostback -> coast -> entry -> aero ->
landing`. `downrange` drops `boostback`; `expendable` drops the return branch.

Two conventions that cause most mistakes. Details are in [docs/formulation.md](docs/formulation.md).

- `v` is Earth-relative in East-North-Up axes at the pad. Inertial velocity is `v + w x (r + R0)`.
- NLP variables are scaled (`SCALE_R` 1e5 m, `SCALE_V` 1e3 m/s, `SCALE_T` 100 s, masses by the vehicle's own
  masses). `conditions.py` works in SI units and passes the scale to `NLP.con`.

## Documentation

| Read | When |
|---|---|
| [docs/architecture.md](docs/architecture.md) | changing structure; adding an input, phase or physics; solve sequence |
| [docs/formulation.md](docs/formulation.md) | equations, frames, scaling, constraints, objective, solver settings |
| [docs/validation.md](docs/validation.md) | thresholds, what the tests cover, plausibility checks, what is not validated |
| [docs/baseline.json](docs/baseline.json) | baseline numbers (read via `scripts/diff_results.py`) |
| [docs/decisions/](docs/decisions/) | why a design choice was made, before changing it |
| [docs/backlog.md](docs/backlog.md) | known issues, then ideas not agreed with the owner |
| [CHANGELOG.md](CHANGELOG.md) | what changed per version |

Each fact lives in one file. Link to it, do not copy it. Refer to functions, not line numbers. Mark anything you have
not confirmed with the code or a run as "unverified".

## Definition of done

A change is done when all of these hold:

1. `uv run --locked python scripts/check.py` passes, with test bounds and tolerances unchanged.
2. Every payload change above 5 kg is intended and explained.
3. For solver or physics changes: `uv run --locked python scripts/validate_change.py` passes.
4. `histories.png` has been looked at, and phase durations have been checked against their bounds.
5. `git diff` shows no unrelated change. The docs, the backlog and `CHANGELOG.md` are updated in the same commit.
6. The pull request follows `.github/pull_request_template.md`, including the review and what was not checked.
