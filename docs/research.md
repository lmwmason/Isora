# Isora research notes

Date of research: 2026-11-30. Facts below were checked against PyPI metadata
(`https://pypi.org/pypi/<name>/json`) and project descriptions on that date.
Anything not verified is marked as such.

## Project name

`isora` returned HTTP 404 on PyPI's JSON API (not registered) on 2026-11-30.
Nothing was registered or uploaded. Re-check before the public release.

## Existing tools

| Tool | Verified facts | Relevance to Isora |
|------|----------------|--------------------|
| pip 26.x (MIT) | `install --dry-run --report` emits a JSON description of the resolved set, including `requires_dist`, hashes and download URLs. `--python` targets another interpreter. | Isora's default resolver backend. A resolution failure is the conflict oracle. |
| uv (MIT OR Apache-2.0) | Fast resolver/installer written in Rust, provides `uv venv` and `uv pip install`. | Optional install backend only. Not a dependency. |
| resolvelib 1.2.1 (ISC) | Generic backtracking resolver abstraction used by pip. | Not used. Pip already exposes resolution through `--report`; adding resolvelib would reimplement a package manager. |
| packaging 26.x (Apache-2.0 OR BSD-2-Clause) | PEP 440/508 parsing, markers, specifiers, tags. | The single mandatory runtime dependency. |
| venv / virtualenv | Create one environment per interpreter/dependency set. | Isora creates and caches venvs but decides *how many* and *what goes in each*. |
| importlib / `sys.modules` tricks | A process holds one module object per name. Compiled extensions can usually be loaded once per process. | Why in-process multi-version import cannot be a general answer. |
| execnet (MIT) | Runs code in other interpreters over a channel. | Transport only; no dependency analysis. Not used. |
| pyisolate 0.10.2 (Comfy-Org, MIT) | Runs "extensions" in per-extension venvs with JSON-RPC to the host. Requires the `uv` CLI. The caller declares each extension's `dependencies`. Optional PyTorch tensor sharing and Linux bubblewrap sandboxing. | Closest runtime competitor. It does not decide how to group requirements: the user assigns dependencies to extensions by hand. |
| depfix 0.12.7 (agent0ai, MIT, Python >= 3.11) | `depfix.using("pkg==x")` imports multiple versions in one process; isolates *pure* dependency graphs; native packages "own one compatible public import version per process"; its own docs say to use a worker to switch or overlap native versions. Not a sandbox. | In-process approach. Complementary: Isora's process isolation is what is needed for native packages. |
| Python subinterpreters (PEP 684/734, `concurrent.interpreters` in 3.14) | Per-interpreter GIL and module state. Extension modules must opt in to multi-phase init and subinterpreter support. | Possible later backend. Not the default because many native packages (NumPy included) do not yet support loading in several interpreters. This was not tested for this project. |
| Poetry / PDM / pip-tools | Produce one lock for one environment. A conflict is a hard failure. | Isora starts exactly where they report failure. |

## Unsolved problem

All tools above either (a) fail when requirements conflict, (b) require the
user to pre-assign requirements to environments (pyisolate), or (c) avoid
processes and so cannot cover native extensions (depfix, by its own docs).

None of the inspected tools takes a flat list of root requirements and
automatically computes a small set of mutually consistent environments with a
machine-checked proof for each one. That is the part Isora adds. This is a
statement about the tools inspected on the research date, not a claim about
all software.

## Differentiation

1. **Automatic partitioning** with verification of every group by the resolver.
2. **Higher-order conflict handling**: groups are validated as a whole, not by
   pairwise tests only.
3. **Conflict explanations**: a deterministic minimal conflicting core of root
   requirements, with dependency-chain provenance for the clashing packages.
4. **Reproducibility**: deterministic plans and a versioned lockfile.
5. **Process isolation** through persistent workers so native extensions work.

## Architectural patterns adopted

- Use pip's `--report` instead of re-implementing resolution.
- Monotone feasibility: if a set of roots resolves, every subset resolves.
  Therefore an infeasible group stays infeasible when it grows, which permits
  pruning in the exact solver.
- Frame-based RPC over pipes with no pickle (see `docs/architecture.md`).
- Proxy/handle model similar to RPyC and pyisolate, with explicit copy-by-value
  for a small set of types.

## Licensing notes

No code from the competitors was copied. Only public package metadata and
documentation were read. Runtime dependency: `packaging` (Apache-2.0 OR
BSD-2-Clause); `tomli` (MIT) on Python 3.10 only.

## Compatibility risks identified

- Native wheels may not exist for the same Python version for old releases
  (for example NumPy 1.26.4 has no cp314 wheel). Demonstrations of old-vs-new
  native packages need an interpreter that both support.
- Virtual environments are not relocatable. Isora creates each environment in
  its final location and marks completion with a marker file instead of
  renaming a finished directory.
- `multiprocessing.shared_memory` registers segments with a resource tracker
  in Python < 3.13, which produces spurious warnings and double unlinks if
  used naively between unrelated processes. Windows frees a segment when the
  last handle closes, so the sender cannot hand it over safely.
- pip rejects duplicate requirement names on one command line, so same-name
  requirements must be merged before invoking pip.
