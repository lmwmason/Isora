# Isora

Isora explains why Python requirements conflict, plans the smallest validated repair, and splits
requirements that cannot share one environment. When pip or uv reports "no solution", it looks for
the smallest change that makes one and re-checks it.

```bash
pip install isora
isora explain   --project .   # why it conflicts, with causal chains (read-only)
isora repair    --project .   # ranked, resolver-validated fixes (read-only unless --apply N --yes)
isora partition --project .   # fewest consistent environments
```

Add `--json` for the versioned machine-readable output. Start with the [CLI reference](cli.md), or
see [coding agents](agents.md) for the agent workflow. The README on
[GitHub](https://github.com/lmwmason/Isora#readme) lists what the resolver can and cannot do, and the
[benchmarks](benchmarks.md) state their scope. Isora is at version 0.x, so the API may still change.

A machine-readable summary is available at [llms.txt](llms.txt).
