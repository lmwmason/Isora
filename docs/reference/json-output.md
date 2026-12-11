---
description: Versioned JSON schemas for Isora's machine-readable output, with exit codes and error format.
---

# JSON output

Every analysis command supports `--json`. Output follows versioned schemas that ship with the
package and load with `isora.schemas.load(name)`:

| Schema | Produced by |
|---|---|
| `isora.check/1` | `check`, `explain` |
| `isora.impact/1` | `impact` |
| `isora.repair-plan/1` | `repair` (each entry of `plans[]`) |
| `isora.diff/1` | `diff` |
| `isora.partition/1` | `partition` |
| `isora.verify/1` | `verify` |
| `isora.matrix/1` | `matrix` |

```python
import isora.schemas

schema = isora.schemas.load("check")
```

## Errors

With `--json`, errors are printed as `{"error", "message", "exit_code"}`.

| Exit code | Meaning |
|---|---|
| 0 | ok |
| 1 | conflict found or CI policy failed |
| 2 | usage error |
| 3 | requirements unresolvable (also pip or Python incompatibility) |
| 4 | environment or infrastructure problem |
| 5 | invalid configuration, requirement or lockfile |

See the [CLI reference](../cli.md) for the command table.
