# Isora

[![PyPI](https://img.shields.io/pypi/v/isora?include_prereleases&cacheSeconds=3600)](https://pypi.org/project/isora/) [![Python](https://img.shields.io/pypi/pyversions/isora?cacheSeconds=3600)](https://pypi.org/project/isora/) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/lmwmason/Isora/blob/main/LICENSE) [![Docs](https://img.shields.io/badge/docs-lmwmason.github.io%2FIsora-blue)](https://lmwmason.github.io/Isora/)

### When pip or uv says "no solution", Isora finds the smallest change that makes one, and re-checks it.

uv and pip report a conflict and stop. Isora explains the conflict, ranks minimal repairs that the
resolver accepts, verifies a chosen one in a separate environment, and can split requirements that
cannot share an environment. Its optional native resolver was also faster than uv on every PyPI
resolution we measured: eleven root sets, cold and warm cache, identical pins ([evidence](#benchmarks)).

**Dependency resolution that does not stop at the error.** Isora explains why Python requirements
conflict, plans the smallest validated repair, verifies it in a separate environment, and, when no
single environment can satisfy everything, partitions the requirements into the fewest consistent
environments and lets you run them side by side.

> Status: release `0.1.2` (0.x: the API may still change). Everything marked
> *implemented* is covered by tests here. What was and was not measured is in
> [docs/benchmarks.md](https://github.com/lmwmason/Isora/blob/main/docs/benchmarks.md); read its "Status of the ten required suites" first.

### Built with

**Core:** ![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white) ![Rust](https://img.shields.io/badge/Rust-000000?style=flat&logo=rust&logoColor=white) ![pip](https://img.shields.io/badge/pip-3775A9?style=flat&logo=pypi&logoColor=white) ![uv](https://img.shields.io/badge/uv-DE5FE9?style=flat&logo=uv&logoColor=white) ![packaging](https://img.shields.io/badge/packaging-3775A9?style=flat&logo=python&logoColor=white) ![NumPy](https://img.shields.io/badge/NumPy-013243?style=flat&logo=numpy&logoColor=white)

**Build and test:** ![Hatch](https://img.shields.io/badge/Hatch-4051B5?style=flat&logo=hatch&logoColor=white) ![pytest](https://img.shields.io/badge/pytest-0A9EDC?style=flat&logo=pytest&logoColor=white) ![Hypothesis](https://img.shields.io/badge/Hypothesis-FFCB00?style=flat&logo=hypothesis&logoColor=black) ![Ruff](https://img.shields.io/badge/Ruff-D7FF64?style=flat&logo=ruff&logoColor=black) ![mypy](https://img.shields.io/badge/mypy-2A6DB2?style=flat&logo=python&logoColor=white) ![Matplotlib](https://img.shields.io/badge/Matplotlib-11557C?style=flat&logo=python&logoColor=white) ![GitHub_Actions](https://img.shields.io/badge/GitHub_Actions-2088FF?style=flat&logo=githubactions&logoColor=white)

**Measured speed.** On eleven live-PyPI root sets, an installed-environment check and local
wheelhouse resolution, Isora's optional native components were faster than uv while returning the
same pins, verdicts or JSON. The default `pip install isora` path uses pip and is slower than uv.
Scope, charts and the cases where uv is ahead are in [Benchmarks](#benchmarks).

## How do I fix a Python dependency conflict?

When `pip install` fails with `ResolutionImpossible` or uv reports "No solution found", point Isora at the project. It reads `pyproject.toml` or `requirements.txt`, explains the conflict, and proposes validated fixes without changing anything:

```bash
pip install isora
# the demo project is in this repository (git clone https://github.com/lmwmason/Isora)
python examples/conflict-demo/make_demo.py /tmp/demo     # local wheels, no network
isora explain   --project /tmp/demo     # why it conflicts, with causal chains
isora repair    --project /tmp/demo     # ranked, resolver-validated fixes; changes nothing
isora partition --project /tmp/demo     # fewest consistent environments
```

Output of `isora explain` on that demo:

```
1 finding(s) (resolved):
  [metadata-conflict] conflict: new-app, old-app<2 cannot be installed together
  base-lib: no version satisfies all of
      >=2        root requirement requires new-app -> new-app==1.0 requires base-lib>=2
      <2         root requirement requires old-app<2 -> old-app==1.0 requires base-lib<2
      (versions considered: 2.0, 1.0)
```

## How do I run two incompatible versions of a package in one Python program?

`isora.Session` loads each version in its own worker process. Two NumPy majors in one program (verified locally on CPython 3.12; needs network once):

```python
import isora

with isora.Session(authorize_install=True, python="/path/to/python3.12") as session:
    old = session.load("numpy==1.26.4", module="numpy")
    new = session.load("numpy==2.2.0", module="numpy")
    print(old.__version__, new.__version__)  # 1.26.4 2.2.0
```

Process isolation separates *dependencies*; it is not a security sandbox. Values of simple types
and NumPy arrays are copied; everything else becomes a handle (no pickle, no claim of
transparency for arbitrary objects).

## What it does (implemented)

| Command | Purpose |
|---|---|
| `isora explain` | Minimal conflicting requirement set (inclusion-minimal, minimum-cardinality when a bounded search proves it), higher-order conflicts, provenance chains |
| `isora repair` | Ranked candidates, each validated by a full resolution; configurable costs; protected packages; `--apply N --yes` edits the manifest with a backup and restores on failure |
| `isora partition` | Greedy (best of three orderings) or `--exact` solver, `--together`/`--apart`, verified groups, lockfile |
| `isora verify` | Install a plan in an isolated environment, then imports and your tests (explicitly authorized); evidence `metadata-validated < installed < import-verified < test-verified` |
| `isora matrix` | Python x dependency-version matrix with planning mode, pairwise/boundary reduction, caching, limits |
| `isora isolate`, `run`, `env`, `cache` | Create/reuse environments, run commands in them, list/remove, clean |
| `isora impact`, `diff`, `check`, `tree`, `doctor` | Read-only prediction, Git-revision diff, consistency check, tree, diagnostics |
| `isora.Session` | Load incompatible package versions in one program through persistent worker processes |

Every analysis command is read-only and supports `--json` with versioned schemas
(`src/isora/schemas`). Anything that installs packages or runs code needs an explicit flag
(`--allow-install`, `--allow-tests`, `--yes`). See [docs/cli.md](https://github.com/lmwmason/Isora/blob/main/docs/cli.md) and
[docs/troubleshooting](https://github.com/lmwmason/Isora/blob/main/docs/troubleshooting/README.md).

## How do I check for dependency conflicts in CI?

The [`isora-action`](https://github.com/lmwmason/isora-action) GitHub Action installs Isora and runs `isora explain`, so the step
fails and prints the cause when the declared requirements cannot be resolved together:

```yaml
- uses: actions/checkout@v4
- uses: actions/setup-python@v5
  with:
    python-version: "3.12"
- uses: lmwmason/isora-action@v0.1.2
  with:
    command: explain   # or repair, partition, check, tree, impact, diff, doctor
    project: .         # optional, default "."
```

## Python API

```python
import isora

project = isora.Project(".")
report = project.check("resolve")
if report.has_conflicts:
    for plan in report.repair(strategy="minimal-change"):
        print(plan.to_dict())
print(project.partition().explain())
```

## How it relates to pip, uv and Poetry

Isora uses `pip install --dry-run --report` for general-purpose resolution and finds pip
automatically, including in `uvx`/`pipx` environments. For an offline directory of stable wheels
compatible with the running interpreter, `WheelhouseResolver` resolves directly from wheel metadata
and returns pinned artifacts with SHA-256 hashes. Isora reads
`pyproject.toml`, `requirements.txt` (with `-r`/`-c`), `uv.lock`, `poetry.lock` and the installed
environment. Use your package manager for installation. If loosening one pin fixes your error,
you do not need Isora.

To plan a repair from a local wheelhouse in-process:

```python
from isora.repair import repair_roots
from isora.resolver import WheelhouseResolver

plans = repair_roots(
    WheelhouseResolver("wheelhouse"),
    ["app==1.0", "plugin==1.0"],
    protected=["plugin"],
    first_valid=True,
    include_partition=False,
)
```

The wheelhouse backend uses the running interpreter's markers and filters wheels by
`Requires-Python`. It ranks compatible artifacts by platform and build tag, resolves declared
extras, and rejects ambiguous artifacts and direct URLs. General project resolution uses pip.
For a larger wheel directory, pass `workers=4` to parallelize the initial scan. The
[parallel scan benchmark](https://github.com/lmwmason/Isora/blob/main/docs/benchmarks.md#fresh-wheelhouse-scan-with-parallel-readers)
shows the multiprocessing context used for the Linux timings.

For scripts and coding agents, the same local backend is available without writing Python:

```bash
isora repair --wheelhouse ./wheels --first-valid --json
```

See the [coding-agent workflow](https://github.com/lmwmason/Isora/blob/main/docs/agents.md) for choosing a plan and checking its evidence.

## Optional native speed-ups

The speed results in [Benchmarks](#benchmarks) come from three small Rust programs that are
**not** part of the pure-Python package. Each is opt-in, and anything it cannot handle goes back
to the Python path (pip for remote resolution), so errors and results stay the same. They need a
Rust toolchain. They were built and measured on Linux x86-64 only.

| Program | Enable with | Speeds up |
|---|---|---|
| `benchmarks/competitive/native_remote` | `ISORA_REMOTE_RESOLVE=<built program>`, `isora.resolver.RemoteResolver` | Resolving from the default PyPI index (wheels only) with an HTTP-aware cache |
| `benchmarks/competitive/native_wheelscan` | `ISORA_WHEELSCAN=<built program>` | First read of a local wheelhouse |
| `benchmarks/competitive/native_installed_check` | `ISORA_NATIVE_WHEEL=1 python -m build` (Linux x86-64) | `isora check --source installed` |

```bash
cargo build --release --locked --manifest-path benchmarks/competitive/native_remote/Cargo.toml
export ISORA_REMOTE_RESOLVE=$PWD/benchmarks/competitive/native_remote/target/release/isora-remote-resolve
```

```python
from isora.resolver import RemoteResolver

print(RemoteResolver(cache="~/.cache/isora-remote").resolve(["fastapi", "httpx"]).pins())
```

## What the resolver can and cannot do

Isora has two resolution paths. **The general path delegates to pip** (`pip install --dry-run
--report`), so markers, extras, constraints and index handling are pip's, and Isora's conflict
explanations and repairs are built on pip's results. Isora's own backtracking resolvers
(`WheelhouseResolver`, `IndexResolver`, and the optional native resolver) are limited to wheels
for a single target environment. None of them is claimed to be as capable as pip, uv or Poetry.

| Feature | Status |
|---|---|
| Environment markers | Supported. Evaluated for the chosen interpreter, by pip or by Isora's resolvers |
| Extras | Supported, including extras added later to an already pinned package |
| `Requires-Python` | Supported (filters wheels and candidate releases) |
| Dependency groups (PEP 735) | Read from `pyproject.toml`, including `include-group` and cycle detection |
| `requirements.txt`, `poetry.lock`, `pyproject.toml` | Read, with `-r` and `-c` for requirements files |
| `uv.lock` | Read as exact pins only. For a **forked lock** (the same package at different versions under `resolution-markers`), the entry matching the chosen environment is used (`read_uv_lock(text, environment=...)`) |
| Multi-environment resolution | `resolve_forks()` resolves one requirement set for each environment you list (Python version, platform) and groups environments with identical pins into forks. It works on a local wheelhouse of pure-Python wheels, and conflicts that exist in only one environment are reported per fork |
| Universal resolution as uv does it | **Not supported.** Isora does not discover forks by itself or emit one lock with marker-split pins: it resolves the environments you name, and platform-specific wheels are ignored in that mode. The general pip path resolves one environment at a time |
| Source distributions and builds | Not evaluated. The library refuses source builds unless you allow them |
| Direct URL requirements | Rejected by the wheelhouse and native resolvers. pip handles them in the general path |
| uv or Poetry specific semantics (overrides, sources, index pinning) | Not modelled |

How it is tested: unit tests for the resolvers (markers, extras, cycles, backtracking, late
conflicts) and brute-force comparison for conflict explanation, repair and partitioning on small
generated cases. Two generated differential suites compare the wheelhouse resolver with other
tools on random small wheelhouses with markers, extras, cycles, version ranges and
`Requires-Python`: against **pip** for the running interpreter (verdict, and pip must accept the
pins Isora chose), and against **uv** for four Python and platform environments (set
`ISORA_DIFF_EXAMPLES=400` for a longer run). They found no disagreement in the final 300-example
runs, and an earlier run exposed one Isora bug (pip's plural "Packages require a different Python"
message was not classified). The generated universes are small (four or five packages, up to three
versions each), pure-Python and offline. There is no comparison against Poetry, no real-index
corpus beyond the PyPI root sets in [docs/benchmarks.md](docs/benchmarks.md), and uv 0.12.19 ignores
a wheel's `Requires-Python` in a `find-links` directory, so uv is not used as the oracle for that
field.

## Benchmarks

Every figure below is a median from one Linux x86-64 machine, comparing Isora with the tool
named in each row on the same inputs, with identical results required (the same pins, the
same verdicts, or the same JSON). Protocol, caveats and raw data are in
[docs/benchmarks.md](https://github.com/lmwmason/Isora/blob/main/docs/benchmarks.md). Isora does not lead in every category: the table
states where it leads, where it ties, and where it has not been measured.

| Workload | Result against the comparison tool | Scope |
| --- | --- | --- |
| Resolve against live PyPI, cold cache | Faster than uv on 11 of 11 root sets (127 to 443 ms against 223 to 590 ms) | Prototype Rust resolver, wheels only, not wired into the CLI |
| Resolve against live PyPI, warm cache | Faster than uv on 11 of 11 root sets (3 to 10 ms against 10 to 16 ms) | Same prototype. Differences are a few milliseconds |
| Check an installed environment | 1.7 ms against uv's 9.1 ms (12 environments), 6.2 ms against 23.5 ms (500 packages) | Opt-in native Linux wheel. The default Python CLI takes 80 to 100 ms |
| Resolve a local wheelhouse, first use | Faster than uv at 160 and 480 wheels, tied at 960 | Opt-in native reader. The default reader is slower than uv above about 480 wheels |
| Find a repair with several edits | 8.26 ms against uv's 30.70 ms for four edits | Generated local wheels, pins rechecked with pip |
| Repair a real Boto3 and a FastAPI conflict | 25.09 and 8.22 ms against uv's 31.83 and 30.68 ms | Two known conflicts, fixed wheel inventories |
| Explain and repair real conflicts | 32 of 32 minimal cores rechecked, 29 of 32 repairs accepted by the resolver | 32 of 90 held-out reports reproduced as conflicts |

### Live PyPI resolution

![Cold-cache resolution times against uv for eleven root sets.](https://raw.githubusercontent.com/lmwmason/Isora/main/docs/charts/remote_resolution_cold.png)

![Warm-cache resolution times against uv for eleven root sets.](https://raw.githubusercontent.com/lmwmason/Isora/main/docs/charts/remote_resolution_warm.png)

Cold runs use no cache in either tool, and network latency moves the margins by tens of
milliseconds between sessions. The prototype ignores source distributions and wheels without
separate metadata.

### Installed environments and local wheelhouses

![Installed environment check times for uv, Isora and the native Isora wheel.](https://raw.githubusercontent.com/lmwmason/Isora/main/docs/charts/native_installed_check.png)

![First resolution of a local wheelhouse with 160, 480 and 960 wheels.](https://raw.githubusercontent.com/lmwmason/Isora/main/docs/charts/wheelhouse_first_read.png)

### Repair

![Repair search time compared with uv.](https://raw.githubusercontent.com/lmwmason/Isora/main/docs/charts/repair_search_comparison.png)

![Repairing an already installed environment with pip rules, uv rules and Isora.](https://raw.githubusercontent.com/lmwmason/Isora/main/docs/charts/installed_repair_comparison.png)

![End-to-end times for three repair workloads.](https://raw.githubusercontent.com/lmwmason/Isora/main/docs/charts/repair_workload_comparison.png)

![Repair planning time as the number of required edits grows.](https://raw.githubusercontent.com/lmwmason/Isora/main/docs/charts/repair_complexity_first_valid.png)

### Real conflict reports

168 GitHub issue reports (NumPy, SciPy, pandas, PyTorch, TensorFlow, Transformers, FastAPI,
Pydantic, LangChain, OpenCV, Jupyter, ComfyUI) were split into 78 development and 90 held-out
cases. About a third reproduce a conflict under a build-free reconstruction. Figures with
intervals: [docs/benchmark-results.md](https://github.com/lmwmason/Isora/blob/main/docs/benchmark-results.md).

![How many held-out reports reproduced, were explained and were repaired.](https://raw.githubusercontent.com/lmwmason/Isora/main/docs/charts/corpus_funnel.svg)

### Where Isora is behind or unmeasured

* The default CLI and default wheelhouse reader are slower than uv for installed checks and
  large wheelhouses. The faster paths are opt-in native programs.
* Source builds, multi-platform locking, other indexes and Windows or macOS timings are not
  benchmarked.
* Per-call runtime overhead is several times a hand-rolled RPC, shared memory showed no
  consistent speedup, and tox and nox re-run warm matrix cells 3 to 6 times faster.
* A validated repair is not a tested repair. Application behavior was checked only for the
  Boto3 and FastAPI examples.

## Other limits

* Results are metadata-based. A validated repair is not a tested repair; use `isora verify`.
* Resolution is for the interpreter you choose (`python=`/`--python`), from your index (or
  `find-links` with `--offline`).
* Linux with Python 3.13 is the primary platform (3.12 for the NumPy demonstration). The test
  suite runs in CI on Ubuntu, macOS and Windows with Python 3.10 to 3.14, without network tests
  or benchmarks. Shared memory is not used on Windows.
* Real-world conflicts in the corpus were pairwise; higher-order conflict handling is validated
  on synthetic cases only.

## Development

```bash
uv venv && uv pip install -e . pytest hypothesis jsonschema ruff mypy pip numpy build twine
pytest                       # network tests (-m network) are deselected by default
ruff check . && ruff format --check . && mypy
```

See [CONTRIBUTING.md](https://github.com/lmwmason/Isora/blob/main/CONTRIBUTING.md), [docs/architecture.md](https://github.com/lmwmason/Isora/blob/main/docs/architecture.md),
[docs/security-review.md](https://github.com/lmwmason/Isora/blob/main/docs/security-review.md), [docs/development-status.md](https://github.com/lmwmason/Isora/blob/main/docs/development-status.md)
and [ROADMAP.md](https://github.com/lmwmason/Isora/blob/main/ROADMAP.md).

## License

MIT. See [LICENSE](https://github.com/lmwmason/Isora/blob/main/LICENSE). Isora is a dependency tool, not a security sandbox.
