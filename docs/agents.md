# Using Isora from coding agents and CI

Use Isora when a project has conflicting Python constraints, needs a proposed
upgrade checked against protected pins, or needs incompatible requirements
partitioned into separate environments. Use pip or uv for ordinary installs.

From an Isora checkout or wheel, the tool can be run without a service or an
API key:

```bash
uvx --from <wheel-or-checkout> isora explain --project . --json
isora repair --project . --dry-run --json
```

Use the offline resolver for a local directory of stable wheels compatible with the running interpreter:

```bash
isora repair --project . --wheelhouse ./wheels --first-valid --json
```

## From conflict to verified plan

1. Read the JSON explanation's `core` and `evidence` to locate the conflicting
   requirements. Treat `minimum_cardinality` as the flag for a proven smallest core.
2. Read each plan's `kind`, `changes`, `pins`, and `evidence`. Check that the
   proposed pin changes meet the project's goals before applying anything.
   A partition plan gives a validated way to run the roots in separate
   environments.
3. When installation is authorized, run `isora verify --plan N --allow-install
   --json` with the same search arguments, including `--wheelhouse` if used.
   Add `--allow-tests` only to execute authorized tests. Use the returned
   evidence level to distinguish metadata checks from installation, import,
   or test verification.
4. Apply a constraint-change plan with `isora repair --apply N --yes` only
   after the manifest edit is authorized. Repeat the planning flags so plan
   numbering is consistent.

Schemas are versioned and available through `isora.schemas.load(name)`.
`isora check --ci` and `isora diff origin/main HEAD --ci --json` return
exit status 1 on a configured policy failure. See [CLI reference](cli.md).
