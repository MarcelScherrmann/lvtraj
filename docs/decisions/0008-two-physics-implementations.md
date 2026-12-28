# 0008 Physics written twice

**Context.** A converged NLP with wrong dynamics looks like a good result.

**Decision.** `models.rhs` (CasADi, splines) and `verify.make_rhs` (numpy, ECEF components, exact US76) are written
separately; neither calls the other. Mesh refinement, open-loop flight and reported histories use the numpy version.

**Consequence.** Sign, frame and formula errors in one copy show up as interval errors, open-loop errors and in
`test_two_physics_implementations_agree`. Code both still share (constants, `Frame`, `us76`, altitude formula, aero
tables) is not cross-checked ([validation](../validation.md#what-is-not-validated)). Source: author.
