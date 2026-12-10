# Benchmarks: methodology, interpretation and status

Numbers live in [benchmark-results.md](benchmark-results.md), generated from the raw files in
`benchmarks/results/` by `python benchmarks/summarize.py`. This page explains what was measured,
how to reproduce it, and what can and cannot be concluded. Raw data, scripts and the corpus are
in `benchmarks/`; nothing here was published outside this private repository.

## Environment of all runs

Linux 7.3 (Fedora), x86_64, 12 logical CPUs, 15 GiB RAM, CPython 3.13.15 for Isora, pip 26.3,
uv 0.12.19, pip-tools 7.7.0, Poetry 2.5.2, tox 4.67.x, live PyPI. Interpreters 3.9 to 3.14 are
installed through uv, except that pip 26.3 itself needs Python >= 3.10 (so 3.9 cannot be used for
pip-based resolution). **The machine was shared with unrelated CPU-heavy jobs** (load average
7-20 on 12 cores for much of the campaign). Absolute timings are therefore inflated and noisy;
the load average was recorded around the timing suites (see the generated results). Ratios
between a "before" and "after" run of the same suite are more trustworthy than absolute times.
No cold/warm distinction was possible for pip's HTTP cache in the corpus runs (shared, warm);
Isora's own resolution cache was cold for every case.

## Benchmark suite status

