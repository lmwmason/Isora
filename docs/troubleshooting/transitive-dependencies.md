# Transitive dependency conflicts

## Symptom

You depend on `a` and `b`; neither mentions `dep`, yet installation fails or `dep` is at an unexpected version.

## Root cause

`a` requires `dep<2` and `b` requires `dep>=2` somewhere down their trees. The conflict belongs to your *combination*, not to either package.

## Conventional solutions

`pipdeptree --reverse --packages dep`, `pip install --dry-run`, or a constraints file (`-c constraints.txt`) that pins `dep` while you search for compatible releases of `a` and `b`.

## When Isora helps

`isora explain` prints, for the package nobody can satisfy, one provenance chain per requirement:

```
base-lib: no version satisfies all of
    >=2        root requirement requires new-app -> new-app==1.0 requires base-lib>=2
    <2         root requirement requires old-app<2 -> old-app==1.0 requires base-lib<2
    (versions considered: 2.0, 1.0)
```

(Real output of the demo project.)

## Install and run

Isora is not on PyPI yet. From a local checkout or a built wheel:

```bash
pip install .                      # or: uvx --from dist/isora-*.whl isora --version
```

After the owner publishes the package this becomes `pip install isora` / `uvx isora`.

```bash
isora explain --json
isora tree --reverse base-lib
```

## Limitations

Chains are computed from each requirement resolved on its own; they show *a* sufficient explanation, and the conflict core is minimal but not necessarily unique.
