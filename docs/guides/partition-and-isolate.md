---
description: Split Python requirements that cannot share one environment into the fewest consistent environments with isora partition, then create and run them with isora isolate.
---

# Partition and isolate

## What does partitioning do?

When no single environment can satisfy every requirement, `isora partition` groups the
requirements into the fewest environments in which each group is consistent:

```bash
isora partition --project .
```

- The default solver is greedy (best of three orderings). `--exact` runs an exhaustive search for
  the proven minimum on small inputs.
- Keep requirements together or apart with `--together A,B` and `--apart A,B`.
- `--save FILE` writes a lockfile.
- Groups are verified by a full resolution before they are reported.

## How do I create and use the environments?

```bash
isora isolate --allow-install            # one environment per partition
isora run --requirement "pkg==1.0" -- python script.py
isora env list
```

`isolate` partitions the requirements, then creates or reuses one environment per group. `run`
executes a command with that environment first on `PATH`, and its exit status is the command's.
Creating environments needs `--allow-install`. Environments are not security sandboxes.

## When do I need separate processes instead?

If two versions must run inside one Python program, see
[Multiple versions in one program](multiple-versions.md).
