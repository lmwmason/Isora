# NumPy version conflicts (1.x vs 2.x)

## The errors

```
A module that was compiled using NumPy 1.x cannot be run in
NumPy 2.0.0 as it may crash. To support both 1.x and 2.x
versions of NumPy, modules must be compiled with NumPy 2.0.
```

```
ERROR: Cannot install <pkg-a> and numpy==2.2.0 because these package versions have conflicting dependencies.
(shape of pip's message; package names and versions vary)
```

## Root cause

Compiled extensions are built against a NumPy ABI. Binary wheels built against NumPy 1.x can fail under 2.x, and many packages pin `numpy<2` or `numpy>=2`. Two such packages cannot share one environment.

## Conventional solutions

1. Upgrade every compiled dependency to releases built for NumPy 2.
2. Pin `numpy<2` project-wide until they are available.
3. Separate virtual environments or containers.

## When Isora helps

- To *predict* before changing: `isora impact "numpy==2.2.0"` lists what the resolver would add/remove/upgrade/downgrade and whether the set still resolves. It labels runtime behaviour `unknown`: metadata cannot show ABI breakage that packages do not declare.
- When some packages truly require NumPy 1.x and others NumPy 2.x: `isora partition` computes the environments.

## Install and run

Isora is not on PyPI yet. From a local checkout or a built wheel:

```bash
pip install .                      # or: uvx --from dist/isora-*.whl isora --version
```

After the owner publishes the package this becomes `pip install isora` / `uvx isora`.

```bash
isora impact "numpy==2.2.0" --json
isora repair --dry-run --strategy preserve-direct --json
isora partition --json
```

## Expected results

`isora.impact/1` with `resolvable`, `changes[]`, `new_conflicts[]`, `affected_packages[]` and `runtime_compatibility: "unknown"` always. A `findings[]` entry of kind `api-risk` (level `inferred`) flags major-version changes that have dependents.

## Limitations

- Running NumPy 1.26.4 and 2.2.0 in one program works through `isora.Session` (verified locally on CPython 3.12; see `examples/numpy_two_versions.py`). Arrays cross the process boundary as copies. Both versions need wheels for the chosen interpreter: 1.26.4 has none for CPython 3.13+.
- Impact analysis resolves for the interpreter running Isora; wheels available for other Pythons are not considered.
