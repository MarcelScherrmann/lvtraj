# 0003 Unit-axis constraint skips the first column

**Context.** Every phase with a free axis has its first column linked to an axis that is already unit length (the
previous phase's last column, the fixed vertical of `rise`, or the fixed separation axis in the return-only solve).

**Decision.** `:unit axis` applies to columns 1..2K only (`NLP.add`).

**Consequence.** Adding column 0 back makes the constraint set redundant (rank-deficient Jacobian). A new phase whose
first axis is *not* linked needs its own unit constraint. Source: author, code comment.
