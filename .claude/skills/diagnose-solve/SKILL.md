---
name: diagnose-solve
description: How to investigate an lvtraj run that fails (ConfigError, GuessError, SolveError, mesh error) or converges to an implausible solution. Use when a solve fails or a result looks physically odd, before changing any code or tolerance.
argument-hint: "<case.xml> [--set ...]"
allowed-tools: Bash(uv run *), Read, Grep, Glob
---

# Diagnose a solve: $ARGUMENTS

Never fix a failure by loosening a tolerance, raising `max_iter` to hide a stall, dropping a constraint, or catching
the error (AGENTS rules 2 and 3). The aim is to find out whether the case is infeasible, the guess is poor, or the code
is wrong.

## 1. Which stage failed

The log prints one line per NLP: `ascent only`, `return only`, `joint`, `refined mesh N` (`Mission.solve`).

| Error | Stage | Look at |
|---|---|---|
| `ConfigError` | `config.load` | message names the element; `config._check` for cross-checks |
| `GuessError` | `Guess.ascent` / `Guess.back` | message names the `numerics/guess_*` input to change |
| `SolveError [mode: ascent only]` | ascent, separation mass fixed | `guess_return_propellant_kg` too high, or payload guess unreachable |
| `SolveError [mode: return only]` | return from fixed separation | burn bounds, engines, `max_alpha_deg`, return limits |
| `SolveError [mode: joint]` | full problem | which constraints are listed |
| `after N refinements: mesh error ..., path limits exceeded ...` | refinement | which phase has the largest `interval_errors` or `interval_peaks` |

## 2. Read the violation list

`SolveError` lists the five largest scaled violations by constraint name (`phase:limit:id`, `phase:hermite`,
`link a>b r`, `insertion speed`, `touchdown mass`). Scaled values near 1 mean grossly infeasible.

- Limit names: the limit may be infeasible. Relax only that limit with `--set "path_constraints/limit[@id='...']=..."`
  as an experiment. If that solves, report that the case is infeasible at the original value.
- Defects (`hermite`, `simpson`) or links: poor guess or a phase duration at its bound. Check the phase table bounds
  in `docs/formulation.md`; several are hard-coded (`docs/backlog.md`).
- `touchdown mass` or `s1 residual`: not enough propellant. The case is infeasible as specified.
- `IPOPT: Maximum_CpuTime_Exceeded` or `Restoration_Failed`: try the guess variations in step 4 first.

For detail, run the NLP verbosely in a scratch script: `Mission(cfg).build(...)` then `NLP.solve(..., verbose=True)`.
Do not commit it.

## 3. Implausible but converged

Work through `docs/validation.md`, section "Plausibility checks on a result":

- Phase at a duration bound, especially a hard-coded one.
- `unconstrained_peaks`: a phase without a limit being exploited (decision 0005).
- Open-loop errors much larger than the baseline: mismatch between `models.rhs` and `verify.make_rhs`, or controls
  changing fast between columns. Compare with `--set numerics/mesh_scale=2`.
- Throttle or axis chatter in `histories.png`: undetermined controls (decision 0007). Do not raise `smooth` without
  measuring the payload bias.
- Staging trends contrary to the baseline (rtls slower and steeper than downrange).

## 4. Local optimum or real

Re-solve with `--set numerics/guess_meco_fpa_deg=30` and `=50`, and vary `guess_return_propellant_kg` by about 30 %.
Different payloads mean local optima: report the best one and the spread, and do not pick silently. There is no
multi-start (`docs/backlog.md`).

## 5. Report

Give the stage, the constraint names, the experiments run with their results, the conclusion (infeasible case, guess,
or code defect), and the evidence. A suspected code defect in physics or NLP goes to the `physics-reviewer` subagent.
