# Architecture

Isora is a dependency intelligence library. Everything flows through shared
data models; the CLI, Python API and CI integration call the same functions.

```
 manifests (pyproject, requirements, uv.lock, poetry.lock, installed env)
        │  adapters
        ▼
   Project ── DependencyGraph ◄── Resolution ◄── Resolver (pip report | in-memory)
        │            │
        │            ├─ explain / reverse deps / provenance
        ▼            ▼
   analysis:  impact → repair candidates → diff
        │                 │
        │                 └─ partition (advanced strategy)
        ▼
   execution (explicit, opt-in): verify → matrix → environments → runtime workers
```

Boundaries: analysis and planning are read-only. Only `environment`, `verify`,
`matrix` and `runtime` create anything on disk, and only under the Isora cache.

## Layers and modules

| Layer | Package | Status |
|-------|---------|--------|
| Data models | `metadata`, `resolver.base`, `graph`, `reporting` | implemented |
| Resolution | `resolver` (pip report, in-memory, cache, pip discovery) | implemented |
| Analysis | `analysis` (check, minimal conflict cores, causal chains) | implemented |
| Project/manifests | `project` (pyproject, requirements, uv.lock, poetry.lock, installed) | implemented |
| Impact, repair, diff | `impact`, `repair`, `diff` | implemented |
| Partitioning | `partitioning` (greedy best-of-3, exact), `lockfile` | implemented |
| Environments | `environment` (venv + pip/uv, hashes, locks, atomic completion) | implemented |
| Verification, matrix | `verification`, `matrix` | implemented |
| Runtime | `runtime` (worker), `transport` (codec), `proxy`, `memory` (shm), `session` | implemented |
| CLI | `cli` | implemented |

## Partitioning

See the module docstring of `isora/partitioning/partitioner.py` for the formal
statement. Feasibility is monotone; every group is verified by a full resolver
call. A successful full-set resolution returns a single environment immediately.
The `exact` strategy uses branch-and-bound for up to 16 units. It
minimizes the number of environments first and the total number of pinned packages
second. The `greedy` strategy uses deterministic heuristics.

## Runtime

Each environment gets one persistent subprocess worker (`runtime/worker.py` host side,
`runtime/child.py` inside the environment, stdlib only). Messages are length-prefixed frames
over the worker's stdin/stdout: a tagged JSON header plus out-of-band binary buffers
(`transport/codec.py`). There is **no pickle**. Values of exact type None/bool/int/float/str/
bytes/list/tuple/dict (and NumPy arrays of bool/int/uint/float/complex dtype) are copied;
every other object becomes a handle (`proxy/remote.py`) that is reference counted and released
on garbage collection. Large arrays can use a shared-memory hand-off on POSIX (one copy, not
zero-copy); Windows falls back to the pipe. Worker stdout is redirected to stderr so user prints
cannot corrupt the protocol. Timeouts terminate the worker (a running call cannot be
interrupted safely); crashes are detected by EOF on the channel. Process isolation separates
dependencies; it is not a security sandbox.
