# Development status

Last updated: 2026-11-30. Resume here.

## Verified locally (Linux, Python 3.13 in the dev venv; Fedora system Python 3.14 used for one earlier check)

- `pytest`: 85 passed (unit, offline pip integration with local wheels, examples, fresh wheel install).
- `ruff check`, `ruff format --check`, `mypy --strict` (src): clean.
- `python -m build` + `twine check`: pass. `uvx --from <wheel> isora explain/repair --json`
  works without pip in the tool environment.
- Greedy partitioner vs exhaustive reference: see `docs/benchmarks.md`.
- Not verified: macOS, Windows, Python 3.10-3.12/3.14 test runs (CI file exists, never executed).

## Implemented

resolver (pip report, in-memory, cache, constraints, version listing, pip discovery), dependency
graph/provenance/cycles, conflict cores + causal chains, partitioner (greedy/exact), lockfile
schema 1, manifests (pyproject, requirements, uv.lock, poetry.lock, installed), impact, repair
(+apply with backup), diff (Git), CLI (check, tree, explain, impact, repair, diff, partition,
doctor), JSON schemas, `[tool.isora]` config, docs, agent-discovery eval harness (no results).

## Not implemented (do not advertise)

1. `verify`, `matrix` (need environment manager).
2. Environment manager (venv/pip/uv, fingerprints, locking), `isolate`, `run`, `env`, `cache`.
3. Runtime: workers, transport, proxies, shared memory, `Session` (designs in docs/architecture.md).
4. 100-case real-world corpus and tool comparisons (pipdeptree/pip-tools/uv) with correctness,
   success-rate, memory metrics. Competitive claims in docs are limited to verified PyPI metadata.
5. Benchmarks beyond partitioning (CLI startup, real-index latency).
6. Property tests for repair; Windows/macOS validation; `isora impact` for other Python versions.
7. Dependency licence review of the (small) runtime dependency set, final audit.

## Next concrete tasks

1. Corpus: collect public dependency-conflict reports (URL, versions, category, known fix), build
   reproducible fixtures, evaluate explain/repair/partition against them.
2. Environment manager, then `verify` and `matrix`, then the runtime.
3. Run CI on all OS/Python combinations once the owner enables Actions.

## Owner actions pending

- Security/code-of-conduct reporting channel (left unset on purpose).
- Public release, PyPI name registration (`isora` returned 404 on 2026-11-30), repository visibility.
