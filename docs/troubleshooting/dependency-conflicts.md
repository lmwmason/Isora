# Python dependency conflicts: finding the cause

## Symptoms

- `pip install` fails with `ResolutionImpossible` (see [resolution-impossible.md](resolution-impossible.md)).
- `pip check` prints `pkg-a 1.0 has requirement dep<2, but you have dep 2.1`.
- An upgrade of one package silently downgrades or breaks another.

## Root cause

Every installed distribution declares `Requires-Dist` constraints. A conflict is a set of constraints with no common solution. The smallest such set (a *conflict core*) is what you need to change; the rest of the project is irrelevant.

## Conventional tools

- `pip check` for an installed environment.
- `pipdeptree` for the installed tree and reverse tree.
- `pip install --dry-run` to preview.

## When Isora helps

- You need the conflict core and causal chains for a *declared* requirement set, not just an installed environment: `isora explain`.
- Three-way conflicts: `isora explain` marks them `higher_order` when every pair resolves but the triple does not.

## Install and run

Isora is not on PyPI yet. From a local checkout or a built wheel:

```bash
pip install .                      # or: uvx --from dist/isora-*.whl isora --version
```

After the owner publishes the package this becomes `pip install isora` / `uvx isora`.

```bash
isora check --source installed        # pip-check style, offline, exit 1 on problems
isora explain --json                  # conflict core + chains for the declared requirements
isora tree --reverse numpy            # who depends on numpy
```

## Expected results

`isora.check/1`: `findings[]` with `kind` in `conflict | missing | python | cycle` and `level` `metadata-conflict` (proven by metadata) or `inferred`. Exit 0 no problems, 1 problems.

## Limitations

`--source installed` inspects the interpreter running Isora. Syntax Isora cannot read (VCS/URL requirements, `-e`) is reported in `diagnostics`, never silently dropped.
