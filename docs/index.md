---
description: Isora explains why Python requirements conflict, plans the smallest validated repair, and splits requirements that cannot share one environment. Install with pip install isora.
---

# Isora: fix Python dependency conflicts

When `pip install` fails with `ResolutionImpossible` or uv reports "No solution found", Isora
explains the conflict, ranks minimal repairs that the resolver accepts, verifies a chosen one in a
separate environment, and can split requirements that cannot share an environment. It runs locally
with no API key.

```bash
pip install isora
isora explain   --project .   # why it conflicts, with causal chains (read-only)
isora repair    --project .   # ranked, resolver-validated fixes (read-only unless --apply N --yes)
isora partition --project .   # fewest consistent environments
```

Add `--json` to any analysis command for versioned machine-readable output.

## Where do I start?

| I want to... | Read |
|---|---|
| Try it on a conflict in two minutes | [Getting started](getting-started.md) |
| Fix a failing `pip install` | [Fix a dependency conflict](guides/fix-a-conflict.md) |
| Look up an error message | [Troubleshooting](troubleshooting/README.md) |
| Run two versions of one package in one program | [Multiple versions in one program](guides/multiple-versions.md) |
| Split requirements across environments | [Partition and isolate](guides/partition-and-isolate.md) |
| Check conflicts in CI | [Dependency checks in CI](guides/ci.md) |
| Let a coding agent use Isora | [Coding agents](agents.md) |
| Know what it cannot do | [Capabilities and limits](concepts/capabilities-and-limits.md) |
| See the measurements | [Benchmarks](benchmarks.md) |

## What is Isora not?

Isora is not a package manager. Use pip or uv to install, and Isora when a resolution fails and you
need to know why or what to change. If loosening one pin fixes your error, you do not need it.
See [Isora, pip, uv and Poetry](concepts/vs-pip-uv-poetry.md).

Isora is at version 0.x, so the API may still change. The README on
[GitHub](https://github.com/lmwmason/Isora#readme) has the same overview, and a machine-readable
summary is available at [llms.txt](llms.txt).
