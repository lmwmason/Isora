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

## Execution commands (create files, run code)

These need explicit authorization flags. Virtual environments are **not** security sandboxes.

| Command | Authorization | Notes |
|---|---|---|
| `isora verify [--plan N] [--import M] [--test CMD --allow-tests] [--with REQ] --allow-install` | install: `--allow-install`; tests: `--allow-tests` | record `isora.verify/1` with evidence `metadata-validated < installed < import-verified < test-verified` or `failed` |
| `isora matrix --python 3.11,3.12 --vary "pkg==1,2" [--strategy full\|pairwise\|boundary] --allow-install` | same | without `--allow-install` it only prints the plan; `--max-envs`, `--jobs`, `--timeout`, `--memory-mb` limit work; `--memory-mb` requires `--jobs 1`; Pythons are never downloaded |
| `isora isolate [REQ...] --allow-install` | install | partitions, then creates/reuses one environment per partition |
| `isora run (--env FP \| --requirement REQ) -- CMD...` | creation needs `--allow-install` | runs CMD with the environment first on PATH; exit status is CMD's |
| `isora env list\|remove FP`, `isora cache info\|clean [--yes]` | `clean` needs `--yes` when non-interactive | |
| `repair --apply N --yes [--evidence FILE --min-evidence import-verified]` | explicit | requires an unsigned local verification record matching the plan and reaching the requested level |

Python API: `isora.Session(authorize_install=True)`; `session.load("numpy==1.26.4", module="numpy")`.

The default environment installer (`--backend auto`) uses pip. If uv is installed,
select it explicitly with `--backend uv` on commands that expose the option.

Use `isora repair --first-valid --max-changes 4` to try a quick validated
single-environment repair with up to four edited root constraints. With the
default `minimal-change` strategy, the shortcut relaxes editable constraints,
restores those satisfied by the selected versions, and validates the final set.
With a local wheelhouse, it can reuse pip's complete solution when the only
restored active constraints are exact pins on the selected stable versions.
Other changed requirement sets are resolved again. If the shortcut fails, the
guided search stops as soon as it finds a valid plan within the change limit.
Pass the same search flags to `verify --plan 1` when regenerating a plan.
On either command, `--wheelhouse DIR` selects offline, in-process resolution
of stable wheels compatible with the running interpreter. Project constraints
still apply. With installation authorization, verification installs the
selected artifacts from the same directory and checks their SHA-256 hashes. Human-readable
repair output shows the selected pin next to each applicable constraint edit.
