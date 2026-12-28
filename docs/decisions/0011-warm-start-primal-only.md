# 0011 Warm starts pass primal values only

**Context.** Mesh refinement and `sweep` re-solve near a known solution.

**Decision.** The previous phases (and their mesh) become the guess; no multipliers are passed. IPOPT runs with
monotone mu from 1e-4 and small bound pushes (`NLP.solve`, `Mission.solve`). Warm starts need the same recovery mode.

**Consequence.** Robust and simple; a mode change needs a cold start. Source: author, code.
