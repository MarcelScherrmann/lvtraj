# 0001 Ascent and return in one NLP

**Context.** Staging conditions decide both payload and the propellant the first stage needs to come back. Optimising
ascent and return separately fixes staging by assumption.

**Decision.** One branched multi-phase NLP: both branches start from the same separation state, staging is free and
the objective is payload (`Mission.build`, `Mission.solve`).

**Consequence.** Staging is traded against return propellant. The problem is larger and needs a staged solve to start
([0010](0010-staged-solve-order.md)). Source: README, author.
