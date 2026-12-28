@AGENTS.md

## Claude Code notes

- Skills: `/validate-change` after any change that can affect a solution, `/add-path-constraint` for a new limit
  quantity, `/diagnose-solve` for `GuessError`, `SolveError` or an odd optimum.
- Delegate a review of physics, NLP or result plausibility to the `physics-reviewer` subagent, which is read-only.
  Give it the diff or the result folder; it does not see this conversation.
- Path rules in `.claude/rules/` load when you read `models.py`, `verify.py`, `ocp.py`, `problem.py`, `config.py`,
  `vehicle.xsd` or `configs/`. Edits made with `sed` do not trigger them, so use Read and Edit on those files.
- The edit hook (`.claude/hooks/check_edit.py`) runs ruff on edited `.py` files and `config.load` on edited XML.
  It never runs solves or tests.
- Use plan mode for physics or NLP changes (rule 7). Solves take 10 to 40 s, so run them in the background and write
  output to a scratch folder or `results/`.
