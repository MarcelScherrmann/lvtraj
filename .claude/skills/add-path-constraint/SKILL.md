---
name: add-path-constraint
description: Checklist of every place in lvtraj that must change to add a new path-constraint quantity (a new kind of limit in the XML), including the payload-value correction and the independent numpy value used for reporting. Use when adding or changing a limit quantity, such as a heat load or an impact corridor.
argument-hint: "<quantity_name_with_unit>"
---

# Add a path-constraint quantity: $ARGUMENTS

This is an NLP and possibly a physics change. Show the owner the expression, its units, its scaling and the planned
test **before** writing code (AGENTS rule 7). Reference: `docs/formulation.md`, sections on path quantities and
per-phase constraints.

## Decide first

- **Pointwise or integrated?** The steps below are for pointwise quantities (a value at every column). An integrated
  quantity (heat load, `integral q_dot dt`) is different: see "Integrated quantities" at the end.
- **Smooth?** No `abs`, `max` or `sqrt` of quantities that can reach zero. Square it if needed (decision 0004).
- **Linear in the limit value?** If not (squared, reciprocal), the payload value needs a factor in `Mission._run`.
- **One- or two-sided?** State it. `axial_accel_g` is two-sided today, which is easy to miss.

## Every place to change

1. `lvtraj/vehicle.xsd`: add the name to the `quantity` enumeration of `limit`, with its unit in the name.
2. `lvtraj/models.py`, `rhs`: output the quantity, or the pieces it needs, in both the output and the name list of
   the `ca.Function`, smooth in the decision variables.
3. `lvtraj/ocp.py`, `NLP.add`: add a branch in the `for lid, quantity, val in p.limits` loop. The constraint must be
   scaled to order 1 and named `f"{p.name}:limit:{lid}"`, with bounds `(low, 1)`.
4. `lvtraj/problem.py`, `Mission._run`: add the factor to `sq` if the constraint is not linear in the limit. If a
   phase needs per-phase data (as `heat_k`), add it to `phases.FlightPhase` and pass it on in `Mission.phase`.
5. `lvtraj/verify.py`, `path_quantities`: add the quantity under its XML name, computed with the numpy physics, not the
   CasADi expression. Mesh refinement, `summary` (peak along the trajectory, active above 0.995 x limit) and
   `unconstrained_peaks` then use it. `lvtraj/report.py`: add a column to `COLS` and `histories`, and
   `QUANT[quantity] = column`, for the file and the plots. This value is the independent check of the NLP expression (rule 4 applies to it too).
6. `configs/generic_rtls.xml`: add a limit only if the owner agrees, because it changes the baseline.
7. `tests/test_lvtraj.py`: add a test that a limit on the new quantity is respected (peak <= 1.005 x limit) and that
   its payload value matches a finite difference, as `test_constraint_price_matches_finite_difference` does. Add
   tests; do not change the existing bounds.
8. `README.md` quantity table, `docs/formulation.md` path-quantity table, `CHANGELOG.md`.

## Validate

Run the `validate-change` skill with `solver` (add `physics` if `models.py` or `verify.py` changed). To make the
limit active, solve an edited copy of the example case in a scratch folder: `--set` cannot add a limit
(`docs/validation.md`). With no new limit in the example XML, payload must be unchanged to
within 5 kg. Then solve once with the new limit set tight enough to be active, and check: the peak is at the limit,
the payload value is positive and plausible, and no phase was left unconstrained by mistake.

## Integrated quantities (heat load)

None exists yet, and the design is not agreed (`docs/backlog.md`). Present both options to the owner and record the
choice in `docs/decisions/`.

**A. Quadrature, no new state.** In `Mission.build`, sum the flux over the columns with the transcription's own
Simpson weights: `Q = sum_p T_p SCALE_T sum_k mesh_k / 6 (qdot_0 + 4 qdot_m + qdot_1)`, with `qdot` from
`d[n]["o"]["rho"]`, `["V"]` and `Phase.heat_k`. Constrain `Q / L <= 1`, linear in `L` (factor 1 in `Mission._run`),
named `...:limit:<id>` so that `NLP.solve` prices it. No change to states, guess, links or `verify`. The quantity must
be kept out of the `NLP.add` loop, which raises `ValueError` for quantities it does not know (`Mission.phase` forwards
every limit naming the phase).

**B. Extra state `Q' = qdot`.** Larger change. The 7-state layout is hard-coded in: `ocp.NLP.add` (`x`, `sc`, the
`repmat(..., 7, 1)`), `ocp.PhaseData` and `resample`, the `PhaseData` construction in `NLP.solve`, `models.rhs`
(`dx`), `verify.make_rhs` (would need `heat_k`), `verify.node` and `interval_errors` (error metric covers r and v
only), `guess.fly`, `Guess.ascent` and `Guess.back` (`cut`, kinematic landing), `report.open_loop` (index arithmetic
on `y`), warm starts from older results, plus links in `Mission.build` (`Q = 0` at the first listed phase, continuous
across phases, `Q_end / L <= 1`). Needs a state scale (no documented value; estimate from baseline flux and
durations, unverified).

**For either option, decide with the owner first:**
- What `<limit phases="...">` means for an integral: one cumulative integral over the listed phases, starting where,
  and whether non-contiguous phases are allowed. `config._check` ("once per phase") must follow.
- Reporting: `report.summary` treats every limit as a per-phase peak, and `test_path_limits` asserts
  `peak <= 1.005 x limit` on every limit. An integral needs its own reported value (cumulative, numpy quadrature of
  the reported flux) and its own acceptance threshold. Simpson on columns versus the reported value differs by the
  spline/US76 density difference (`docs/formulation.md`).
- Whether the limit should apply in modes where some listed phases are absent (currently skipped silently).
- Check afterwards whether `coast` or `aero` move onto their hard-coded duration bounds.
