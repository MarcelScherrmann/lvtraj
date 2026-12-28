# 0004 q-alpha constrained squared

**Context.** `q sin(alpha)` needs `abs(v_perp)`, a square root that is not smooth at zero incidence (rule 6).

**Decision.** Constrain `(q sin(alpha))^2 <= radians(L)^2` (`NLP.add`, `qa2` in `models.rhs`).

**Consequence.** The multiplier refers to the squared limit, so its payload value is doubled in `Mission._run`. Any
other constraint that is not linear in its limit needs the same correction. Source: author, code.
