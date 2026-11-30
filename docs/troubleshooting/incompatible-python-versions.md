# Incompatible Python versions

## The error

```
ERROR: Package 'future-only' requires a different Python: 3.13.15 not in '>=99'
```

```
ERROR: Could not find a version that satisfies the requirement foo==1.0 (from versions: none)
```
(the second often means no wheel for your Python/platform.)

## Root cause

A distribution's `Requires-Python` excludes your interpreter, or no wheel/sdist matches your platform.

## Conventional solutions

Use a supported Python (`uv python install`, pyenv), pick a release that supports your version, or relax the pin.

## When Isora helps

- `isora check` reports `python` findings for pins whose `Requires-Python` excludes the target.
- `isora impact "python:3.11"` checks the *current* pins against a different target Python (level `inferred`; the set is not re-resolved for that interpreter).
- Isora raises `PythonIncompatible` (exit 3) for pip's message above.

## Install and run

Isora is not on PyPI yet. From a local checkout or a built wheel:

```bash
pip install .                      # or: uvx --from dist/isora-*.whl isora --version
```

After the owner publishes the package this becomes `pip install isora` / `uvx isora`.

```bash
isora check --source resolve --json
isora impact "python:3.11" --json
```

## Limitations

`isora matrix --python 3.11,3.12 --vary "numpy==1.26.4,2.2.0"` plans first (no work without `--allow-install`) and skips Pythons that are not installed. Isora never downloads interpreters.
