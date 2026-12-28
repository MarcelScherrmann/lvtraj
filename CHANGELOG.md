# Changelog

Format: one section per version, newest first. Payload changes to the baseline are listed with their reason.

## Unreleased

- Agent documentation: `AGENTS.md` rewritten; `docs/` (architecture, formulation, validation, decisions, backlog);
  `.claude/` rules, skills, physics-reviewer agent, settings and edit hook.
- `scripts/diff_results.py` and `docs/baseline.json` (example and second-site baselines, recorded 2026-12-28).
- ruff added as a dev dependency (error rules only, no formatter).
- No change to `lvtraj/`, tests or the example case; payload unchanged.

## 0.1.0

- Branched 3-DoF ascent and first-stage return optimiser: Hermite-Simpson collocation, CasADi, IPOPT, mesh refinement,
  open-loop verification with independent numpy dynamics.
- Recovery modes expendable, downrange, rtls. CLI `solve`, `compare`, `sweep`.
- Example case `configs/generic_rtls.xml`: 23129 / 16185 / 11285 kg.
