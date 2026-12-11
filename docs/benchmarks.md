# Benchmarks: methodology, interpretation and status

Numbers live in [benchmark-results.md](benchmark-results.md), generated from the raw files in
`benchmarks/results/` by `python benchmarks/summarize.py`. This page explains what was measured,
how to reproduce it, and what can and cannot be concluded. Raw data, scripts and the corpus are
in `benchmarks/`; nothing here was published outside this private repository.

## Evidence for competitive claims

The evidence supports claims about specific Python dependency workflows.
Use the closest comparison below when describing a result. Figures from
different rows use different fixtures and timing boundaries.

| Capability | Observed result | Scope and remaining evidence |
| --- | --- | --- |
| Explain real conflict reports | Minimal cores rechecked in 32 of 32 reproduced held-out conflicts | Only 32 of 90 reports reproduced as conflicts. The evaluator used pip for both resolution and rechecking. [Held-out report](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/corpus_heldout_v3_summary.txt) |
| Repair real conflict reports | 29 of 32 reproduced held-out conflicts yielded a resolver-valid repair | The roots were reconstructed. Application behavior and maintainers' preferred fixes were outside the corpus evaluation. [Corpus protocol](https://github.com/lmwmason/Isora/blob/main/benchmarks/corpus/README.md) |
| Verify a repair at runtime | A Boto3/Botocore repair passed an isolated import and bundled S3 metadata test in a 4.59 s workflow | One constructed project using public wheels. Broader application-level comparisons are pending. [Verified repair](#verified-repair-of-a-boto3botocore-conflict) |
| Find a repair with several necessary edits | Four edits took 8.26 ms with Isora and 30.70 ms with uv using the same strategy. At 16 edits the medians were 34.41 ms and 37.39 ms | Generated local wheels. pip independently rechecked the pins. [Local repair comparison](#in-process-resolution-against-a-local-wheelhouse) |
| Find an application-verified repair on public wheels | Isora led the one-edit Boto3 and FastAPI planning comparisons, and both repaired applications passed offline probes | Two previously known conflicts with fixed wheel inventories. The probes and installation were outside the planning timer. [Public wheel repairs](#paired-repair-planning-on-public-wheels) |
| Resolve repeated requests with markers and extras | 40.59 ms for 64 distinct Isora queries and 1,107.63 ms for uv | Isora reused one snapshot and uv launched a subprocess for each query. [Repeated marker workload](#reusing-marker-evaluations) |
| Partition incompatible dependencies | The greedy algorithm matched the exact environment count on 713 of 713 solvable synthetic cases. Partitioning succeeded on 27 of 32 reproduced held-out conflicts | The exact reference used small generated graphs. The held-out corpus had only singleton and pairwise cores. [Partitioning benchmark](#suite-4-partitioning-final-algorithm-and-reconciliation-of-earlier-figures) |
| Run incompatible versions | Isora ran two NumPy versions with alternating calls in one host application. Warm scalar RPC took 62.8 µs with Isora and 597.0 µs with pyisolate | The Depfix correctness comparison and pyisolate latency benchmark used distinct workloads. [Version isolation](#version-isolation-against-depfix) and [scalar RPC](#warm-scalar-rpc-against-pyisolate) |
| Resolve a large wheelhouse on first use | With 960 wheels, the default Python reader took 38.11 ms and uv 21.76 ms. With the opt-in native reader Isora led at 160 and 480 wheels and tied uv at 960 | Generated local wheels and matching pins. [First-use comparison](#reusing-validated-version-objects) |
| Inspect an installed environment | Isora and uv got all twelve fixture verdicts right. uv had the lower CLI latency | CLI timings include process startup. [Installed checks](#competitive-checks-on-installed-environments) |

An overall ranking should score the tools on equivalent dependency
workflows. Measure correctness, the range and difficulty of problems
each tool can solve, time and memory, and the quality of independently
verified repairs. Publish the fixture selection, scoring rule, and
configurations so the results can be reproduced across real projects.
Important gaps include current-index and source build workflows,
application-level verification at scale, and cross-platform performance.
uv's documented universal resolution and source-build support define
additional comparison workloads beyond the local-wheel tests.
[uv resolution documentation](https://docs.astral.sh/uv/concepts/resolution/)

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
| 9 | CLI startup and resources | **Run** (interleaved sampling, vs pip, uv, pipdeptree, pip-compile, Poetry, tox, nox) |
| 10 | Scalability | **Run** for Isora's analysis (10 to 10,000 packages, with an optimization loop) and for the in-memory resolver (which does **not** scale) |
| 11 | Repair an already installed environment | **Run**: [in-place timings](#repair-after-dependencies-are-already-installed) with Isora and fixed repair rules using pip or uv |
| 12 | Repair complexity and coverage | **Run**: [known-answer fixtures](#repair-complexity-and-coverage) vary the size of a higher-order conflict and the minimum changes needed across independent conflicts |
| 13 | Fast repair search against uv | **Run**: [paired local-wheel comparisons](#first-valid-repair-search-against-uv-based-workflows) include both candidate enumeration and the same shortcut using uv |

Not done and therefore not claimed: Windows/macOS benchmark measurements (tests do run there in CI),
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
packages) of the three. `exact` uses branch-and-bound over restricted-growth assignments.
The published run used a 12-unit limit. The current implementation supports up to 16 units
and both strategies try the complete set first. Benchmark: seed `1234`, per-instance RNG `Random(f"{seed}/{generator}/{n}")`, generators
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
shared packages) and unlike real dependency graphs.

**Full-set fast path.** In a local, offline wheelhouse with eight independent single-version
roots, three fresh-resolver runs per strategy produced these medians. The comparison is against
the previous Isora partitioner at commit `b0c6354` on the same machine with CPython 3.13.

| Strategy | Prior pip calls | Current pip calls | Prior median | Current median |
|---|---:|---:|---:|---:|
| Greedy | 21 | 1 | 5.023 s | 0.244 s |
| Exact | 15 | 1 | 3.657 s | 0.323 s |

On 180 synthetic inputs from the shallow and deep generators (30 instances for each generator
and size in {4, 8, 12}, seeds 0–29, `explain=False`), the two exact implementations agreed on
every objective and on which inputs had unresolvable roots. For sizes 8 and 12, elapsed time by generator and size
was within 5% of the previous implementation in this run.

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
See the [per-run medians and p99s](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/pyisolate_scalar_rpc.json).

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
metadata corruption. [Raw results and first-run output](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/competitive_installed_checks.json).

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
Isora wheel. [Paired raw timings and report comparisons](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/competitive_installed_checks_optimized.json).

### Installed check without resolver startup

A paired offline run on CPython 3.13.15 compared the previous checkout,
the updated checkout, and uv 0.12.19. Both checkouts used the same installed
wheel metadata and Packaging 26.4. Isora ran with `check --source installed
--json`. The twelve fixtures above ran five times each, and a separate
environment with 200 standalone fixture packages ran in separate 5- and 21-round batches. Both Isora
versions produced identical JSON and exit status for every pair.

| Workload | Previous Isora median | Updated Isora median | uv median |
| --- | ---: | ---: | ---: |
| Twelve health-check fixtures | 83.17 ms | 76.92 ms | 8.67 ms |
| 200 standalone packages, 5 rounds | 114.36 ms | 90.21 ms | 13.76 ms |
| 200 standalone packages, 21 rounds | 98.46 ms | 99.65 ms | 15.45 ms |

The 200-package results varied across batches, so this run did not establish
a speedup for environments with many standalone packages.

In a separate in-process benchmark, 5,000 consumers all required
`common>=1,<2`, and the installed resolution pinned `common==1.6`.
The median of nine checks fell from 50.73 ms to 11.36 ms. The check reuses
parsed requirements within one invocation. The in-process timing excludes
Python startup and installed metadata discovery.

#### Reusing checks for shared installed dependencies

The checker now reuses marker, package lookup, and version evaluations
for identical dependency declarations with the same active extras.
It still builds every graph edge and reports findings for each consumer.

| Workload | Previous Isora | Current Isora | uv |
| --- | ---: | ---: | ---: |
| In process, 5,000 consumers of one marked requirement | 32.46 ms | 3.75 ms | — |
| In process, 5,000 consumers with distinct unmarked requirements | 67.41 ms | 73.17 ms | — |
| Installed CLI, 500 consumers of one marked requirement | 116.75 ms | 117.48 ms | 21.06 ms |

Medians of 21 interleaved runs on CPython 3.13.15. The shared requirement
was `bench-lib>=1,<2; python_version >= "3.10"` with version 1.5 installed.
The distinct fixture used 5,000 different target names at version 1.5,
each with a `>=1,<2` constraint. The CLI fixture used generated wheels
and uv 0.12.19. Both Isora versions returned identical findings in memory
and identical JSON and exit status on the CLI. The shared edge path
improved substantially, the distinct-edge control was slower, and the
CLI measurements showed no material speedup.

#### Reading ordinary installed metadata directly

For an installed distribution backed by a path, the checker now reads
simple ASCII METADATA headers directly. Folded or unusual headers,
custom distribution providers, and legacy dependency files continue
through the standard metadata adapter.

| Installed CLI workload | Previous Isora | Current Isora | uv |
| --- | ---: | ---: | ---: |
| Twelve health-check fixtures, five runs each | 85.38 ms | 82.67 ms | 9.36 ms |
| 500 consumers of one marked dependency, 15 runs | 100.94 ms | 85.82 ms | 20.76 ms |

Medians of interleaved runs on CPython 3.13.15 and uv 0.12.19, including
process startup and rendering. The dense fixture uses the same generated
wheel metadata as the preceding test. Both Isora builds returned identical
JSON and exit status in every run. uv returned the expected health verdict
on every run. This comparison scores verdicts and latency. Isora also
reports individual findings and checks additional conditions.

#### Interpreter startup in installed-environment checks

The existing Isora CLI took 94.54 ms and uv 0.12.19 took 12.19 ms
to check the same healthy development environment. Launching the same
CPython 3.13.15 interpreter with `-c pass` took 16.26 ms. These are
separate medians from 31 interleaved subprocess runs with captured
output, and every command exited with status zero. The empty process
measures the ordinary interpreter launch in this environment.

An experimental parser that registered only the selected `check`
subcommand produced identical output and exit codes in twelve CLI
scenarios. Its installed-check median was 95.48 ms. The experiment
showed no speedup and the parser change was discarded.

#### Native installed-wheel inventory experiment

A Rust prototype enumerated names and versions from ordinary
`.dist-info/METADATA` files in a supplied site-packages directory. Its
output matched the Python inventory for every run in both environments.
The probe bypasses Python startup as well as interpreter and path
discovery. It is an inventory measurement and performs no dependency
checks.

| Environment | Installed distributions | Rust inventory | Empty Python process | Full uv check |
| --- | ---: | ---: | ---: | ---: |
| Development environment | 55 | 1.58 ms | 14.83 ms | 11.84 ms |
| Generated shared-dependency environment | 507 | 4.35 ms | 12.03 ms | 22.60 ms |

Medians of 31 interleaved subprocess runs, including process startup
and captured output, using rustc 1.100.0, CPython 3.13.15, and uv
0.12.19. The OS file cache was not cleared. The uv timings are for a
larger workload and serve as a latency target for a future complete
native check. Delaying additional Python imports was also tested on the
development environment. The installed-check median was 87.68 ms before
and 89.32 ms after across 41 interleaved runs, so that change was discarded.

```bash
rustc -O benchmarks/competitive/installed_metadata_scan.rs -o /tmp/isora-installed-scan
/tmp/isora-installed-scan "$(python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
```

#### Native dependency checks with a supplied environment

The native benchmark uses [PEP 508 requirement and marker parsing](https://docs.rs/pep508_rs/0.9.2/pep508_rs/)
and PEP 440 version comparisons. It checks one supplied site-packages
directory against a supplied marker environment. It reports missing
packages, unmet version constraints, and incompatible Requires-Python.
Legacy layouts and unsupported header formats return an error. The
initial version reported individual findings. The current prototype
also detects strongly connected components and emits `isora.check/1`
reports for supported inputs. This supplied-context run does not time
interpreter discovery or project configuration.

| Workload | Rust prototype | Isora CLI | uv pip check |
| --- | ---: | ---: | ---: |
| Twelve health-check fixtures | 1.61 ms | 107.09 ms | 9.43 ms |
| 500 consumers of one marked dependency | 5.88 ms | 122.64 ms | 25.58 ms |

Medians of 11 interleaved runs per environment on CPython 3.13.15,
rustc 1.100.0, and uv 0.12.19. All three tools returned the expected
health verdict in all 154 runs per tool across the 14 environments.
The native and Python Isora reports matched as JSON objects in every
run, including an additional two-package cycle and self-cycle fixture
outside the timing table. Both checks return success for a cycle alone,
while the Isora reports include inferred cycle findings. The Rust unit
test also exercises a 10,000-node graph without recursive traversal.
The fixture runner collects the marker context and installation path
before timing. The timed measurements include subprocess startup and
captured output. The uv and Isora timings include their interpreter
and path discovery costs. The fixture supported one known site-packages
directory per environment, with ordinary wheels.

```bash
cargo build --locked --release --manifest-path benchmarks/competitive/native_installed_check/Cargo.toml
python benchmarks/competitive/native_installed_checks.py \
  --binary benchmarks/competitive/native_installed_check/target/release/isora-native-check-bench \
  --support "$bench_dir/support-wheels" --reps 11 --out /tmp/native-installed-checks.json
```

Use a support wheel directory containing Packaging 26.4. The measured
run also contained Hatchling 1.33.0, Pathspec 1.1.1, Pluggy 1.7.0,
Tomlkit 0.15.3, and Trove Classifiers 2026.9.21.13.
[Full-report raw samples](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/native_installed_checks_full_report.json)
and [initial findings-only samples](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/native_installed_checks.json).

#### Native installed checks with venv discovery

The experimental executable also accepts a path to a Linux x86-64
CPython virtual environment's Python executable. For supported layouts,
it reads `pyvenv.cfg`, checks the linked interpreter and project metadata,
locates site-packages, and derives the marker environment on every timed
invocation. It emits the complete `isora.check/1` object. Unrecognized
layouts, custom search paths, extra project configuration, or metadata
the prototype cannot parse fall back to the installed Python CLI.

| Workload | Rust with discovery | Isora CLI | uv pip check |
| --- | ---: | ---: | ---: |
| Twelve health-check fixtures | 1.68 ms | 99.03 ms | 9.08 ms |
| 500 consumers of one marked dependency | 5.96 ms | 110.74 ms | 24.48 ms |

Medians of 11 interleaved runs per environment. This run installed the
same Isora wheel and Packaging 26.4 in each generated venv, and all
commands received the target interpreter path. No marker file or
site-packages path was supplied to the native process. The benchmark
requires native execution, so it fails on an unexpected fallback. The
Rust and Python Isora JSON objects and exit codes matched across 154
runs in 14 environments. The cycle fixture is outside the timing table.
Separate smoke checks verified fallback on project configuration and
on a `.pth` file.

The measured fast path is limited to symlinked stdlib venvs using a
recognized managed CPython layout and a simple project manifest. These
measurements use the benchmark executable. The distributed Isora CLI
continues to use the Python implementation.

```bash
python benchmarks/competitive/native_installed_checks.py \
  --binary benchmarks/competitive/native_installed_check/target/release/isora-native-check-bench \
  --support "$bench_dir/support-wheels" --discover --reps 11 \
  --out /tmp/native-installed-discovery.json
```

Use the release build command above and put the current Isora wheel
and Packaging 26.4 in the support directory. [Raw samples](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/native_installed_checks_discovery.json).

#### Launching the installed check as the isora command

When built as an executable named `isora`, the prototype can use the
Python interpreter alongside it or in the active virtual environment.
It handles `isora check --source installed` and the JSON form natively
on supported layouts. It passes other commands and arguments to the
existing Python CLI. The packaged wheel still installs the regular
Python entry point.

| Workload | Rust isora launcher | Python Isora CLI | uv pip check |
| --- | ---: | ---: | ---: |
| Twelve health-check fixtures | 1.73 ms | 99.14 ms | 9.32 ms |
| 500 consumers of one marked dependency | 5.91 ms | 122.57 ms | 28.59 ms |

Medians of 11 interleaved runs per environment. The harness installs
the launcher into disposable stdlib virtual environments containing
Isora and Packaging. The Rust command receives the ordinary CLI
arguments without an explicit interpreter or context. It is required
to complete natively for every timed run. Its JSON text and exit
status matched the Python command across 154 runs in 14 environments.
Separate checks matched stdout, stderr, and status for nine scenarios
covering human and JSON output, help, version, invalid arguments,
and fallback for project options and configuration.

```bash
python benchmarks/competitive/native_installed_checks.py \
  --binary benchmarks/competitive/native_installed_check/target/release/isora-native-check-bench \
  --support "$bench_dir/support-wheels" --launcher --reps 11 \
  --out /tmp/native-installed-launcher.json
```

For a local opt-in trial, use the release build above, install Isora
in an eligible stdlib venv, activate it, and put the launcher in a
separate directory:

```bash
install -Dm755 benchmarks/competitive/native_installed_check/target/release/isora-native-check-bench \
  "$bench_dir/native-bin/isora"
"$bench_dir/native-bin/isora" check --source installed --json
```

[Raw launcher samples](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/native_installed_checks_launcher.json).

#### Installing the Linux native wheel

Setting `ISORA_NATIVE_WHEEL=1` during a standard wheel build compiles
the Rust launcher and installs it as the normal `isora` command. The
wheel also contains the Python package for fallback and library use.
The opt-in wheel is tagged `linux_x86_64` and tested on the build host.
An ordinary build still produces the portable Python wheel, and the
source archive includes the native build inputs.

| Workload | Installed native wheel | Python CLI from the same wheel | uv pip check |
| --- | ---: | ---: | ---: |
| Twelve health-check fixtures | 1.66 ms | 80.06 ms | 9.14 ms |
| 500 consumers of one marked dependency | 6.24 ms | 100.25 ms | 23.55 ms |

Medians of 11 interleaved runs per environment using the installed
command, with no benchmark binary copied over it. All 154 native runs
matched the Python JSON text and exit status across 14 environments.
Every comparison used the same installed set. The timed native runs
were required to stay on the native path. The eligibility limits from
the discovery benchmark still apply. A separate pip installation
verified the executable, help, version, and configuration fallback.

```bash
ISORA_NATIVE_WHEEL=1 python -m build --wheel --outdir "$bench_dir/native-wheels"
python -m pip download --only-binary=:all: --no-deps -d "$bench_dir/native-wheels" packaging==26.4
python benchmarks/competitive/native_installed_checks.py \
  --support "$bench_dir/native-wheels" --native-wheel --reps 11 \
  --out /tmp/native-installed-wheel.json
```

[Raw wheel-install samples](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/native_installed_checks_wheel.json).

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

[Raw repair timings and verification record](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/verified_repair_boto3.json).

### Paired repair planning on public wheels

All methods received the same roots, one protected package, the same
local wheels, and a limit of one changed requirement. Isora ran
`first_valid` with its in-process wheelhouse or pip backend. The uv
baseline used the relax-and-validate strategy in the same benchmark
harness. Isora's timing includes constructing the resolver and, for the
wheelhouse backend, reading and hashing the files. uv's timing includes
starting its subprocesses. Isora received the original direct pins as a
scoring reference. Installation, independent pip resolution, and
application tests were outside the planning timer.

| Conflict | Isora wheelhouse | Isora with pip | uv relax and validate |
| --- | ---: | ---: | ---: |
| Boto3 1.34.0 with protected Botocore 1.36.26 | 25.09 ms | 284.76 ms | 31.83 ms |
| FastAPI 0.99.1 with protected Pydantic 2.0.3 | 8.22 ms | 321.88 ms | 30.68 ms |

Medians of nine runs per method in rotating order on CPython 3.12.14,
pip 26.3.1, and uv 0.12.19. All methods found the same one-root edit and
returned the same pins in every run. A separate pip resolution reproduced
the pins. Installed probes exercised Boto3's bundled S3 region metadata
and a FastAPI request with Pydantic response serialization and OpenAPI
generation. These are two curated offline cases with public packages.
They measure repair planning with fixed wheel inventories.

Use CPython 3.12 for these wheels. Download the Boto3 inputs below and
use the two download commands under [Reproduce the paired workflows](#reproduce-the-paired-workflows)
to prepare `workload-wheels` for FastAPI. The raw results record exact
archive hashes, pins, and timings.

```bash
python -m pip download --only-binary=:all: --no-deps -d "$bench_dir/boto" \
  boto3==1.34.0 botocore==1.34.162 s3transfer==0.9.0
python -m pip download --only-binary=:all: --no-deps -d "$bench_dir/boto" \
  boto3==1.36.0 botocore==1.36.26 s3transfer==0.11.3 \
  jmespath==1.1.0 python-dateutil==2.9.0.post0 six==1.17.0 urllib3==2.8.0
python benchmarks/competitive/public_wheel_repair.py --case boto \
  --wheelhouse "$bench_dir/boto" --out /tmp/public-boto.json
python benchmarks/competitive/public_wheel_repair.py --case fastapi \
  --wheelhouse "$bench_dir/workload-wheels" --out /tmp/public-fastapi.json
```

[Boto3 raw results](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/public_wheel_repair_boto.json)
and [FastAPI raw results](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/public_wheel_repair_fastapi.json).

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

[Raw stage timings, verification records and uv verdicts](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/repair_workloads_pip_default.json).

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

### Resolution against the live PyPI index

`benchmarks/competitive/native_remote` is a prototype Rust resolver for the
PyPI simple JSON API. It reads PEP 658 wheel metadata, fetches project pages
and the newest release's metadata in parallel threads, and backtracks with
conflict-directed backjumping. It handles extras, markers, yanked files,
`Requires-Python` and wheel tags (supplied by the Python driver). It does
not build source distributions or use wheels without separate metadata. It
exits with status 2 for anything it cannot handle. It is not connected to
the Isora CLI. The Python API class `isora.resolver.RemoteResolver` runs it when
`ISORA_REMOTE_RESOLVE` names the built program and the request is the default PyPI
index for the running interpreter. Any other request, and any failure of the program,
goes to pip, so a genuine conflict is still reported by pip. The default path uses pip.

An optional on-disk cache follows HTTP semantics. A project page is reused
without a request until the `max-age` the server granted expires, then
revalidated with its ETag. Release metadata is keyed by file URL, which
contains the content hash. A compact list of the filtered releases is
stored per ETag and wheel-tag set, so a warm run does not parse the large
JSON page again.

| Roots | pip, cold (ms) | Native, cold (ms) | uv, cold (ms) | Native, warm (ms) | uv, warm (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| requests | 459 | 184 | 245 | 3 | 11 |
| flask | 393 | 184 | 223 | 4 | 10 |
| fastapi+httpx | 1,052 | 336 | 419 | 5 | 14 |
| boto3 | 714 | 271 | 348 | 8 | 12 |
| pandas+scikit-learn | 764 | 260 | 324 | 4 | 11 |
| uvicorn[standard] | 618 | 252 | 298 | 4 | 12 |
| django+drf | 381 | 127 | 234 | 4 | 10 |
| jupyterlab | 2,001 | 443 | 590 | 10 | 16 |
| tensorflow | 1,664 | 372 | 544 | 5 | 15 |
| sqlalchemy+alembic | 597 | 212 | 289 | 4 | 12 |
| pytest-plugins | 1,101 | 260 | 294 | 5 | 14 |

Medians of 15 runs in rotating order on the live index (Linux x86-64,
pip 26.3, uv 0.12.19). Cold runs used `uv --no-cache` and no cache for the
prototype. Warm runs followed one untimed pass that filled the caches of
both uv and the prototype, and the pip column is the pip backend's own
cache state. All tools used `--only-binary :all:` semantics. In every run
all three tools chose identical pins. These are resolution times without
installation.

The prototype was faster than uv on all eleven root sets in both
conditions. Network latency dominates the cold runs and moves between
sessions: an earlier nine-run session had uv ahead on `jupyterlab`
(393 ms against 448 ms), so cold margins under about 15% are not
reliable. Warm margins are small in absolute terms (a few milliseconds)
and include process start. Four backtracking root sets (`pytest` with
`pluggy<1.0`, `flask` with `werkzeug<2.2`, and two more) gave the same
pins as uv, and two unsatisfiable sets failed in both tools. These checks
were not timed. Only eleven root sets were tried, with no
repository-scale corpus and no other index. Raw data:
[cold](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/remote_resolution.json) and
[warm](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/remote_resolution_warm.json).

```bash
cargo build --release --locked --manifest-path benchmarks/competitive/native_remote/Cargo.toml
python benchmarks/competitive/remote_resolution.py --reps 15 [--warm] \
  --native benchmarks/competitive/native_remote/target/release/isora-remote-resolve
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

[Raw installed inventories, per-stage timings and smoke-test outputs](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/installed_repair_comparison.json).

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

[Raw complexity results and resolver call counts](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/repair_complexity.json).

### Reusing conflict cores in ranked repair

Guided search now reuses a confirmed conflict core when all its requirements
remain present after an edit. The candidate must already have failed full
resolution before the core guides another edit. Deletion probes also share a
memo across branches.

The same independent-conflict fixtures above were run five times per size
with a fresh cached in-memory resolver and the edit limit set to the known
minimum. The returned ranked plans and costs matched the previous Isora
implementation and were independently re-resolved.

| Required edits | Previous resolver calls | Current resolver calls | Previous median | Current median |
| ---: | ---: | ---: | ---: | ---: |
| 3 | 49 | 37 | 14.39 ms | 10.24 ms |
| 4 | 111 | 69 | 49.65 ms | 28.82 ms |
| 6 | 491 | 209 | 372.02 ms | 138.87 ms |

A separate paired run with three independent conflicts in a local wheelhouse
used pip 26.3 on CPython 3.13. The ranked search went from 12.63 s to 9.50 s,
with pip calls dropping from 49 to 37. The five returned plans matched, and
pip independently resolved each of them outside the timer. This is one
paired run.

The first-valid shortcut that finds a valid plan without deeper search
already bypasses these core probes.

### Removing irrelevant roots in batches

The first stage of conflict explanation and guided repair finds an
inclusion-minimal conflicting set. For larger root lists, it now tries removing
progressively larger consecutive batches after successful deletions. Failed
batch deletions shrink back toward single-root probes. The same sorted
deletion order determines which conflict survives when there are several.

| Root set | Previous calls | Current calls | Previous time | Current time |
| --- | ---: | ---: | ---: | ---: |
| 128 roots, two incompatible and 126 unrelated, in-memory | 128 | 14 | 1.283 s | 0.136 s |
| 12 roots, all part of one higher-order conflict, in-memory | 12 | 12 | 16.4 ms | 17.9 ms |
| 20 roots, two incompatible and 18 unrelated, local pip | 20 | 8 | 5.75 s | 2.33 s |

Each pair returned the same core. In-memory times are medians of seven runs
with fresh resolvers. The local pip result is one paired run on CPython 3.13
with pip 26.3 and generated wheels. The timer covers inclusion-minimal core
extraction. A full explanation can also search for a smaller, disjoint
conflicting set and collect dependency evidence.

In ranked repair, combining batch removal with conflict-core reuse reduced
resolver calls from 69 to 64 on the four-edit fixture and from 209 to 187
on the six-edit fixture. The ranked outputs matched in both comparisons.

## First-valid repair search against uv-based workflows

The `--first-valid` path tries one relaxation of editable constraints, retains
the original constraints already satisfied by the chosen versions, then resolves
the resulting requirements again. The shortcut retains protected pins. If it
fails, the guided search stops at the first valid candidate within the edit limit.
The ranked mode continues to score candidates, and deeper search reuses results
from the single-edit stage in either mode.

On the in-memory regression fixture with two independent conflicts and one
unrelated pin, broad relaxation would require three edits with a two-edit
limit. Against commit `b0c6354`, first-valid fallback reduced resolver calls
from 41 to 21 and returned one validated two-edit plan.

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

The extended [complexity sweep](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/repair_complexity_first_valid.json)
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
4-edit case. [Raw search times, resolver counts and verified pins](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/repair_search_comparison.json).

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

[Raw timings, resolver calls and returned pins](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/first_valid_latency.json).

### Cold repair without starting pins

When no installed or locked pins are supplied, Isora resolves each direct
requirement on its own to build the version-movement reference. For a local
wheelhouse, these independent requests now run through the four-worker pip
batch. Reference construction starts when a validated candidate needs a score
or a partition needs its protected versions checked.

| Independent conflicts | Direct roots | Previous median | Batched median | pip calls in both |
| ---: | ---: | ---: | ---: | ---: |
| 2 | 4 | 1.550 s | 0.827 s | 6 |
| 8 | 16 | 4.870 s | 2.046 s | 18 |

Each conflict used three packages. Plugin A 1.0 required the shared package
at 1.0, plugin A 2.0 required it at 2.0, and protected plugin B 1.0 also
required it at 2.0. Both plugins started pinned at 1.0. Each run called
`repair_roots` with a fresh `CachedResolver(PipResolver(...))`, no `current`,
`first_valid=True`, `include_partition=False`, and `max_changes` equal to the
number of conflicts. Three paired runs per size alternated the old and new
implementations on CPython 3.13. The old implementation included the full-set
partition and first-valid fallback changes described above. Each pair returned
the same plan, cost and pins, and a separate pip run verified the proposed
requirements outside the timer.

### In-process resolution against a local wheelhouse

The Python API can use a `WheelhouseResolver` instead of starting pip for
each query. It snapshots stable, universal wheels and hashes the artifacts.
The extended benchmark compares both implementations of the same first-valid
strategy through 16 independent conflicts. The native resolver timer includes
reading and hashing
the wheelhouse on every run. The timer excludes Python process startup for
the Isora APIs and includes uv process startup for each uv resolver query.

Medians of five paired runs on CPython 3.13.15 and uv 0.12.19:

| Required edits | Direct requirements | Isora wheelhouse | uv with the same strategy |
| ---: | ---: | ---: | ---: |
| 1 | 2 | 2.21 ms | 27.89 ms |
| 3 | 10 | 5.99 ms | 30.90 ms |
| 4 | 14 | 8.26 ms | 30.70 ms |
| 8 | 24 | 18.74 ms | 34.03 ms |
| 16 | 40 | 34.41 ms | 37.39 ms |

```bash
python benchmarks/competitive/repair_search_comparison.py \
  --wheelhouse-only --reps 5 --out /tmp/isora-wheelhouse-competitive.json
```

The `--wheelhouse-resolver` option instead adds the in-process path to the
four-way comparison through four edits.

Each result is independently re-resolved by pip outside the timer.
The tests also compare the selected artifact hashes and dependency metadata
against pip. These timings cover repair planning on pure-Python local wheels.

### Deep chains with a late backtrack

Each generated wheel depends on the next package in a chain. The final
package requires version 1 of the first package, so trying version 2 forces
a backtrack after reaching the final package. Isora and uv selected version 1
of every package in each successful run.

| Chain length | Previous Isora, new snapshot | Current Isora, new snapshot | uv, same paired run |
| ---: | ---: | ---: | ---: |
| 300 | 124.57 ms | 40.21 ms | 29.30 ms |
| 1,500 | Exceeded the Python recursion limit | 202.72 ms | 99.00 ms |

With an existing wheelhouse snapshot, Isora resolved the 300- and 1,500-package
chains in 5.28 ms and 31.30 ms. uv took 27.99 ms and 85.35 ms in that separate
paired run, including its command startup. Values are medians of five runs
on CPython 3.13.15 with uv 0.12.19. Snapshot creation includes wheel metadata
and SHA-256 reads. Wheel generation is outside the timer.

### Fresh wheelhouse scan with parallel readers

Wheelhouse scans now parse bounded wheel headers directly, read small archives
into one buffer, and pass parsed requirements to the resolver. Optional
process workers distribute archive reads and SHA-256 calculations across
cores.

Each timed Isora run constructs a new resolver from the wheel directory,
reads and hashes the wheels, and resolves the same late-backtracking chain
described above. No Isora snapshot is reused. The fixture files were
generated before timing and the OS file cache was left enabled. The uv
measurement includes one `uv pip compile` subprocess per run. These medians
come from 11 interleaved rounds on Linux with CPython 3.13.15 and uv 0.12.19.
All runs selected the same pins.

| Chain length | Isora, serial | Isora, 4 processes | uv |
| ---: | ---: | ---: | ---: |
| 300 | 25.66 ms | 25.57 ms | 29.69 ms |
| 1,500 | 126.18 ms | 86.75 ms | 92.76 ms |

```bash
python benchmarks/competitive/wheelhouse_cold.py \
  --start-method fork --workers 4 --reps 11 --out /tmp/isora-wheelhouse-cold.json
```

This command uses the fork context from a single-threaded Linux driver.
The library defaults to serial scanning. Parallel requests use
spawn unless they explicitly supply a multiprocessing context.

### First-read performance with the default serial reader

Small, ordinary ZIP wheels now use a bounded metadata reader that validates
local headers, member boundaries, and the metadata CRC. Other layouts still
use the general ZIP reader. Both paths hash the full artifact.

The same late-backtracking benchmark was rerun with stored and deflated wheels
in 11 interleaved rounds per compression method. Every measurement starts
with a new Isora snapshot or one uv subprocess, and the selected pins
matched in every case. The OS file cache was left enabled as in the earlier
first-read benchmark.

| Wheels | Chain length | Isora default | Isora, 4 processes | uv |
| --- | ---: | ---: | ---: | ---: |
| Stored | 300 | 15.80 ms | 18.52 ms | 27.85 ms |
| Stored | 1,500 | 76.99 ms | 61.33 ms | 92.84 ms |
| Deflated | 300 | 20.31 ms | 19.92 ms | 30.88 ms |
| Deflated | 1,500 | 82.50 ms | 68.36 ms | 107.44 ms |

Append `--deflated` to the command above to measure compressed wheels.
Wheel generation and compression occur before the timer starts.

### Wide dependency graphs with a late backtrack

A root wheel requires hundreds of packages in one step. The last package
requires version 1 of the root, so the resolver first explores version 2 and
then backtracks. The resolver maintains candidate counts in a priority queue
and updates the affected package when a new constraint arrives. It preserves
candidate-count ordering and the lexical tie break.

| Total packages | Previous Isora, serial | Current Isora, serial | Current Isora, 4 processes | uv |
| ---: | ---: | ---: | ---: | ---: |
| 300 | 56.50 ms | 17.44 ms | 21.77 ms | 24.05 ms |
| 1,500 | 1,100.56 ms | 75.97 ms | 62.29 ms | 78.55 ms |

On the same Linux host with CPython 3.13.15 and uv 0.12.19, the previous
Isora build used seven rounds and the current build used eleven. Timings
include wheelhouse reads and hashing as in the chain benchmark. Every run
selected version 1 for every package.

```bash
python benchmarks/competitive/wheelhouse_cold.py \
  --wide --start-method fork --workers 4 --reps 11 --out /tmp/isora-wheelhouse-wide.json
```

### Repeated resolution against the same snapshot

The wheelhouse resolver retains up to 32 successful results per snapshot,
keyed by the exact ordered requirement strings. A new resolver reads the
directory again. In the 1,500-package wide fixture, eleven repeated
in-process calls took a median of 14.30 ms when bypassing the result cache
and 0.05 ms with a cache hit. The returned requirements, pins, and hashes
matched. This measures repeated calls after the snapshot is built.

### Platform-specific and universal wheels in one directory

For each release the fixture provides both a universal wheel and a wheel
tagged for the running interpreter. The late-backtracking chain otherwise
matches the earlier 300- and 1,500-package fixtures. Isora filters
incompatible filenames and tries the highest-ranked compatible artifact
first. If an artifact excludes the running Python via `Requires-Python`,
the next eligible artifact of the same release remains available.
Unneeded lower-ranked artifacts are left unopened.

| Total packages | Isora, serial | Isora, 4 processes | uv |
| ---: | ---: | ---: | ---: |
| 300 | 20.79 ms | 22.17 ms | 34.56 ms |
| 1,500 | 115.83 ms | 75.10 ms | 128.07 ms |

These are medians of 11 rounds on Linux with CPython 3.13.15 and uv 0.12.19.
Each run starts a fresh snapshot or uv command and returns the same pins.
In a separate run using only universal wheels, the 1,500-package serial
median was 128.65 ms for Isora and 122.53 ms for uv. The four-process Isora
median was 65.38 ms for that fixture.

```bash
python benchmarks/competitive/wheelhouse_cold.py \
  --platform-wheels --start-method fork --workers 4 --reps 11 \
  --out /tmp/isora-platform-wheels.json
```

Integration tests compare the chosen platform artifact and its SHA-256
against pip, exercise a Python-compatible fallback build, and verify that
installation uses the selected file. These tests use generated wheels
for the running interpreter.

### Skipping unrelated choices after a conflict

The local resolver now traces which version choices contributed to each
constraint. When those constraints prove a conflict, it backtracks directly
to a relevant choice. The original measurements below used a resolver that
fell back to chronological backtracking whenever an extra was requested.

The fixture offers two versions of a root package. The newest version needs
a pair of dependencies whose versions cannot coexist. Several independent
packages also have two valid versions each and are considered before the
conflicting pair. The correct solution uses the older root and the newest
version of every independent package.

| Independent packages | Previous version attempts | Current version attempts | Isora cold median | uv median |
| ---: | ---: | ---: | ---: | ---: |
| 8 | 2,824 | 27 | 3.05 ms | 10.98 ms |
| 12 | 45,068 | 35 | 1.86 ms | 10.99 ms |
| 20 | — | 51 | 4.44 ms | 11.04 ms |

Cold timings are medians of five alternating runs with generated local
wheels and uv 0.12.19. Isora's time includes reading and hashing the
wheelhouse. uv's time includes its subprocess startup. Every run chose
the expected pins. A separate differential check on 2,000 seeded
synthetic graphs matched the previous resolver's feasibility verdicts and
pins. The 20-package baseline was omitted because of its search size.

```bash
python benchmarks/competitive/wheelhouse_backjump.py \
  --noise 8 12 20 --reps 5 --out /tmp/isora-wheelhouse-backjump.json
```

#### Conflicts activated by extras

The `--extras` variant preselects a single-version package whose extra is
requested only by the newer root. That extra activates the conflicting pair.
The resolver now records which decision first activated each extra and
propagates that cause with the extra's dependencies, including when the
package already has a selected version.

| Independent packages | Previous version attempts | Current version attempts | Previous Isora | Current Isora | uv |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 2,825 | 28 | 19.61 ms | 1.99 ms | 10.06 ms |
| 12 | 45,069 | 36 | 276.08 ms | 2.02 ms | 10.32 ms |
| 20 | — | 52 | — | 2.63 ms | 11.35 ms |

Each timing is the median of seven alternating runs per implementation with
generated local wheels and uv 0.12.19. Isora snapshots and hashes the
wheelhouse each run. The uv timings include subprocess startup, with the
same cache directory available between runs. The uv column
uses the runs paired with the current Isora. Every run chose the expected
pins, which pip also verified against the original requirements in all three
cases. A separate differential check on 4,000 seeded synthetic graphs with
extras and cycles matched the previous resolver's feasibility verdicts,
selected versions, and activated extras. The 20-package baseline was omitted
because of its search size.

```bash
python benchmarks/competitive/wheelhouse_backjump.py --extras \
  --noise 8 12 20 --reps 7 --out /tmp/isora-wheelhouse-extras.json
```

### Many consumers with a shared dependency

Each consumer adds a distinct inclusive range to the same package. The
resolver now intersects the existing candidate list with the new constraint.
For wide domains of stable public versions, it locates inclusive bounds
with binary search. Other specifiers and domains containing prereleases or
local versions use the normal packaging checks.

| Consumers | Shared releases | Previous Isora | Current Isora | uv |
| ---: | ---: | ---: | ---: | ---: |
| 32 | 128 | 71.25 ms | 9.46 ms | 13.13 ms |
| 96 | 384 | 1,671.07 ms | 29.50 ms | 16.94 ms |
| 192 | 768 | — | 64.66 ms | 21.95 ms |

Each number is a median of seven runs on generated local wheels under
CPython 3.13.15. Isora rebuilt its wheelhouse snapshot, including hashes,
on every run. uv 0.12.19 ran offline in a fresh subprocess each time with
its cache directory available across runs. The uv column uses the runs
paired with the current Isora. Both tools selected identical versions in
every run. pip verified those versions against the original requirements
outside the timed section. The baseline run used the two smaller sizes.

```bash
python benchmarks/competitive/wheelhouse_constraints.py --consumers 32 96 192 --reps 7
```

#### Reusing candidate domains

Profiles of the 192-consumer case showed repeated hashing and comparison
of the full constraint history after every addition. The resolver now
detects repeated specifiers with a set and keys each cached transition by
the preceding domain and new specifier. Branches that restore the same
domain can reuse its transitions.

| Consumers | Shared releases | Previous Isora | Current Isora | uv |
| ---: | ---: | ---: | ---: | ---: |
| 32 | 128 | 7.49 ms | 7.58 ms | 12.90 ms |
| 96 | 384 | 25.87 ms | 24.30 ms | 16.29 ms |
| 192 | 768 | 58.48 ms | 48.34 ms | 21.73 ms |

Medians of eleven runs per implementation using the same cold wheelhouse
workload, with `--reps 11` and uv 0.12.19. All selected versions matched
and pip verified every pin outside the timed section. The uv column is
from the runs paired with the current Isora.

#### Reading shared wheel layouts once

The serial reader reuses parsed WHEEL headers for identical small layout
payloads. It still reads each archive, checks its metadata CRCs, compares
its tags to the filename, and computes the full SHA-256 digest. Small
reads are bounded by the observed file size, and the metadata member
boundaries are found from the sorted archive offsets.

| Consumers | Shared releases | Previous scan | Current scan | Previous total | Current total | uv |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 128 | 6.77 ms | 4.48 ms | 8.72 ms | 5.78 ms | 12.03 ms |
| 96 | 384 | 21.93 ms | 14.58 ms | 25.98 ms | 18.73 ms | 16.50 ms |
| 192 | 768 | 37.10 ms | 28.33 ms | 45.83 ms | 38.52 ms | 23.14 ms |

Medians of 21 runs with rotating baseline, current, and uv order using
the same generated files as the shared-dependency benchmark above. Each
Isora run constructed a fresh resolver in an existing Python process.
The small WHEEL layout cache could persist between runs, and the OS page
cache was not cleared. Scan time covers construction of the wheelhouse
snapshot, including hashes. uv 0.12.19 ran in a new subprocess with a
shared cache directory. The two Isora builds returned the same hashes,
and all three implementations selected the same pins. pip verified
those pins against the original requirements outside the timed runs.

#### Repeated queries against one wheelhouse snapshot

Repair can issue many distinct queries against the same snapshot. The
resolver now keeps a bounded cache of candidate transitions across
queries. Packages with more than 2,048 releases retain the per-query
cache. Conflict causes, selected versions, and activated extras are
tracked independently for each search.

| Batch of 64 distinct queries | Median |
| --- | ---: |
| Previous Isora | 154.36 ms |
| Current Isora | 36.58 ms |
| uv | 1,029.52 ms |

The fixture has 96 consumers and 384 releases of their shared dependency.
Each query keeps the first 90 consumers and selects one of the 64 subsets
of the remaining six. Results are medians of seven batches in rotating
implementation order. Each Isora batch uses one fresh resolver whose
snapshot was built before timing. Each uv 0.12.19 query uses a fresh
offline subprocess with the same local wheels and a shared cache
directory. Every query returned identical pins across the three
implementations. pip independently verified five sampled queries.

```bash
python benchmarks/competitive/wheelhouse_constraints.py --repeated --reps 7
```

#### Reusing marker evaluations

The marker variant of the 64-query workload adds Python and OS markers
to the consumers, a dependency activated by a transitive extra, and an
inactive dependency with no candidate wheel. The resolver caches whether
each requirement applies for a given extra and its fixed marker
environment. Extra activation and conflict provenance remain local to
each search.

| Batch of 64 distinct queries with markers | Median |
| --- | ---: |
| Previous Isora | 141.15 ms |
| Current Isora | 40.59 ms |
| uv | 1,107.63 ms |

The measurement rotates the three implementations across seven batches.
As above, Isora builds a fresh snapshot before timing each batch, and uv
0.12.19 starts a fresh offline subprocess for each query. All
implementations chose the same pins for every query. pip verified five
sampled queries outside the timed runs.

```bash
python benchmarks/competitive/wheelhouse_constraints.py --repeated --markers --reps 7
```

#### Reusing validated version objects

The wheelhouse passes the version objects already validated during the
archive scan to the resolver. This avoids parsing release strings again
for ordering and inclusive range searches. The original metadata
strings are still used for specifier matching and returned pins.

| Consumers | Previous search | Current search | Previous total | Current total | uv total |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 96 | 3.85 ms | 2.96 ms | 20.51 ms | 19.46 ms | 17.29 ms |
| 192 | 7.43 ms | 6.26 ms | 35.42 ms | 32.89 ms | 22.13 ms |

Medians of 31 runs in rotating baseline, current, and uv order on the
shared-dependency fixture. Isora rebuilt and hashed the wheelhouse for
every run. Search timings start after snapshot construction. uv 0.12.19
used the same files in a fresh offline subprocess per run. Both Isora
builds returned identical hashes, and all three implementations chose
matching pins. pip verified the pins against the original requirements.

#### Cold universal-wheel reads

The serial reader now uses an unbuffered read for small archives and
retains buffered reads for large archives and short-read completion.
Filenames in the ordinary numeric-version `py3-none-any` form bypass
general platform-tag parsing. SHA-256 and metadata CRC checks still
run on each selected artifact, and the reader checks for file changes
during the scan.

| Shared-dependency fixture | Wheels | Previous Isora | Current Isora | uv |
| --- | ---: | ---: | ---: | ---: |
| 32 consumers | 160 | 7.37 ms | 5.95 ms | 11.85 ms |
| 96 consumers | 480 | 20.58 ms | 16.22 ms | 16.27 ms |
| 192 consumers | 960 | 33.13 ms | 28.87 ms | 22.22 ms |

Medians of 31 runs in rotating implementation order on CPython 3.13.15
and uv 0.12.19. Isora built and hashed a fresh wheelhouse each run, and
uv used an offline subprocess per run. All implementations selected the
same pins, both Isora versions returned identical hashes, and pip
verified the pins against the original roots. The 480-wheel timings
were effectively tied in this run. uv retained the lead at 960 wheels.

#### Reading small wheels through their file descriptor

The small-wheel reader now reads directly from its file descriptor,
avoiding a Python file object in the usual path. It completes partial
reads before parsing, uses the ZIP adapter for unusual archive layouts,
and retains the size and timestamp checks around reading and hashing.

| Shared-dependency fixture | Wheels | Previous Isora | Current Isora | uv |
| --- | ---: | ---: | ---: | ---: |
| 32 consumers | 160 | 9.23 ms | 7.33 ms | 12.52 ms |
| 96 consumers | 480 | 22.54 ms | 17.43 ms | 17.07 ms |
| 192 consumers | 960 | 42.07 ms | 38.81 ms | 23.30 ms |

Medians of 31 rotating runs on CPython 3.13.15 and uv 0.12.19, using
the same shared-dependency fixture and a fresh wheelhouse scan on
every Isora run. The timings are paired within this batch. Absolute
times differ from the preceding experiment. The two Isora builds
returned identical hashes, every resolver selected the same pins,
and pip verified the pins against the original requirements.


#### Optional native wheel reader

Setting `ISORA_WHEELSCAN` to the `isora-wheelscan` program built from
`benchmarks/competitive/native_wheelscan` moves the cold scan of
ordinary `py3-none-any` wheels into a parallel Rust process. The program
checks each archive's CRC, WHEEL tag, filename and metadata agreement and
file stability, then returns SHA-256 digests and raw dependency strings.
Any wheel outside that shape, any unsupported release, or any failure of
the program makes the resolver repeat the whole scan with the Python
reader, so error messages are unchanged. The path is off by default and
is not shipped in the wheel.

| Shared-dependency fixture | Wheels | Python reader | Native reader | uv |
| --- | ---: | ---: | ---: | ---: |
| 32 consumers | 160 | 7.15 ms | 5.39 ms | 12.07 ms |
| 96 consumers | 480 | 22.69 ms | 12.02 ms | 16.04 ms |
| 192 consumers | 960 | 38.11 ms | 20.19 ms | 21.76 ms |

Medians of 31 rotating runs. Both Isora paths returned identical pins and
hashes, and pip verified the pins. Two repeat runs at 960 wheels gave
21.36 ms and 21.45 ms for the native reader against 21.14 ms and
21.04 ms for uv, so that size is a tie and the lead at 160 and 480
wheels is the supported result. The remaining time is Python resolution
(about 8 ms at 960 wheels). Reproduce with
`python benchmarks/competitive/wheelhouse_native_scan.py --wheelscan <path>`.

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
[Raw results and wheel hashes](https://github.com/lmwmason/Isora/blob/main/benchmarks/results/competitive_version_isolation.json).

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
