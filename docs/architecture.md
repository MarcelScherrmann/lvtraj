# Architecture

Equations are in [formulation.md](formulation.md); checks in [validation.md](validation.md).

## Data flow

```
case.xml -> config.load -> Mission(cfg) -> Guess -> NLP: ascent only -> NLP: return only -> NLP: joint
         -> verify.interval_errors, interval_peaks <-> mesh refinement -> Result -> report.write
```

Phases, in link order (`phases.all_phases`):

```
rise -> ascent -+-> s2_coast -> s2_burn1 -> s2_burn2 -> (insertion)
                +-> flip -> boostback -> coast -> entry -> aero -> landing
```

`downrange` drops `boostback`; `expendable` drops the lower branch (`Mission.__init__`, `self.back`). Fairing
jettison is between the two S2 burns.

## Modules

| File | Role | Start at | Must not |
|---|---|---|---|
| `__main__.py` | CLI `solve`, `compare`, `sweep`; turns the three error types into `FAILED:` | `main` | catch other exceptions |
| `config.py`, `vehicle.xsd` | load, `--set` overrides, XSD validation, cross-checks | `load`, `_check` | supply defaults |
| `models.py` | constants, US76, splines, frame, CasADi dynamics | `rhs`, `Frame`, `us76` | import from `verify` |
| `ocp.py` | generic multi-phase transcription, path limits, IPOPT | `NLP.add`, `NLP.solve` | know mission names |
| `guess.py` | simulated starting guess (numpy physics via `Mission.np_rhs`) | `Guess.ascent`, `Guess.back` | influence the optimum other than by choosing a local one |
| `case.py` | the typed case, one field per XML element | `Case` | |
| `phases.py` | how the vehicle flies in each phase: engines, tables, bounds, limits, mesh | `all_phases` | |
| `masses.py`, `limits.py` | staging masses and solver scales; path limits as constraints | `MassBudget`, `path_limits` | |
| `conditions.py` | links, boundary conditions, objective | `MissionConditions` | |
| `problem.py` | solve order, refinement | `Mission.build`, `Mission.solve` | |
| `verify.py` | numpy dynamics, interval errors, propagation | `make_rhs`, `interval_errors` | import `models.rhs` or CasADi |
| `report.py` | histories, open-loop flight, `summary.json`, CSV, plots | `histories`, `summary`, `open_loop` | |

Shared by `models` and `verify` (so errors there are invisible to the cross-check): constants, `Frame`, `us76`,
the altitude formula, the aero tables and their PCHIP fit.

## Solve sequence (`Mission.solve`)

1. `Guess.ascent`: vertical rise, pitch kick found by root search so that MECO flight path angle equals
   `guess_meco_fpa_deg`, gravity turn, S2 linear pitch law fitted to perigee radius. Always northbound launch azimuth.
2. NLP ascent only, separation mass fixed (`fixed_meco`).
3. `Guess.back` from the optimised separation state: slerp flip, boostback timed by root search to hit the pad,
   ballistic coast to 55 km, entry burn of `guess_entry_burn_s`, descent to 3 km, kinematic landing. Entry starts
   at a mass estimated for landing, so the guess has a mass jump ([decision](decisions/0006-return-guess-mass-jump.md)).
4. NLP return only, separation state fixed, minimise return propellant.
5. NLP joint with staging free.
6. Refine and re-solve warm until every interval error is below `mesh_tol_m` and no path limit is exceeded by
   more than `limit_tol_percent` (`Mission._refine`).
7. `report.write`: histories, open-loop check, files.

Guess heuristics (7800 m/s azimuth speed, 0.6 of the attitude rate, 55 km and 3 km switch altitudes, 15 s landing
mass estimate, kick grid) are **hard-coded** in `guess.py`. They only select the starting point.

`sweep` warm-starts each point from the previous `Result` (primal values and mesh only, same mode required:
[decision](decisions/0011-warm-start-primal-only.md)).

## How to extend

**New input**
1. Element in `vehicle.xsd`, unit in the name, mandatory (no default).
2. Add it to `configs/generic_rtls.xml` with an invented value.
3. Cross-checks in `config._check` if it depends on other inputs.
4. A field of the same name in `case.py`; its type decides the conversion. `test_config.py` fails when one is missing.
5. Document it in the README input table if user-facing.

**New path-constraint quantity**: use the `add-path-constraint` skill (`.claude/skills/add-path-constraint/SKILL.md`).

**New phase**
1. An entry in `phases.all_phases`, in the order of flight.
2. Its name in the XSD `phase` enumeration, and its duration bounds in the XSD and the case file. `test_phases.py` fails
   when these do not match.
3. Links in `conditions.py` (return phases link in list order automatically).
4. A guess in `Guess.ascent` or `Guess.back`.
5. For an ascent phase: `report.open_loop` (mass at staging and fairing jettison).

**New physics**: change `models.rhs` and `verify.make_rhs` separately, see `.claude/rules/physics.md`.

**New mission logic** goes in `conditions.py` or `limits.py`; `ocp.py` stays generic.
