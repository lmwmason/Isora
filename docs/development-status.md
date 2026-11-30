# Development status

Last updated: 2026-11-30. Resume here.

## Baseline (verified locally)

- `pytest`: 21 passed (unit tests, offline, in-memory index).
- `ruff check`, `ruff format --check`, `mypy --strict`: clean.
- Commit `feat: add resolver, dependency graph, and deterministic partitioner foundation`.

## Gap analysis against the Strategic Direction directive

| Area | State |
|------|-------|
| Resolver (pip report, in-memory, cache) | done |
| Dependency graph, provenance, conflict evidence | done |
| Partitioner (greedy/exact, together/apart, explanations), lockfile | done, tested incl. property test vs exact |
| Research docs | research.md, competitive-analysis.md, use-cases.md written; **100-case corpus not built** |
| Project + manifest adapters (pyproject, requirements incl. includes/constraints, installed env, uv.lock, poetry.lock) | not started |
| Impact analysis | not started |
| Multi-strategy repair | not started |
| Diff (git revisions without checkout) | not started |
| Verify, matrix, CI policies | not started |
| Environment manager, runtime, transport, proxy, shared memory | not started (design only) |
| CLI | not started |
| Config via `[tool.isora]` | not started |
| README rewrite, CHANGELOG, ROADMAP, community files, CI workflows | not started |
| Benchmarks | not started |

## Next tasks (priority order)

1. `project`: manifest adapters and `Project.dependencies()` / `check()`.
2. `impact`, `repair`, `diff` with synthetic-index tests.
3. CLI: `check tree explain impact repair diff partition doctor`.
4. Environment manager + `verify` + `matrix`.
5. Runtime workers and transport.
6. Docs, benchmarks, packaging, wheel install test.

## Blockers

None. Copyright holder confirmed by owner: `just_grassy`.
