# 0010 Staged solve: ascent only, return only, joint

**Context.** The joint NLP from a simulated guess converges poorly; the return guess needs a realistic separation state.

**Decision.** Solve ascent with separation mass fixed, then the return from that separation state minimising return
propellant, then the joint problem with staging free, then refine (`Mission.solve`).

**Consequence.** Three cold solves per case. The joint result depends on the guess only through which local optimum it
reaches. Source: code; the reason is inferred, unverified.
