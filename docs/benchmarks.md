# Benchmarks

Only measured results are listed. Raw per-instance data: `benchmarks/results/`.

## Partitioning: greedy vs exhaustive reference

`python benchmarks/partition_vs_exact.py` (seed 1234, 40 random synthetic instances per size,
in-memory resolver, no network; Python 3.13, Linux x86_64). Each root depends on 1-2 of three
shared packages with random version constraints. "opt" = equal to the exhaustive solver.

| N roots | environment count = opt | (envs, packages) = opt | max env gap | greedy resolver calls (avg) | exact calls (avg) |
|---|---|---|---|---|---|
| 4 | 40/40 | 40/40 | 0 | 11.1 | 10.1 |
| 6 | 40/40 | 39/40 | 0 | 24.4 | 30.4 |
| 8 | 40/40 | 38/40 | 0 | 41.0 | 72.6 |
| 10 | 40/40 | 40/40 | 0 | 59.4 | 173.2 |

Before adding best-of-three orderings the same benchmark showed 158/160 optimal environment
counts (two instances one environment above the optimum), so the restart is a measured improvement.

What this does **not** show: behaviour on real package indexes, larger N, or other conflict
structures. The synthetic generator has far fewer packages than real dependency graphs.
Wall-clock times are not comparable to pip-backed runs, where each resolver call costs seconds;
resolver-call count is the relevant cost there.

## Not yet measured

CLI startup, impact/repair latency on real projects, comparison against pip/uv/pipdeptree,
the 100-case real-world corpus, memory on real graphs. These are open tasks in
`docs/development-status.md`.
