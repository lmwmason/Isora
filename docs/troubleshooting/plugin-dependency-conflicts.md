# Plugin dependency conflicts

## Symptom

An application loads third-party plugins, and plugin A needs `lib<2` while plugin B needs `lib>=2`. Installing both fails.

## Root cause

One interpreter holds one version of each package.

## Conventional solutions

Ask one plugin to relax its pin; vendor the library; run plugins as separate processes (e.g. pyisolate, depfix for pure-Python cases).

## When Isora helps

`isora partition` computes the smallest practical set of consistent environments for the plugins' requirements, validates each with the resolver, and explains each separation. Use `--together` / `--apart` for grouping constraints and `--exact` for a proven minimum on small inputs.

## Install and run

Isora is not on PyPI yet. From a local checkout or a built wheel:

```bash
pip install .                      # or: uvx --from dist/isora-*.whl isora --version
```

After the owner publishes the package this becomes `pip install isora` / `uvx isora`.

```bash
isora partition plugin-a plugin-b plugin-c --exact --json
```

`isora.partition/1`: `environment_count`, `optimal` (true only for `--exact`), `environments[].roots/packages`, `separations[]`.

## Limitations

`isora isolate --allow-install` creates the environments and `isora.Session` runs them side by side (calls and results are copied or become handles; callbacks from a worker into the host are not supported). Process isolation would not be a security sandbox.
