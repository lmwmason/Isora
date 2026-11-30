# Isora

**Change dependencies with confidence.** Isora explains why Python requirements conflict, plans
the smallest validated repair, and, when no single environment can satisfy everything,
partitions the requirements into the fewest consistent environments.

> Status: pre-release (`0.1.0.dev0`), private repository, **not on PyPI**. Everything below
> marked *implemented* is covered by tests in this repository; *planned* items are not built.

## Try it in one minute

Install from a checkout (PyPI install will be documented after the owner publishes):

```bash
pip install .                 # or: uvx --from dist/isora-*.whl isora --version
python examples/conflict-demo/make_demo.py /tmp/demo     # local wheels, no network
isora explain   --project /tmp/demo     # why it conflicts, with causal chains
isora repair    --project /tmp/demo     # ranked, resolver-validated fixes; changes nothing
isora partition --project /tmp/demo     # fewest consistent environments
```

Real output from that demo:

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
| `isora explain` | Minimal conflicting requirement set, higher-order conflicts, provenance chains |
| `isora repair` | Ranked candidates, each validated by a full resolution; configurable costs; protected packages; `--apply N --yes` edits the manifest with a backup |
| `isora partition` | Greedy (best of three orderings) or `--exact` solver; `--together` / `--apart`; verified groups; lockfile |
| `isora impact "pkg==X"` | Read-only prediction of added/removed/upgraded/downgraded packages and conflicts |
| `isora diff OLD [NEW]` | Dependency diff between Git revisions without checkout |
| `isora check`, `tree`, `doctor` | Consistency check (also of the installed environment), tree, diagnostics |

Every command supports `--json` with versioned schemas (`src/isora/schemas`), stable exit codes
and read-only operation by default. See [docs/cli.md](docs/cli.md) and
[docs/troubleshooting](docs/troubleshooting/README.md).

Python API:

```python
import isora

project = isora.Project(".")
report = project.check("resolve")
if report.has_conflicts:
    for plan in report.repair(strategy="minimal-change"):
        print(plan.to_dict())
plan = project.partition()
print(plan.explain())
```

## How it relates to pip, uv and Poetry

Isora does not install or resolve by itself: it drives `pip install --dry-run --report` and
adds analysis on top. It reads `pyproject.toml`, `requirements.txt` (with `-r`/`-c`),
`uv.lock`, `poetry.lock` and the installed environment. Use your package manager for
installation. If loosening one pin fixes your error, you do not need Isora.

## Limits you should know

- Results are metadata-based. A validated repair is not a tested repair; Isora labels runtime
  compatibility `unknown`.
- Resolution happens for the interpreter running Isora, from your configured index (or
  `find-links` with `--offline`).
- **Planned, not implemented:** `verify` (test-based verification), `matrix`, environment
  creation (`isolate`, `run`), and the multi-version `Session` runtime. `partition` currently
  produces the plan only.
- The real-world corpus (100 documented cases) and comparisons with other tools are not done;
  see [docs/benchmarks.md](docs/benchmarks.md) for what has been measured.
- Tested on Linux with Python 3.13 locally; Python 3.10-3.14, macOS and Windows are targeted
  but unverified until CI runs (`.github/workflows/ci.yml`).

## Development

```bash
uv venv && uv pip install -e . pytest hypothesis jsonschema ruff mypy pip
pytest                       # network tests are deselected by default
ruff check . && ruff format --check . && mypy
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [docs/architecture.md](docs/architecture.md),
[docs/development-status.md](docs/development-status.md) and [ROADMAP.md](ROADMAP.md).

## License

MIT. See [LICENSE](LICENSE). Isora is a dependency tool, not a security sandbox.
