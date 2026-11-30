# Dependency upgrade failures

## Symptoms

`pip install -U pkg` backtracks for minutes, installs an old version, or fails with `ResolutionImpossible`; a Dependabot/Renovate PR cannot be merged.

## Root cause

The new release raises a floor or ceiling that clashes with something already pinned.

## Conventional solutions

`pip install -U pkg --dry-run`, upgrade blockers first, or use a constraints file.

## When Isora helps

```bash
isora impact "pkg==NEW" --json         # what changes, what conflicts (read-only)
isora diff main HEAD --json            # review a PR's dependency change from Git, no checkout
isora diff main HEAD --ci              # exit 1 per [tool.isora.ci] policy
```

`isora diff` reads files with `git show`; the working tree is untouched. Without a lockfile only declared requirements are compared (the output says so); `--resolve` resolves both sides (needs an index).

## Limitations

`diff` understands `pyproject.toml`, `requirements.txt` (with `-r`/`-c`), `uv.lock` and `poetry.lock`. `uv.lock` records exact pins, not ranges.
