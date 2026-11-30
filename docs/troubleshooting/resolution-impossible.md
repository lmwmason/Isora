# pip "ResolutionImpossible" / "conflicting dependencies"

## The error

```
ERROR: Cannot install new-app==1.0 and old-app==1.0 because these package versions have conflicting dependencies.

The conflict is caused by:
    old-app 1.0 depends on base-lib<2
    new-app 1.0 depends on base-lib>=2
...
ERROR: ResolutionImpossible: for help visit https://pip.pypa.io/en/latest/topics/dependency-resolution/#dealing-with-dependency-conflicts
```

(Real pip 26 output, produced from the local demo in `examples/conflict-demo`.)

## Root cause

Two requirements (directly or through their dependencies) constrain the same package to ranges that do not overlap. pip stops at the first proof of impossibility and names the packages it was reasoning about; it does not search for the smallest change that would fix it.

## Conventional solutions (try these first)

1. Loosen or remove a version pin you wrote yourself (`old-app<2` -> `old-app`).
2. Upgrade the package whose newest release supports the newer dependency.
3. Use `pip install --dry-run --report -` to see what pip would pick.
4. If one of the two packages is optional, drop it.

If one of these works, you do not need Isora.

## When Isora helps

- You have several conflicting requirements and want the *smallest* validated edit, ranked, rather than trial and error.
- The conflict only appears with three or more requirements (every pair is fine) and pip's message is hard to read.
- Nothing can be loosened and you need to know which requirements must live in separate environments.

## Install and run

Isora is not on PyPI yet. From a local checkout or a built wheel:

```bash
pip install .                      # or: uvx --from dist/isora-*.whl isora --version
```

After the owner publishes the package this becomes `pip install isora` / `uvx isora`.

```bash
python examples/conflict-demo/make_demo.py /tmp/demo     # builds local wheels, no network
isora explain --json   --project /tmp/demo               # why: minimal conflicting set + causal chains
isora repair  --dry-run --json --project /tmp/demo       # ranked, resolver-validated fixes (nothing is changed)
isora partition --json --project /tmp/demo               # last resort: separate environments
```

## Expected structured results

- `explain --json` -> schema `isora.check/1`; `explanation.core` is `["new-app", "old-app<2"]`; `explanation.evidence` contains `base-lib: no version satisfies all of` with one chain per requirement. Exit code 1 (conflict found).
- `repair --dry-run --json` -> `plans[]` of schema `isora.repair-plan/1`. Plans of kind `constraint-change` rank before `partition`. Every plan has `"validated": true`, meaning the resolver accepted the full resulting requirement set. It does not mean the code works.
- `partition --json` -> schema `isora.partition/1`, `environment_count` 2.

## Limitations and recovery

- Results come from package metadata and the resolver; runtime compatibility is not tested.
- `repair` never edits files. `isora repair --apply N --yes` writes plan N to `pyproject.toml` (or `requirements.txt`), creates `<file>.isora-bak`, and restores it automatically if the edited file no longer resolves. To undo manually: copy the `.isora-bak` file back.
- A repair that relaxes your constraint is marked `relaxes: true`; review it.
