# 0009 Accept only Solve_Succeeded; fail, never fall back

**Context.** "Acceptable" IPOPT points and silent fallbacks produce plausible but wrong numbers.

**Decision.** `acceptable_iter` 0; any other IPOPT status raises `SolveError` with the worst violations
(`NLP.solve`). Input, guess and mesh problems raise `ConfigError`, `GuessError`, `SolveError`.

**Consequence.** Some cases fail that a looser setup would "solve"; the fix is the case or the guess, never a looser
tolerance or a dropped constraint. Source: author (AGENTS rules 2 and 3).
