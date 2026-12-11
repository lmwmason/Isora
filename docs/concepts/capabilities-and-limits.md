---
description: What Isora's resolvers support (markers, extras, Requires-Python, dependency groups, lockfiles) and what they do not (universal resolution, source builds), with how it is tested.
---

# Capabilities and limits

## What can the resolver do, and what can it not?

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
corpus beyond the PyPI root sets in [Benchmarks](../benchmarks.md), and uv 0.12.19 ignores
a wheel's `Requires-Python` in a `find-links` directory, so uv is not used as the oracle for that
field.
