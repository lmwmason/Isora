# Isora

**Change dependencies with confidence.** Isora explains why Python requirements conflict, plans
the smallest validated repair, verifies it in a separate environment, and, when no single
environment can satisfy everything, partitions the requirements into the fewest consistent
environments and lets you run them side by side.

> Status: pre-release (`0.1.0.dev0`), private repository, **not on PyPI**. Everything marked
> *implemented* is covered by tests here. What was and was not measured is in
> [docs/benchmarks.md](docs/benchmarks.md); read its "Status of the ten required suites" first.

## Try it in one minute

Install from a checkout (PyPI instructions will be added if and when the owner publishes):

```bash
pip install .                 # or: uvx --from dist/isora-*.whl isora --version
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
(`--allow-install`, `--allow-tests`, `--yes`). See [docs/cli.md](docs/cli.md) and
[docs/troubleshooting](docs/troubleshooting/README.md).

Two NumPy majors in one program (verified locally on CPython 3.12; needs network once):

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

Isora does not install or resolve by itself: it drives `pip install --dry-run --report` (pip found
automatically, including in `uvx`/`pipx` environments) and adds analysis on top. It reads
`pyproject.toml`, `requirements.txt` (with `-r`/`-c`), `uv.lock`, `poetry.lock` and the installed
environment. Use your package manager for installation. If loosening one pin fixes your error,
you do not need Isora.

## Evidence so far (measured; see docs/benchmarks.md for protocol, caveats and raw data)

* **168 real GitHub issue reports** (NumPy, SciPy, pandas, PyTorch, TensorFlow, Transformers,
  FastAPI, Pydantic, LangChain, OpenCV, Jupyter, ComfyUI), split into 78 development and 90
  held-out cases. Roughly a third reproduce a conflict under a build-free reconstruction; the
  rest cannot be evaluated without running build code. On the reproduced ones, every produced
  explanation was re-verified, and a valid single-environment repair existed in most. Exact
  figures with intervals: [docs/benchmark-results.md](docs/benchmark-results.md).
* **Exhaustive-reference checks on synthetic data**: partitioning and repair compared with brute
  force; limits are stated (greedy is a heuristic; repair search is complete only up to 2 changes).
* **Unfavorable or negative findings are recorded too**: per-call runtime overhead is several
  times a hand-rolled RPC, shared memory showed no consistent speedup (so it is opt-in), the
  in-memory test resolver does not scale, and in the one matrix workload measured tox and nox re-run
  warm cells 3-6x faster than `isora matrix` (Isora's result cache makes an unchanged rerun
  fast, but tox has no equivalent).
* **Not measured yet**: coding-agent effectiveness (harness exists, no runs), benchmarks on Windows and macOS,
  pyisolate comparison, impact analysis on real projects.

## Limits you should know

* Results are metadata-based. A validated repair is not a tested repair; use `isora verify`.
* Resolution is for the interpreter you choose (`python=`/`--python`), from your index (or
  `find-links` with `--offline`). Sdist-only dependencies are not evaluated by the corpus
  protocol; the library itself refuses source builds unless you allow them.
* Tested on Linux with Python 3.13 (and 3.12 for the NumPy demonstration). Python 3.10 to 3.14,
  macOS and Windows: the test suite passes on Ubuntu, macOS and Windows with Python 3.10-3.14
  in CI (private repo, default selection; no network tests or benchmarks there). Shared memory is
  not used on Windows.
* Real-world conflicts in the corpus were pairwise; higher-order conflict handling is validated
  on synthetic cases only.

## Development

```bash
uv venv && uv pip install -e . pytest hypothesis jsonschema ruff mypy pip numpy build twine
pytest                       # network tests (-m network) are deselected by default
ruff check . && ruff format --check . && mypy
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [docs/architecture.md](docs/architecture.md),
[docs/security-review.md](docs/security-review.md), [docs/development-status.md](docs/development-status.md)
and [ROADMAP.md](ROADMAP.md).

## License

MIT. See [LICENSE](LICENSE). Isora is a dependency tool, not a security sandbox.
