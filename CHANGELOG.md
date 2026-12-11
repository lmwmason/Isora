# Changelog

## 0.1.4 (2026-12-11)

- Package metadata: the `Documentation` project URL now points to the getting-started page.

## 0.1.3 (2026-12-11)

- Package metadata: the `Homepage` project URL now points to the documentation site (https://lmwmason.github.io/Isora/).
- Documentation site: standalone landing page.

## 0.1.2 (2026-12-11)

- Package metadata: `Documentation` (https://lmwmason.github.io/Isora/) and `Issues` project URLs.
- Documentation site: guides, reference, concepts and reproduced troubleshooting pages.

## 0.1.1 (2026-12-11)

- `resolve_forks`, `marker_environment` and `WheelhouseResolver(environment=...)`: resolve for
  several Python versions and platforms and group environments with equal pins.
- `read_uv_lock(..., environment=...)` selects the fork entry whose `resolution-markers` hold;
  overlapping entries produce a diagnostic instead of being dropped silently.
- Fixed: pip's plural "Packages require a different Python" message is classified as
  `PythonIncompatible`.
- Generated differential tests against pip and uv.
- README: capabilities and limits of the resolver, above the benchmarks.

## 0.1.0 (2026-12-10)

- Optional native components (not in the PyPI wheel; build from `benchmarks/competitive/`):
  `isora-remote-resolve` (live-PyPI resolution with an HTTP-aware cache, used through
  `isora.resolver.RemoteResolver` and `ISORA_REMOTE_RESOLVE`, with pip as the fallback),
  `isora-wheelscan` (parallel cold reads of local wheelhouses via `ISORA_WHEELSCAN`), and the
  Linux launcher for `isora check --source installed` (`ISORA_NATIVE_WHEEL=1` wheel build).
- `WheelhouseResolver` and installed checks: faster small-wheel reads and metadata parsing.
- Benchmarks against uv now cover live PyPI, installed-environment checks, local wheelhouses and
  public-wheel repairs, with new charts. See `docs/benchmarks.md` for scope and the cases where
  uv is ahead.
- The sdist excludes build output (`target/`).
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
