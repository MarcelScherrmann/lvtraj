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

- **Pointwise or integrated?** `NLP.add` constrains values at every column. An integrated quantity (heat load,
  `integral q_dot dt`) cannot be a pointwise limit. It needs an extra state, so the defects, scaling, links between
  phases, guess and `verify.make_rhs` all change. That is a larger change: plan it as new physics
  (`docs/architecture.md`, "How to extend").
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
   phase needs per-phase data (as `heat_k`), set it in `Mission.phase`.
5. `lvtraj/report.py`: add a column to `COLS`, compute it in `histories` with the numpy physics (`np_rhs`,
   `M.us76`), not the CasADi expression, and add `QUANT[quantity] = column`. `summary`, the plots and
   `unconstrained_peaks` then pick it up.
6. `configs/generic_rtls.xml`: add a limit only if the owner agrees, because it changes the baseline.
7. `tests/test_lvtraj.py`: add a test that a limit on the new quantity is respected (peak <= 1.005 x limit) and that
   its payload value matches a finite difference, as `test_constraint_price_matches_finite_difference` does. Add
   tests; do not change the existing bounds.
8. `README.md` quantity table, `docs/formulation.md` path-quantity table, `CHANGELOG.md`.

## Validate

Run the `validate-change` skill with `solver`. With no new limit in the example XML, payload must be unchanged to
within 5 kg. Then solve once with the new limit set tight enough to be active, and check: the peak is at the limit,
the payload value is positive and plausible, and no phase was left unconstrained by mistake.
