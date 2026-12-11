---
description: Install Isora and run explain, repair and partition on a small conflicting project with local wheels, no network needed.
---

# Getting started

## How do I install Isora?

```bash
pip install isora
```

Isora needs Python 3.10 or newer and uses `pip install --dry-run --report` for general resolution.
It finds pip automatically, including inside `uvx` and `pipx` environments.

## How do I see a conflict explained?

The repository has a small demo project that conflicts on purpose. It uses local wheels, so it
needs no network:

```bash
git clone https://github.com/lmwmason/Isora && cd Isora
python examples/conflict-demo/make_demo.py /tmp/demo
isora explain   --project /tmp/demo
isora repair    --project /tmp/demo
isora partition --project /tmp/demo
```

`isora explain` prints the minimal conflicting set and why:

```
1 finding(s) (resolved):
  [metadata-conflict] conflict: new-app, old-app<2 cannot be installed together
  base-lib: no version satisfies all of
      >=2        root requirement requires new-app -> new-app==1.0 requires base-lib>=2
      <2         root requirement requires old-app<2 -> old-app==1.0 requires base-lib<2
      (versions considered: 2.0, 1.0)
```

`isora repair` ranks changes that make the project resolvable and validates each by a full
resolution. It changes nothing unless you pass `--apply N --yes`. `isora partition` finds the fewest
environments in which every requirement can be installed.

## What does Isora read?

`pyproject.toml` (including PEP 735 dependency groups), `requirements.txt` (with `-r` and `-c`),
`uv.lock`, `poetry.lock` and the installed environment. Choose the source with `--source`
(`auto`, `lock`, `installed`, `resolve`) on commands that offer it.

## Next steps

- [Fix a dependency conflict](guides/fix-a-conflict.md) step by step
- [CLI reference](cli.md)
- [Capabilities and limits](concepts/capabilities-and-limits.md)
