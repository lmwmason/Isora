# Changelog

## Unreleased

- Dependency intelligence: `Project`, manifest adapters (pyproject, requirements with includes and
  constraints, uv.lock, poetry.lock, installed environment), indexed dependency graph, provenance.
- `explain`: inclusion-minimal cores, bounded minimum-cardinality search, higher-order detection,
  causal chains.
- `repair`: ranked resolver-validated candidates, guided search up to two rewritten roots,
  configurable costs, protected packages, `--apply N --yes` with backup/restore and an optional
  verification-evidence gate.
- `partition`: greedy (best of three orderings) and exact solvers, user constraints, lockfile.
- `verify`, `matrix`, `isolate`, `run`, `env`, `cache`; environment manager with atomic creation,
  hashes, locks and explicit installation authorization.
- `isora.Session` runtime: persistent workers, safe codec (no pickle), remote handles, timeouts,
  crash detection; optional NumPy support; shared memory is opt-in.
- `impact`, `diff` (Git revisions without checkout), `check`, `tree`, `doctor`.
- Versioned JSON schemas, `[tool.isora]` configuration, troubleshooting docs, `llms.txt`.
- Benchmark suites, a 168-case real-world corpus, generated results and a documented methodology.
- Fixed during benchmarking: guided multi-change repair, graph adjacency (10,000-package check
  12.5 s to 0.6 s), pip discovery per environment, resolver extra-arguments plumbing,
  worker deadlock/hang bugs found by tests.
