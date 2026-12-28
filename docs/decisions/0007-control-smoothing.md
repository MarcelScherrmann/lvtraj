# 0007 Control smoothing weight 1e-5

**Context.** Axis and throttle are undetermined where payload barely depends on them (coasts, inactive arcs), which
gives chattering controls and poor convergence.

**Decision.** Objective term `1e-5 * (sum abs(db)^2 / half-interval + K sum dth^2)` (`NLP.add`, argument `smooth`).

**Consequence.** It settles only those controls. Raising it biases the optimum; check payload against the baseline if
it changes. Source: author.
