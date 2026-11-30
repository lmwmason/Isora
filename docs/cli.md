# CLI reference

Common options: `--project DIR`, `--json`, `-q/--quiet`, `-v/--verbose`, and `--offline` (not on `doctor`).
Exit codes: **0** ok · **1** conflict found or CI policy failed · **2** usage error · **3** requirements unresolvable (also pip/Python incompatibility) · **4** environment or infrastructure problem · **5** invalid configuration, requirement or lockfile.
With `--json`, errors are printed as `{"error", "message", "exit_code"}`.

| Command | Reads | Writes | Schema |
|---|---|---|---|
| `isora check [--source auto\|lock\|installed\|resolve] [--ci]` | manifests, lock, installed env | nothing | `isora.check/1` |
| `isora tree [--source S] [--reverse NAME] [--depth N]` | same | nothing | graph (`nodes`, `edges`, `roots`) |
| `isora explain [NAME] [--source S]` | same | nothing | `isora.check/1` (no NAME) |
| `isora impact CHANGE... [--baseline resolve\|lock]` | manifests, index | nothing | `isora.impact/1` |
| `isora repair [--strategy S] [--limit N] [--dry-run] [--apply N [--yes]]` | manifests, index | only with `--apply N --yes`: the manifest + `<file>.isora-bak` | `{conflict, check, plans[]}` of `isora.repair-plan/1` |
| `isora diff OLD [NEW] [--resolve] [--ci]` | Git objects (`git show`) | nothing | `isora.diff/1` |
| `isora partition [REQ...] [--exact] [--together A,B] [--apart A,B] [--save FILE]` | manifests, index | `--save` writes a lockfile | `isora.partition/1` |
| `isora doctor` | environment | creates the cache dir | `{ok, checks[]}` |

CHANGE syntax: `pkg==1.2` (add/upgrade/downgrade/change constraint), `-pkg` or `remove:pkg`, `python:3.11`.
Repair strategies: `minimal-change` (default), `minimal-movement`, `preserve-direct`, `prefer-newer`, `prefer-stable`, `upgrade`, `downgrade`, `partition`.

## Configuration (optional)

`[tool.isora]` in `pyproject.toml`; unknown keys are rejected. Precedence: CLI flag > `[tool.isora]` > default.

```toml
[tool.isora]
strategy = "minimal-change"
protected = ["numpy"]          # repair never changes these
offline = false
index-url = "https://example.invalid/simple"   # credentials are never written to lockfiles
find-links = ["./wheels"]

[tool.isora.ci]
fail-on-conflicts = true
fail-on-new-conflicts = true
fail-on-protected-change = false
fail-on-python-incompatible = false
```

## Not implemented yet

`verify`, `matrix`, `isolate`, `run`, `env`, `cache`, and the `Session` runtime are planned; they are absent from the CLI on purpose.
