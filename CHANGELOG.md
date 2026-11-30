# Changelog

## Unreleased

- Dependency intelligence: `Project`, manifest adapters (pyproject, requirements with includes/constraints, uv.lock, poetry.lock, installed environment), dependency graph, provenance, cycles.
- `explain`: minimal conflicting cores with causal chains, higher-order conflict detection.
- `repair`: ranked, resolver-validated candidates, configurable cost model, protected packages, explicit `--apply N --yes` with backup and automatic restore.
- `impact`, `diff` (Git revisions without checkout), `check`, `tree`, `doctor`.
- `partition`: greedy and exact solvers, user constraints, deterministic output, lockfile schema 1.
- Versioned JSON schemas for every report.
- Not yet implemented: verify, matrix, environment manager, isolation runtime.
