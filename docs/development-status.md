# Development status

Last updated: 2026-12-10. Resume here.

## Verified locally (Linux x86_64, CPython 3.13 dev venv; NumPy demo on CPython 3.12)

* Cold first-valid optimization for local wheels: parallel pip probes and safe
  reuse of exact selected pins cut the four-edit search median from 776 ms to
  340 ms on paired fixtures. uv still led the same-shortcut control.
  [Paired timings and chart](benchmarks.md#faster-first-valid-search-on-a-local-wheelhouse).
* First-valid repair and multi-edit search: equivalent requirement states
  are visited once during deeper ranking. The opt-in shortcut validated
  up to 16 edits in the synthetic sweep. Isora led the uv enumeration
  workflow on the four-edit preinstalled fixture. The same shortcut
  implemented with uv was faster than Isora's pip path.
  [Search benchmarks and graphs](benchmarks.md#first-valid-repair-search-against-uv-based-workflows).
* Separate benchmark suites now cover in-place repair from a preinstalled environment
  and repair coverage as conflict size and necessary root edits increase. The uv
  relaxation rule led in-place timing on both conflicts. Isora repaired synthetic
  cores through 16 roots and projects requiring six edits with an expanded limit.
  [Protocols and charts](benchmarks.md#repair-after-dependencies-are-already-installed).
* Pip-default optimization: defer bytecode compilation, inspect fresh environments
  in one probe, and batch independent offline pip queries. The paired FastAPI and
  higher-order workloads took 7% to 30% less end-to-end time with pip, with all
  smoke tests passing. The explicit uv installer remains available.
  [Workloads, charts and raw timings](benchmarks.md#pip-default-performance-on-everyday-and-higher-order-workloads).
* 2026-12-10 check optimization: paired CLI median 85.4 ms to 76.9 ms with
  all 60 JSON reports and exit codes unchanged. Iterative cycle detection covers
  deep graphs. The separate Boto3/Botocore repair was installed and test-verified
  offline in 4.59 s end to end. [Matplotlib charts and protocol](benchmarks.md#paired-installed-check-optimization).
* 2026-12-10 competitive benchmarks: installed-health checks across 12 labeled
  environments for Isora, pip, uv and pipdeptree, plus version-isolation checks
  against Depfix using generated wheels, Boto3/Botocore and native NumPy.
  Results and reproduction commands are in [benchmarks.md](benchmarks.md).
* 2026-12-10 Linux matrix and evaluation follow-up: the 150-test audit baseline passed
  on CPython 3.10 through 3.14. The expanded eight-test harness suite also passed on
  every version and from the extracted sdist. The task manifest no longer exposes Isora
  configuration and the grader rejects removed or disabled dependencies. Scripted
  runs exercised offline pip in the conventional condition and real `isora repair`
  in the preinstalled condition. Both passed the independent grader. The full
  post-change CPython 3.13 suite passed 154 tests.
* 2026-12-10 audit follow-up: fixed CI protection for names ending in digits, matrix
  timeout caching and memory-limit scheduling, 16-character environment removal, and cutoff
  version listing through the configured index. Documented unsigned verification evidence
  and included `evals/` in the sdist. Kept the unreferenced public helpers for API compatibility.
  Linux tests: 150 passed in the default suite, plus the separate two-NumPy-version
  network test on CPython 3.12. The cutoff was checked against a local JSON Simple API, the extracted sdist passed all four harness tests, and both
  distributions passed Twine checks.
* 2026-11-30: `pytest` 144 passed (network test deselected), `pytest -m network`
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

1. **Agent experiments (conditions A, B, C)**: harness smoke-tested with a scripted stub. Real runs need an owner-approved
   model budget; C is blocked until the package is public.
2. **Platforms**: the GitHub Actions matrix (Ubuntu, macOS, Windows x Python 3.10-3.14, 15 jobs
   plus build) passed twice in a row on 2026-12-10 (private repository). That covers the default
   test selection only: no network test, no benchmarks, no real-package installs on Windows or
   macOS. Shared memory is skipped on Windows by design (pipe fallback). Windows testing found
   and fixed a real bug (commands in `verify`/`run` were resolved against the parent PATH).
3. **Corpus limits**: 168 pip-conflict reports only (no other problem categories such as ABI
   or runtime API breakage); only about a third reproduce under a build-free protocol; no
   ground-truth repairs; no higher-order real conflicts observed.
4. **Comparisons**: pyisolate was measured for warm scalar RPC on Linux. Other runtime
   modes and impact analysis on real projects remain unmeasured. The competitor verdict
   comparison covers the corpus subset described in benchmarks.md.
5. Timing suites ran on a shared machine with no confidence intervals. The pyisolate comparison ran five repetitions.
6. `IndexResolver` (test substrate) does not scale; repair search is complete only to 2 changes.
7. Dependency license review of runtime deps (`packaging`; `tomli` on 3.10) is limited to the
   declared licenses noted in research.md; no scan was run.
8. Held-out corpus split was evaluated under a flawed protocol before the fix (see benchmarks.md).

## Next concrete tasks

1. Rerun the full OS/Python CI matrix for the audit fixes.
2. Agent experiments with an approved budget (`evals/agent_discovery/README.md`).
3. Corpus: extract maintainers' fixes for ground truth; add ABI/runtime categories.
4. Import time of `check`/`doctor` (~120-160 ms) was profiled: about 25 ms is the mandatory `packaging` dependency; little is left to gain from lazier imports.

## Owner actions pending

* Security / code-of-conduct reporting channel (left unset on purpose).
* Public release, PyPI name (`isora` returned 404 on 2026-11-30; re-check), repository visibility.
