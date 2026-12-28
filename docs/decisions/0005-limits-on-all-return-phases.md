# 0005 Limits cover every return phase

**Context.** When `coast` and `landing` were left without limits, the optimiser exploited them; the author reports a
140 s landing burn (unverified; the current 45 s landing bound would prevent it).

**Decision.** The example XML limits q, q-alpha, axial acceleration and heat flux in all six return phases.

**Consequence.** A phase left out of a limit is unconstrained in that quantity; `summary.json` lists its peak under
`unconstrained_peaks`. Check those whenever a result looks odd.
