---
name: validate-change
description: Validate a change to lvtraj against tests, the recorded baseline, mesh and guess sensitivity and plausibility checks, then write the before/after report. Use after any code or input change that can affect a solution, before calling it done.
argument-hint: "[physics] [solver] | other"
allowed-tools: Bash(uv run *), Bash(git diff *), Bash(git status *), Read
---

# Validate a change

Kind of change: $ARGUMENTS (physics and/or solver changes run steps 4 and 5; `other` may skip them; a physics change
also runs `uv run pytest -k two_physics` first). Thresholds and
reasons are in `docs/validation.md`; do not restate or relax them. Work in `results/` (git-ignored) or a scratch folder.
Run solves in the background.

1. **Before.** Use `docs/baseline.json` as "before" if the branch point reproduces it. Otherwise produce one from the
   branch point: `git worktree add ../lvtraj-before <base>` and run step 3 there into `results/before`.
2. **Tests.** `uv run pytest`. All must pass with unchanged bounds. `uv run ruff check lvtraj tests scripts` must
   show only the findings listed in `docs/backlog.md`.
3. **Example case.**
   `uv run lvtraj compare configs/generic_rtls.xml --out results/after`, then
   `uv run python scripts/diff_results.py results/after` (or `results/before results/after`).
   Exit code 1 means payload moved more than 5 kg: find the cause before going on.
4. **Sensitivity** (physics, solver). Each within about 3 kg of the after-payload:
   `--set numerics/mesh_scale=2`, `--set numerics/guess_meco_fpa_deg=30`, `--set numerics/guess_meco_fpa_deg=50`,
   each with its own `--out`, then compare with `diff_results.py results/after results/<check>`.
5. **Second site** (physics, solver): the `command` stored under `second_site` in `docs/baseline.json`, then
   `diff_results.py <out> --case second_site`.
6. **Plausibility.** Read `results/after/<mode>/histories.png` for every mode. Check phase durations against the
   bounds in `docs/formulation.md` (phase table), new or vanished active limits, `unconstrained_peaks` in
   `summary.json`, open-loop errors. Use the list in `docs/validation.md`, section "Plausibility checks on a result".
7. For physics or NLP changes, hand the diff and result folders to the `physics-reviewer` subagent.

## Report to the owner

```
Change: <one line>
Tests: <n passed>, ruff: <clean / known only>
            payload kg          staging m/s, deg      durations changed (> 0.5 s)   active limits changed
expendable  <before> -> <after>  ...
downrange   ...
rtls        ...
Sensitivity: mesh x2 <d kg>, fpa30 <d kg>, fpa50 <d kg>; second site <d kg per mode>
Open-loop errors: <before -> after>
Phases at a bound: <list>
Explanation of payload changes > 5 kg: <cause, or "none">
Not checked: <anything skipped and why>
```

Never update `docs/baseline.json` without the owner's approval. If approved, use `--write-baseline` with the
`--command` that produced the folder, and say why in `CHANGELOG.md`.
