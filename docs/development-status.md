# Development status

Last updated: 2026-11-30. Resume here.

## Verified locally (Linux x86_64, CPython 3.13 dev venv; NumPy demo on CPython 3.12)

* Final run (2026-11-30): `pytest` 144 passed (network test deselected), `pytest -m network`
  1 passed (real NumPy 1.26.4 vs 2.2.0 on CPython 3.12), `ruff check` and `ruff format --check`
  clean, `mypy --strict` on `src` clean (57 files).
* `python -m build` + `twine check` pass; a fresh-venv wheel install is tested
  (`tests/integration/test_examples.py::test_fresh_wheel_install`).
* Benchmark campaign: [benchmarks.md](benchmarks.md) (methodology, caveats) and
  [benchmark-results.md](benchmark-results.md) (generated tables). Raw data in `benchmarks/results/`.

## Implemented

Resolver (pip report, in-memory, cache, constraints, version listing, pip discovery incl. uvx),
dependency graph (indexed adjacency), explanations (minimal cores; bounded minimum-cardinality
search), partitioner (greedy best-of-3, exact), lockfile schema 1, manifests (pyproject,
requirements, uv.lock, poetry.lock, installed), impact, repair (guided search up to 2 changes,
costs, protected, apply with backup, evidence gate), diff (Git), environment manager (venv, pip
or uv, hashes, file lock, atomic completion, recovery), verify (staged evidence), matrix (plan,
full/pairwise/boundary, cache, limits), runtime (workers, codec, handles, Session, optional
shared memory), CLI (check, tree, explain, impact, repair, verify, matrix, diff, partition,
isolate, run, env, cache, doctor), JSON schemas, `[tool.isora]` config, docs, agent harness.

## Not done / not verified (do not advertise)

1. **Agent experiments (conditions A, B, C)**: harness only; no runs. Needs an owner-approved
   model budget; C is blocked until the package is public.
2. **Platforms**: the GitHub Actions matrix (Ubuntu, macOS, Windows x Python 3.10-3.14, 15 jobs
   plus build) passed twice in a row on 2026-12-10 (private repository). That covers the default
   test selection only: no network test, no benchmarks, no real-package installs on Windows or
   macOS. Shared memory is skipped on Windows by design (pipe fallback). Windows testing found
   and fixed a real bug (commands in `verify`/`run` were resolved against the parent PATH).
3. **Corpus limits**: 168 pip-conflict reports only (no other problem categories such as ABI
   or runtime API breakage); only about a third reproduce under a build-free protocol; no
   ground-truth repairs; no higher-order real conflicts observed.
4. **Comparisons**: pyisolate not benchmarked; impact analysis not benchmarked on real
   projects; competitor verdict comparison covers the corpus subset described in benchmarks.md.
5. Timing suites ran on a shared machine; one repetition set each; no confidence intervals.
6. `IndexResolver` (test substrate) does not scale; repair search is complete only to 2 changes.
7. Dependency license review of runtime deps (`packaging`; `tomli` on 3.10) is limited to the
   declared licenses noted in research.md; no scan was run.
8. Held-out corpus split was evaluated under a flawed protocol before the fix (see benchmarks.md).

## Next concrete tasks

1. Run CI on the full OS/Python matrix once Actions is enabled; fix what breaks.
2. Agent experiments with an approved budget (`evals/agent_discovery/README.md`).
3. Corpus: extract maintainers' fixes for ground truth; add ABI/runtime categories; pyisolate.
4. Import time of `check`/`doctor` (~120-160 ms) was profiled: about 25 ms is the mandatory `packaging` dependency; little is left to gain from lazier imports.

## Owner actions pending

* Security / code-of-conduct reporting channel (left unset on purpose).
* Public release, PyPI name (`isora` returned 404 on 2026-11-30; re-check), repository visibility.
