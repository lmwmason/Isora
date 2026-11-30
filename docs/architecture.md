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
| Data models | `metadata`, `resolver.base`, `graph` | implemented |
| Resolution | `resolver` (pip backend, in-memory backend, cache) | implemented |
| Partitioning | `partition` (greedy, exact, explanations) | implemented |
| Lockfile | `lockfile` (schema v1) | implemented |
| Project/manifests | `project` | planned (Priority A) |
| Impact, repair, diff | `impact`, `repair`, `diff` | planned (Priority A) |
| Verification, matrix | `verification`, `matrix` | planned (Priority B) |
| Environments | `environment` | planned |
| Runtime, transport, proxy, memory | `runtime`, `transport`, `proxy`, `memory` | planned (design in this file) |
| CLI | `cli` | planned |

## Partitioning

See the module docstring of `isora/partition/partitioner.py` for the formal
statement. Feasibility is monotone; every group is verified by a full resolver
call; `exact` is branch-and-bound limited to 12 units; `greedy` is a heuristic
and is never presented as optimal.

## Runtime design (planned)

Persistent subprocess workers speaking length-prefixed frames over pipes. No
pickle: a tagged JSON header plus out-of-band binary buffers. Objects other
than None/bool/int/float/str/bytes/list/tuple/dict (and optional NumPy arrays)
cross as handles with explicit release. Process isolation is not a sandbox.