| # | Suite | Status |
|---|---|---|
| 1 | Conflict detection and explanation | **Run** on 168 real cases (dev 78 + held-out 90) plus property tests against a brute-force reference |
| 2 | Impact analysis | **Partly**: correctness tests and the synthetic scaling suite; **no latency benchmark on real projects**, no comparison tool exists for it |
| 3 | Minimal-disruption repair | **Run**: real corpus (self-referential yardstick, see below) and exhaustive-reference comparison on 1,500 synthetic instances |
| 4 | Partitioning | **Run**: greedy vs exhaustive on 800 synthetic instances; real corpus |
| 5 | Environment creation and caching | **Run** (local wheels; pip and uv backends vs a manual venv+pip loop). Not run with large real packages |
| 6 | Verification and matrix | **Run** matrix vs tox on a 2-cell workload with local wheels. Verification timing is inside the same runs; no separate suite |
| 7 | Isolation runtime | **Run**: call latency and array throughput vs hand-rolled baselines. Warm scalar RPC compared with pyisolate (see below) |
| 8 | Coding-agent effectiveness | **Pending, not run**: harness only (`evals/agent_discovery`). Needs an owner-approved model budget; condition C is blocked until Isora is public |
| 9 | CLI startup and resources | **Run** (interleaved sampling, vs pip, uv, pipdeptree, pip-compile, Poetry, tox, nox) |
| 10 | Scalability | **Run** for Isora's analysis (10 to 10,000 packages, with an optimization loop) and for the in-memory resolver (which does **not** scale) |
| 11 | Repair an already installed environment | **Run**: [in-place timings](#repair-after-dependencies-are-already-installed) with Isora and fixed repair rules using pip or uv |
| 12 | Repair complexity and coverage | **Run**: [known-answer fixtures](#repair-complexity-and-coverage) vary the size of a higher-order conflict and the minimum changes needed across independent conflicts |
| 13 | Fast repair search against uv | **Run**: [paired local-wheel comparisons](#first-valid-repair-search-against-uv-based-workflows) include both candidate enumeration and the same shortcut using uv |

Not done and therefore not claimed: held-out agent experiments, Windows/macOS benchmark measurements (tests do run there in CI),
multi-platform corpus cases, impact-analysis latency on real
projects, repetition-based confidence intervals for timing suites.

## Suite 1, 3, 4 on real cases: the corpus

See `benchmarks/corpus/README.md` for the protocol and its weaknesses. Key points for reading the
results:

* **Reproduction is the bottleneck.** Only about 36% of reported conflicts reproduce under a
  build-free, wheels-only reconstruction; most of the rest are "unsupported" because a dependency
  has no installable wheel (sdist-only, yanked or absent). Evaluating those would require running
  build code, which Isora deliberately does not do. Detection accuracy is therefore **not**
  measured against ground truth for the other 64%; for them we only know the protocol could not
  evaluate them.
* **Detection is pip's verdict.** Isora drives pip, so "Isora detects the conflict whenever pip
  does" is true by construction and is not evidence of independent accuracy. The comparison with
  uv and Poetry (generated results) is the only independent check, and it is limited by differing
  semantics (see below).
* **"Core re-verified" is a consistency check**, not external truth: the minimal conflicting set
  is checked again with fresh resolver calls (unsatisfiable, and every proper subset resolvable).
  The only external signal is "culprit package named in the report": the package at the centre of
  Isora's causal chain also appears as a dependency target in the user's pasted pip message, in
  every case where that comparison was possible (24 of 24 held-out, 18 of 18 dev), but that
  comparison is possible only for a subset.
* **1-element cores** (8 dev, 5 held-out): a single requirement is unsatisfiable by itself in the
  reproduction environment, often because of missing wheels. These are not pairwise version
  conflicts and a partition cannot help (partition success is lower than repair success for this
  reason).
* **No higher-order conflict occurred** in the real corpus (all cores have 1 or 2 members). The
  higher-order machinery is validated only on synthetic cases (property tests and benchmark).
* **Repair "validity"** means the resolver accepts the rewritten requirements. It does not mean the
  program works. Roots are exact pins from the report, so every repair changes a pin and the
  "rewrites a user constraint" column is 100% by construction; "unnecessary changes" is measured
  against the smallest repair Isora itself found, which is a weak yardstick. We did not extract
  maintainers' actual fixes, so there is no ground-truth repair.
* Wall-clock per case is dominated by pip subprocesses (each 2 to 8 s) and by contention on the
  shared machine; the v3 dev run took 2,183 s and the held-out run 925 s for similar case counts.

### What changed during the campaign (and why the held-out split was run more than once)

* The first corpus evaluation (v1/v2) used pip's `--python-version` flag, which does not change
  environment markers. uv and Poetry disagreed on a few cases; investigating showed false conflicts
  (e.g. `numpy==1.22.4` + `pandas==2.0.3` on Python 3.10). The protocol was changed to run pip
  under real interpreters (v3). The v2 files are kept, labelled superseded, and must not be cited.
  The held-out split had been evaluated under v2 before this bug was found, so it is **not**
  an untouched one-shot evaluation; the v3 held-out run used frozen code but the protocol
  decision itself was informed by looking at v2 results from both splits. The bug fix was a
  correctness fix, not a tuning step, but readers should weigh this.
* A guided multi-change repair search was added after the exhaustive-reference benchmark exposed
  a completeness gap (3 of 35 solvable synthetic instances missed). It was validated on two fresh
  seeds. The v3 corpus runs were restarted after that change so that all cases used one code
  version.

## Suite 4: partitioning, final algorithm and reconciliation of earlier figures

**Final algorithm.** Units = roots merged by `together` constraints. A memoized, monotone
feasibility oracle verifies every candidate group with a full resolver call (pairwise results are
used only to prune). `greedy`: for each of three deterministic unit orderings (largest solo
resolution first; its reverse; lexicographic), place each unit in the feasible group with the
smallest package-count increase or open a new group, then repeatedly merge whole groups and
dissolve small groups into the others; return the best (fewest environments, then fewest total
packages) of the three. `exact`: branch-and-bound over restricted-growth assignments, at most 12
units. Benchmark: seed `1234`, per-instance RNG `Random(f"{seed}/{generator}/{n}")`, generators
`shallow` and `deep`, N in {4, 6, 8, 10}, 100 instances each (800; 713 solvable), configurations
`greedy1` (one ordering, the original algorithm), `greedy3` (current) and `exact`.

**Reconciliation.** An earlier note reported "157/160 full-objective matches" and "158/160 optimal
environment counts before restarts". Those came from a smaller, different run (shallow generator
only, 40 instances per size, seeds `1234+N`): with three orderings 157/160 matched the exact
(environments, packages) objective, and 160/160 matched the environment count; with one ordering
158/160 matched the environment count and 152/160 the full objective. The final campaign above
re-measured on new instances (800, two generators): **greedy3 matches the optimal environment
count on 713/713 and the full objective on 672/713 (94%); greedy1 on 695/713 and 611/713 (86%)**.
The two sets of numbers use different instances and are consistent in direction; the larger run
supersedes the smaller. Note that greedy3 was introduced after looking at greedy1 failures on the
shallow generator, so the shallow numbers for greedy3 are partly in-sample; the `deep` generator
was added later and was not used to design it.

No universal optimality is claimed: the synthetic generators are small (<= 10 roots, 3 to 4
shared packages) and unlike real dependency graphs. The exact solver is limited to 12 units.

## Suite 3: repair vs exhaustive reference

`benchmarks/bench_repair_vs_exhaustive.py`. The reference enumerates every way of keeping or
pinning each root and reports the minimum number of changed roots. Isora's search is complete only
up to `max_changes` (default 2) within the tried version set. Results (generated file): complete
and optimal in every solvable case needing at most two changes on three seeds; two instances
needed three or more changes and were (by design) not found. The generators produce many instances
where a root is unsatisfiable alone or already satisfiable (counted and excluded), so the
effective sample is 227 conflicting instances over three seeds.

## Suite 10: scalability

Isora's own analysis (graph, check, cycles, provenance, diff) is exercised on synthetic layered
graphs of 10 to 10,000 packages with 0% and 5% conflicting edges. The first measurement exposed
O(edges) adjacency scans (10,000-package `check`: 12.5 s; `diff`: 26 s). Adjacency indexes fixed
that (0.6 s and 1.3 s) with identical findings. **Limitation:** the in-memory backtracking resolver
used for tests and synthetic work solves a satisfiable 1,000-package index in about 10 s and times
out on conflicting instances of 100+ packages. Production resolution goes through pip, which does
not have this problem, but nobody should use `IndexResolver` for large synthetic experiments.
Graph depths other than 3 and 10 layers, and higher conflict densities in the analysis suite, were
not measured.

## Suite 7 and 5: runtime and environments

* Isora's remote call costs several times more than a hand-rolled JSON-lines subprocess RPC
  (generated results), because of the reader thread, futures and frame codec. It is a design for
  coarse-grained calls, not millions of tiny ones.
* The shared-memory hand-off showed **no throughput advantage** over the pipe, so it is opt-in
  (`Session(shm=True)`). It is a single extra copy, never zero-copy.
* Environment creation: the first measurement showed pip-backend creation up to 3.9x slower than
  a manual venv+pip loop; discovering pip once per creating interpreter reduced that. The uv
  backend is faster than the manual loop. Cache reuse is sub-millisecond.
### Warm scalar RPC against pyisolate

Both tools loaded two incompatible versions of a generated package from the same
local wheelhouse. Each call sent one integer and returned its absolute value plus the
package version. Calls alternated between the two workers, and the harness checked both
returned values. Isora used `Session` with the uv installation backend. pyisolate 0.10.2
used `SealedNodeExtension.execute_node` with an async node, tensor sharing disabled,
and sandboxing disabled for the generated fixture.

On Linux x86-64 with CPython 3.13.15 and uv 0.13.13, the median of five run medians was
**62.8 µs** for Isora and **597.0 µs** for pyisolate. Run medians ranged from
56.1 to 68.3 µs and 565.4 to 617.5 µs respectively. Each run recorded 2,000 calls per
tool after 100 warm-up calls and alternated tool order between repetitions. The timings
include each public API's dispatch and transport costs, including pyisolate's node
dispatch. They cover warm scalar RPC on one machine. Environment setup, automatic
partitioning, arrays, GPU transport and other runtime modes are outside this measurement.
See the [per-run medians and p99s](../benchmarks/results/pyisolate_scalar_rpc.json).

Reproduce from the repository root with a temporary environment and a local seed
wheelhouse. Downloads occur during setup. The measured workload uses local wheels.

```bash
bench_dir=$(mktemp -d)
uv venv --python 3.13 "$bench_dir/venv"
source "$bench_dir/venv/bin/activate"
uv pip install -e . pip==26.3 pyisolate==0.10.2 packaging==26.4 uv==0.13.13
python -m pip download --only-binary=:all: -d "$bench_dir/wheels" \
  pip==26.3 pyisolate==0.10.2 packaging==26.4 uv==0.13.13
python benchmarks/bench_pyisolate.py --seed-wheels "$bench_dir/wheels" \
  --out "$bench_dir/pyisolate_scalar_rpc.json"
```

## Competitive checks on installed environments

Four commands inspected the same 12 synthetic virtual environments on Linux x86-64
with CPython 3.12.14. The fixture metadata sets the expected verdict. Six
environments were healthy and six had a missing dependency or incompatible
version. Cases cover direct and transitive dependencies, version pins and
ranges, active and inactive environment markers, and an inactive extra.

| Command | Correct fixtures | Correct runs | Median CLI time |
| --- | ---: | ---: | ---: |
| `uv pip check` (0.13.13) | 12/12 | 60/60 | 8.8 ms |
| `pipdeptree --warn fail` (4.2.0) | 12/12 | 60/60 | 58.0 ms |
| `isora check --source installed --json` (0.1.0.dev0) | 12/12 | 60/60 | 101.4 ms |
| `python -m pip check` (26.3.1) | 12/12 | 60/60 | 165.3 ms |

Each check ran five times per environment with tool order shuffled using seed
1234. Time includes process startup, inspection, and each command's rendering.
Fixture setup is excluded. The 60 runs per tool measure timing repeatability
over 12 fixtures. The suite scores the overall health verdict. It does not score
diagnostic detail, active extras, conflicting duplicate distributions, or
metadata corruption. [Raw results and first-run output](../benchmarks/results/competitive_installed_checks.json).

### Paired installed-check optimization

The check now reads installed metadata once per distribution, builds the active
dependency adjacency during its consistency pass, and uses an iterative
strongly connected component traversal for cycles. Project operations outside
the check path load their implementation when called.

On a paired rerun using the same 12 fixtures, Isora's median CLI wall time went
from **85.4 ms to 76.9 ms**, about **10% lower**. All 60 paired JSON reports and exit
codes matched. The paired controls were uv **8.5 ms**, pipdeptree **53.6 ms** and
pip **130.9 ms**. The original unpaired run is reported above.

![Median installed-check times start at zero. Isora improves from 85.4 ms to 76.9 ms, while uv and pipdeptree are faster.](charts/installed_check_comparison.png)

The benchmark accepts `--baseline-wheels` alongside `--support-wheels`. For the
baseline, build Isora's wheel at commit `41c823a` and place it in a separate directory
with the same pip and packaging wheels. Use the optimized source for the other
Isora wheel. [Paired raw timings and report comparisons](../benchmarks/results/competitive_installed_checks_optimized.json).

### Verified repair of a Boto3/Botocore conflict

A project pinned `boto3==1.34.0` and `botocore==1.36.26`. Isora identified both
pins in the conflicting core, relaxed the Boto3 pin, installed the resulting
resolution in a fresh environment, imported both packages and exercised local
S3 region metadata. This selected Boto3 1.36.0 with Botocore 1.36.26. Isora then
applied the change to the temporary project and reran the dependency check.

The offline workflow took **4.59 s** in one run. Diagnosis took **1.96 s**,
finding the repair **1.35 s**, and isolated installation and testing **1.28 s**.
The apply and recheck stage reused the resolution cache and took under **0.01 s**.
This is one deliberately constructed project using public package metadata and
wheels. The test reads bundled metadata and makes no AWS requests.

![Separate timing bars for diagnosing, finding a repair, installing and testing, then applying and rechecking the Boto3 repair.](charts/verified_repair_boto3.png)

Use the runtime wheelhouse described below. Matplotlib 3.11.2 generated both
figures from the raw JSON.

```bash
python benchmarks/competitive/verified_repair.py --wheelhouse "$bench_dir/runtime-wheels" \
  --out benchmarks/results/verified_repair_boto3.json
python -m pip install matplotlib==3.11.2
python benchmarks/plot_competitive.py
```

[Raw repair timings and verification record](../benchmarks/results/verified_repair_boto3.json).

## Pip-default performance on everyday and higher-order workloads

Isora's default installer remains pip. The optimized default leaves bytecode
compilation to first import and inspects the new interpreter and its packages in
one probe. For local find-links directories with no package index, independent
pip resolution queries run concurrently in a pool of up to four workers. The
conflict search consumes their results in the same order, and repair ranking
still uses validated resolutions. Explicit resolve budgets use sequential
candidate evaluation. The optional uv installer also enforces available lock
hashes. See [uv's hash-checking option](https://docs.astral.sh/uv/reference/cli/#uv-pip-install--require-hashes).

The paired run uses three repetitions per case and rotates the order of baseline
Isora, optimized Isora with its default pip installer, and optimized Isora with
the explicit uv installer. Each run has a fresh environment and cache. The uv
resolve-only control receives identical roots and wheels and reports whether
they resolve. Its time covers that verdict. Isora's end-to-end time also covers
diagnosis, repair when needed, installation, and the application smoke test.

- **Add HTTPX** models adding a compatible dependency to a small FastAPI service.
  An in-process HTTP request verifies the response body and generated API schema.
- **Pydantic v2 upgrade** models upgrading Pydantic while keeping an older
  FastAPI pin. The repair keeps the new Pydantic pin and upgrades FastAPI.
  Version 0.100.0 added Pydantic v2 support. [FastAPI release notes](https://fastapi.tiangolo.com/release-notes/#01000).
- **Three-plugin conflict** is a synthetic higher-order case. Every pair can
  install, but the three plugins exclude all available versions of a shared
  dependency. A one-constraint repair upgrades the unprotected plugin and
  the smoke test checks the installed shared version.

| Workload | Baseline Isora, pip | Optimized Isora, pip | Optimized Isora, uv | uv resolve-only |
| --- | ---: | ---: | ---: | ---: |
| Add HTTPX | 2.23 s | 2.07 s | 1.66 s | 44 ms |
| Pydantic v2 upgrade | 5.28 s | 3.93 s | 3.55 s | 42 ms |
| Three-plugin conflict | 3.14 s | 2.20 s | 1.89 s | 38 ms |

Pip-default end-to-end medians fell by **7%**, **25%**, and **30%**, respectively.
For the Pydantic upgrade, conflict diagnosis fell from 2.18 s to 1.64 s, repair
search from 1.16 s to 0.58 s, and the install stage from 0.92 s to 0.54 s.
With explicit uv, the same install stage was 0.15 s. All 27 Isora runs passed
the application smoke test. Per workload, the conflict core, applied requirements
and smoke-test output matched across variants. These are medians from one Linux
machine, using local wheels and small fixture wheelhouses.

![End-to-end times for three workloads, grouped by pip before, pip after, and uv installation option.](charts/repair_workload_comparison.png)

![Fresh install-stage times for the same three workloads and installer configurations.](charts/repair_workload_install.png)

[Raw stage timings, verification records and uv verdicts](../benchmarks/results/repair_workloads_pip_default.json).

### Reproduce the paired workflows

Build and install Isora at commit `c959c0a` in one CPython 3.12 venv and the
optimized build in another. Use pip 26.3.1 and packaging 26.4 in both environments.
Put uv 0.13.13 on PATH for the opt-in and control measurements. The following
prepares the wheelhouse with the recorded versions. The driver adds the
synthetic plugins and records hashes of the input wheels.

```bash
python -m pip download --only-binary=:all: --no-deps -d "$bench_dir/workload-wheels" \
  fastapi==0.99.1 pydantic==1.10.24 starlette==0.27.0 typing-extensions==4.16.0 \
  httpx==0.28.1 httpcore==1.0.9 h11==0.16.0 anyio==4.16.0 certifi==2026.11.20 idna==3.21
python -m pip download --only-binary=:all: --no-deps -d "$bench_dir/workload-wheels" \
  fastapi==0.100.0 pydantic==2.0.3 pydantic-core==2.3.0 annotated-types==0.8.0
"$optimized_python" benchmarks/competitive/repair_workloads.py \
  --baseline-python "$baseline_python" --wheelhouse "$bench_dir/workload-wheels" \
  --out benchmarks/results/repair_workloads_pip_default.json
python benchmarks/plot_competitive.py
```

## Repair after dependencies are already installed

Every run starts with the same set of installed versions in a disposable venv.
The FastAPI workload starts after Pydantic has been upgraded, with the old
FastAPI still installed. The three-plugin workload starts with all three old
plugins installed and a shared dependency that satisfies two of them. The
healthy FastAPI/HTTPX app serves as a no-repair control. Venv creation, the
initial package installation and downloads are outside the timer.

The clock starts before the installed-state check and ends after the repair was
applied in place, `pip check` passed, and the same application smoke test passed.
The timing includes the replacement install when needed. Each repair updates the
temporary project manifest. The three tools receive the same protected pins
and available local wheels.

The pip and uv rows use a shared rule written for this benchmark. It relaxes
one unprotected root pin at a time in manifest order and installs the first
resolvable candidate. The rule uses each tool's own resolver and installer.
Isora uses its own search and ranking, with the installed packages as its
reference and pip as its installer. The rule is particularly effective here
because both broken cases can be repaired by relaxing the first eligible pin.
A failed multi-edit search by that rule would describe the rule's limit.

| Scenario | pip + rule | uv + rule | Isora |
| --- | ---: | ---: | ---: |
| Healthy FastAPI app, check and test | 0.99 s | 0.89 s | 1.00 s |
| Repair installed FastAPI after a Pydantic 2 upgrade | 1.68 s | 0.91 s | 3.77 s |
| Repair the installed three-plugin conflict | 1.03 s | 0.36 s | 2.71 s |

Times are the median of three rounds on Linux with CPython 3.12.14 and local
wheels. Tool order rotates between rounds. All 27 runs passed the smoke test and
each workload ended with identical installed versions, root requirements, and
smoke-test outputs across tools. For the two conflicts, detection plus choosing
a repair took **0.72 s / 0.64 s** with pip, **0.05 s / 0.05 s** with uv, and
**2.81 s / 2.27 s** with Isora. Isora spends longer generating and ranking
candidate plans for these fixtures.

![Repair and test time after all dependencies are already installed.](charts/installed_repair_comparison.png)

Reproduce with the FastAPI wheelhouse above. Pass a second directory containing
one wheel each for the current Isora build, packaging 26.4 and pip 26.3.1.
The initial seed environments are prepared with uv outside the timer.

```bash
python benchmarks/competitive/installed_repair.py --wheelhouse "$bench_dir/workload-wheels" \
  --support-wheels "$bench_dir/check-wheels" --out benchmarks/results/installed_repair_comparison.json
```

[Raw installed inventories, per-stage timings and smoke-test outputs](../benchmarks/results/installed_repair_comparison.json).

## Repair complexity and coverage

This suite uses a deterministic in-memory resolver with two fixture families and
known minimum repairs. It separates the number of roots in a conflict from the
number of changes needed to repair the project.

| Fixture family | Tested range | Default single-environment repair | With a larger edit limit |
| --- | --- | --- | --- |
| Higher-order conflict | 2–16 roots in the same conflict | One verified root change at every tested size | One edit already suffices |
| Independent conflicts | 1–6 disjoint conflicts | One or two changes found for the first two sizes. No single-environment plan for sizes 3–6. | Verified plans with the expected 3, 4, 5 and 6 changes |

The higher-order generator makes every strict subset satisfiable. The reported
core size matched the known size in every fixture. Under the default
minimum-cardinality search budget, Isora certified the minimum through the
four-root fixture. At the larger tested sizes it returned the full core
without that certificate.

The independent-conflict generator protects one root in each pair. Each pair
forces its own unprotected root to change. Raising `max_changes` increases
the candidate search cost. Six changes required **491 resolver calls** in this
suite, compared with **49** for three changes. The 16-root higher-order
fixture used **65** resolver calls for repair. Partitioning also produced two
resolver-verified environments in every fixture. These are synthetic reach and
search-effort measurements. The in-memory timings apply to this resolver and
fixture set.

![Resolver calls as the required edit count grows, with default-limit cases marked where no single-environment plan was found.](charts/repair_complexity.png)

```bash
python benchmarks/competitive/repair_complexity.py --out benchmarks/results/repair_complexity.json
python benchmarks/plot_competitive.py
```

[Raw complexity results and resolver call counts](../benchmarks/results/repair_complexity.json).

## First-valid repair search against uv-based workflows

The `--first-valid` path tries one relaxation of editable constraints, retains
the original constraints already satisfied by the chosen versions, then resolves
the resulting requirements again. The default ranked path remains available and
now visits each rewritten requirement set once during deeper search. The
shortcut retains protected pins and falls back to the ranked path when it
cannot find a plan inside the edit limit. Its output is the first validated
repair from the shortcut.

The comparison uses synthetic wheel metadata with independent conflicts and
unrelated pinned roots. Both uv controls can relax up to the same number of
root constraints. One enumerates subsets in increasing size. The other uses
the same relax-and-restore shortcut as Isora. These are scripted workflows
using uv's resolver. Three repetitions rotate the execution order. Each result
passed an independent pip resolution or an installed-environment check and
returned the same pins across workflows.

| Fixture | Isora first-valid + pip | uv enumeration | uv with same shortcut |
| --- | ---: | ---: | ---: |
| 1 edit, 2 direct requirements | 0.46 s | 0.017 s | 0.026 s |
| 3 edits, 10 direct requirements | 0.70 s | 0.55 s | 0.027 s |
| 4 edits, 14 direct requirements | 0.71 s | 3.41 s | 0.029 s |
| Same 4-edit fixture, apply and verify in preinstalled environment | 1.45 s | 3.76 s | 0.37 s |

On the 4-edit fixture Isora made **3** pip resolver calls and the uv enumeration
made **386** uv resolver calls. With the same shortcut, uv made **3** calls and
finished sooner. The installed run starts with the same broken pins and times
the search, package replacement, `pip check`, and imports. Environment setup,
initial package installation, and downloads are excluded. Isora installs with pip.

![Three repair-search timings per synthetic fixture, including uv with the same shortcut.](charts/repair_search_comparison.png)

The extended [complexity sweep](../benchmarks/results/repair_complexity_first_valid.json)
validated first-valid repairs through **16 independent conflicts requiring 16
root edits** with a matching edit limit and a supplied starting version
reference. These synthetic cases used **two** resolver calls per repair. At
six edits the ranked run still used **491** resolver calls. The sweep
uses an in-memory resolver and times planning rather than package installation.

![Resolver calls versus the minimum number of required root edits. The first-valid line stays at two calls through sixteen edits on the synthetic fixtures.](charts/repair_complexity_first_valid.png)

```bash
python benchmarks/competitive/repair_search_comparison.py --pip-wheel "$pip_wheel" \
  --out benchmarks/results/repair_search_comparison.json
python benchmarks/competitive/repair_complexity.py --include-fast \
  --out benchmarks/results/repair_complexity_first_valid.json
python benchmarks/plot_competitive.py
```

Use the same CPython 3.12 and uv 0.13.13 setup as the installed-workload
comparison. The optional pip wheel is pip 26.3.1 and enables the preinstalled
4-edit case. [Raw search times, resolver counts and verified pins](../benchmarks/results/repair_search_comparison.json).

### Faster first-valid search on a local wheelhouse

The fast path can run the initial and relaxed pip resolutions together for
local find-links directories. A relaxed solution can serve as a validation
witness for the final requirements when the only restored active constraints
are exact pins on the stable versions pip already selected. The shortcut
preserves markers, extras, selected artifacts and dependency edges. Range pins
and other cases without that witness use the normal resolver. The apply step
still resolves the edited manifest.

These are five paired runs per fixture with separate cold Isora processes,
the same local wheels, and pip 26.3.1. The before build is commit `96294df`.
Every run in the benchmark independently re-resolved the returned plan with
pip after timing, and all selected pins and changed roots matched.

| Required edits | Isora before | Isora after | uv with same shortcut |
| --- | ---: | ---: | ---: |
| 1 | 526 ms | 338 ms | 28 ms |
| 3 | 772 ms | 336 ms | 29 ms |
| 4 | 776 ms | 340 ms | 28 ms |

With four edits, the median search time fell by **56%** and pip resolution
calls fell from **3 to 2**. The single-edit case also used two calls before the
change, so its improvement comes from combining independent subprocess runs.
The measured interval covers repair search, including candidate validation.
It excludes environment setup, installation, and the independent benchmark
cross-check.

![Cold repair search shows lower Isora latency on all three fixtures, with uv remaining fastest.](charts/first_valid_latency.png)

Use the same tool versions as the previous offline suite. Build and install
the baseline and optimized Isora wheels in separate environments. Run the
driver from the optimized environment with uv on PATH.

```bash
"$optimized_python" benchmarks/competitive/first_valid_latency.py \
  --baseline-python "$baseline_python" --out benchmarks/results/first_valid_latency.json
python benchmarks/plot_competitive.py
```

[Raw timings, resolver calls and returned pins](../benchmarks/results/first_valid_latency.json).

## Version isolation against Depfix

Each tool ran each workload in a fresh CPython 3.12.14 host process, using
the same local wheelhouse. The probes alternated old/new/old/new and checked
versions and returned values. Isora used subprocess workers. Depfix 0.12.7 used
its default import strategy with a temporary loopback HTTPS index. The Boto3
probe reads bundled S3 endpoint metadata and makes no AWS calls.

| Workload | Isora | Depfix |
| --- | --- | --- |
| Two generated consumers require different versions of a shared pure-Python dependency | Correct transitive version on every call | Same |
| Boto3 1.34.0 and 1.36.0 with Botocore 1.34.162 and 1.36.26 | Correct versions and S3 region data on every call | Same |
| NumPy 1.26.4 and 2.2.0 in one host application | Both versions returned the expected sum on alternating calls | Loaded 1.26.4, then rejected 2.2.0 with `SharedImportConflictError` |

The NumPy result exercises Depfix's documented one-native-version-per-process
policy. These checks measure correctness for three workloads. They do not measure
latency or compare Depfix to Isora when each library is used with separate host processes.
[Raw results and wheel hashes](../benchmarks/results/competitive_version_isolation.json).

### Reproduce both comparisons

Use a temporary CPython 3.12 virtual environment on Linux with uv and OpenSSL.
Download the wheels ahead of time. The benchmarks install only from local wheels
and the isolation benchmark creates its own temporary certificate authority,
trusted only by its child processes.

```bash
bench_dir=$(mktemp -d)
uv venv --python 3.12 --seed "$bench_dir/venv"
source "$bench_dir/venv/bin/activate"
uv pip install -e . build pip==26.3.1 packaging==26.4 uv==0.13.13 pipdeptree==4.2.0 depfix==0.12.7 numpy==2.2.0
python -m build --wheel --outdir "$bench_dir/check-wheels"
python -m pip download --only-binary=:all: --no-deps -d "$bench_dir/check-wheels" pip==26.3.1 packaging==26.4
python benchmarks/competitive/installed_checks.py --support-wheels "$bench_dir/check-wheels" \
  --out "$bench_dir/competitive_installed_checks.json"

python -m pip download --only-binary=:all: --no-deps -d "$bench_dir/runtime-wheels" \
  boto3==1.34.0 botocore==1.34.162 s3transfer==0.9.0 jmespath==1.1.0 \
  python-dateutil==2.9.0.post0 six==1.17.0 urllib3==2.8.0 numpy==1.26.4
python -m pip download --only-binary=:all: --no-deps -d "$bench_dir/runtime-wheels" \
  boto3==1.36.0 botocore==1.36.26 s3transfer==0.11.3 numpy==2.2.0
python benchmarks/competitive/version_isolation.py --wheelhouse "$bench_dir/runtime-wheels" \
  --out "$bench_dir/competitive_version_isolation.json"
```

## Suite 9 and 6: CLI and matrix

CLI startup compares process launch cost only (the tools do different work). Isora's import cost
is visible in `isora doctor`/`check`, which load the resolver stack. The matrix comparison with
tox covers only the overlap (create environment per cell, install pins, run a command); tox is a
far more general tool. nox was benchmarked on the same two-cell workload (one parametrized `venv` session; `-R` for the warm run).

## Competitive verdict comparison

See the generated results. Protocol: same pinned roots, same Python, wheels-only and date cutoff
where the tool supports it; pip-compile can only run for its own Python and could not be
configured for date cutoffs the same way; Poetry has neither date cutoff nor wheels-only mode and
is compared on today's index. Disagreements are not automatically Isora errors: different tools
treat yanked releases, pre-releases, sdist metadata and markers differently. **No competing tool
offers explanation cores, ranked repairs or partitioning**, so those capabilities have no
baseline; pip's and uv's messages were compared only by size.

## Reproduce

```bash
python benchmarks/partition_vs_exact.py --per-size 100 --seed 1234
python benchmarks/bench_repair_vs_exhaustive.py --seed 101 --instances 600
python benchmarks/corpus/run_corpus.py --split dev --jobs 4          # needs network; ~35 min
python benchmarks/corpus/run_corpus.py --split heldout --jobs 4
python benchmarks/competitive/verdicts.py --results benchmarks/results/corpus_dev_v3.json \
    --out benchmarks/results/competitive_verdicts_dev_v3.json         # needs /tmp/competitors venv
benchmarks/run_timing_suite.sh 4 1500                                 # waits for a quiet machine
python benchmarks/bench_scaling.py --label scaling --skip-analysis-resolver
python benchmarks/summarize.py && python benchmarks/make_charts.py
```
The competitor venv: `uv venv /tmp/competitors && uv pip install --python /tmp/competitors/bin/python
pip pip-tools pipdeptree poetry tox nox pyisolate`.
