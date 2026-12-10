# Competitive analysis

Verification level is stated per row. "PyPI-verified" means the package exists and
the summary below matches its PyPI metadata on 2026-11-30. "Not re-verified" means
the description comes from general knowledge and still needs a check against
official documentation before it is relied on in public material.

| Tool | Verification | What it does | Overlap with Isora |
|------|--------------|--------------|--------------------|
| pip 26.x | PyPI + local run | Resolve/install; `--dry-run --report` gives a machine-readable resolution | Isora uses it as the default resolver. Isora adds comparison, repair and partitioning on top. |
| uv 0.13 | PyPI + local binary | Fast resolver/installer, `uv.lock` | Optional install backend; `uv.lock` is a manifest format to read. |
| Poetry 2.5 | PyPI-verified | Project manager with `poetry.lock` | `poetry.lock` is a manifest format to read. |
| pipdeptree 4.2 | PyPI-verified | Prints the installed dependency tree, reverse tree, and detects conflicting installed requirements | `isora tree`/`check` overlap on installed environments. Isora's additions are prediction, repair and partitioning. |
| pip-tools 7.7 | PyPI-verified | `pip-compile` to pin requirements | Produces requirements files Isora reads; does not explain or repair conflicts. |
| pip-audit 2.10 | PyPI-verified | Scans for known vulnerabilities | Out of scope (Isora is not a vulnerability database). |
| deptry 0.25 | PyPI-verified | Finds unused, missing and transitive dependencies in a project | Different question (is the declared set accurate); complementary. |
| tox 4.67 / nox 2026.10 | PyPI-verified | Run test commands across Python versions in virtualenvs | `isora matrix` overlaps on running tests per Python. Isora's difference is varying *dependency versions* and planning the matrix size. tox/nox are far more mature for general automation; Isora does not aim to replace them. |
| Dependabot, Renovate | Not re-verified | Open pull requests that bump dependencies | `isora impact` / `diff` can be used to review such PRs. No overlap on PR creation. |
| depfix 0.12.7 | PyPI-verified | In-process multi-version import; native packages limited to one version per process (own docs) | Alternative to Isora's process isolation for pure Python packages. |
| pyisolate 0.10.2 | PyPI-verified | Per-extension venvs + JSON-RPC; caller assigns dependencies | Overlaps with the runtime. Isora's partitioner assigns automatically. |
| comfy-env 0.4.46 | PyPI-verified (summary only) | "Environment management for ComfyUI custom nodes - CUDA wheel resolution and process isolation" | Domain-specific to ComfyUI. Source not yet inspected. |

## What Isora does not claim

- Isora is not claimed to be unique. The individual pieces (trees, conflict
  detection, test matrices, isolation) each exist elsewhere.
- The combination analyse → predict → repair → verify → isolate in one local,
  dependency-light library is the proposition. Whether users value it is
  unmeasured.

## Open verification work

- Read official docs for Dependabot, Renovate, Poetry and comfy-env.
- Search published research on dependency conflict repair (not yet done).
- Measure overlapping tools against Isora on the same workloads (see
  `docs/development-status.md`, benchmark tasks).

## Measured comparisons (November–December 2026)

Details, protocol and caveats: [benchmarks.md](benchmarks.md); numbers:
[benchmark-results.md](benchmark-results.md).

* **Conflict verdicts**: Isora's verdict is pip's by construction. uv and Poetry were run on the
  same corpus subset as independent checks; disagreements are listed in the generated results.
  uv is much faster per case than pip-based resolution; this is a candidate future backend.
* **Startup**: `isora --version` is cheap; `isora doctor`/`check` pay for importing the resolver
  stack (about 120-160 ms in the measured run), more than pip or pipdeptree `--version` and less
  than pip-compile, Poetry or tox `--version`. Not a capability comparison.
* **Matrix vs tox and nox** (one two-cell workload): cold Isora 2.1 s, tox 2.2 s, nox 4.8 s; with
  environments reused and tests re-run, nox 0.16 s and tox 0.31 s are faster than Isora's 1.0 s.
  Isora's result cache (0.14 s for an unchanged rerun) is a different feature.
* **Runtime vs a hand-rolled subprocess RPC**: Isora is several times slower per call.
* **pyisolate**: warm scalar RPC measured on an offline two-version workload. See
  [the runtime comparison](benchmarks.md#warm-scalar-rpc-against-pyisolate).
* **Installed checks**: Isora, pip, uv and pipdeptree agreed with all 12 labeled fixtures.
  uv and pipdeptree had lower CLI latency than Isora. See the
  [installed-check comparison](benchmarks.md#competitive-checks-on-installed-environments).
* **Depfix**: both tools passed the pure-Python fixture and the Boto3/Botocore
  workload. With its default configuration, Depfix rejected the second native
  NumPy version in one process. See the
  [version isolation comparison](benchmarks.md#version-isolation-against-depfix).
* **Not compared**: comfy-env, Dependabot,
  Renovate; these remain documentation-level statements only.
