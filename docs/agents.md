# Using Isora from coding agents and CI

No MCP server, skill, account, API key or configuration file is required.

```bash
uvx --from <wheel-or-path> isora explain --json     # isolated run; works without pip in the tool env
isora repair --dry-run --json                        # read-only
```

(After publication: `uvx isora explain --json`.)

## Decision guide
1. Run the conventional fix first (loosen/upgrade one pin). If installation then succeeds, stop.
2. Otherwise `isora explain --json`: read `explanation.core` and `explanation.evidence`.
3. `isora repair --dry-run --json`: choose the lowest-cost plan of kind `constraint-change` that does not set `relaxes: true` unless the user agreed to relax. `partition` plans mean no single environment exists.
4. Authorization: do not run `--apply N --yes` unless the user approved editing the manifest. Always run the project's tests afterward; a plan is validated by the resolver only.

## Reading results
- `level`: `metadata-conflict` (proven by package metadata), `inferred`, `unknown`. Never `verified` today, since Isora does not run tests yet.
- Output is deterministic for identical inputs and index state.
- Schemas: `isora.schemas.load("check" | "impact" | "repair-plan" | "diff" | "partition")`.

## CI
`isora check --ci`, `isora diff origin/main HEAD --ci --json`; exit 1 means a configured policy failed. See `docs/cli.md`.
