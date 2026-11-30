# Incompatible package versions

## Symptoms

`ImportError`/`AttributeError` after an upgrade even though `pip check` passes; or two libraries each insisting on a different major version of a third.

## Root cause

Metadata ranges are promises by maintainers, not proofs. Resolvers prove only that *declared* ranges overlap.

## Conventional solutions

Read changelogs, pin the last working versions, run your test suite against candidates (`tox`/`nox`).

## When Isora helps

- `isora impact` shows the exact blast radius (changed and dependent packages) before you touch anything, and labels results `metadata-conflict`, `inferred` or `unknown`.
- `isora repair` ranks the smallest validated edits and never applies them without `--apply N --yes`.

## Install and run

Isora is not on PyPI yet. From a local checkout or a built wheel:

```bash
pip install .                      # or: uvx --from dist/isora-*.whl isora --version
```

After the owner publishes the package this becomes `pip install isora` / `uvx isora`.

```bash
isora impact "somepkg==3.0" --json
isora repair --strategy minimal-movement --json
```

## Limitations

Isora cannot detect runtime API breakage. Use `isora verify --plan N --test "pytest -q" --with pytest --allow-install --allow-tests` to install a plan in a separate environment and run your tests there; the record says `test-verified` only if they pass. Tests execute your code and third-party code; a virtual environment is not a sandbox.
