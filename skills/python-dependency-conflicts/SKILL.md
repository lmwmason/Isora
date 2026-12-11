---
name: python-dependency-conflicts
description: Use when pip or uv fails with ResolutionImpossible, "conflicting dependencies" or "No solution found", or before upgrading a package whose effect on other pins is unknown.
---

# Python dependency conflicts with Isora

Install once: `pip install isora`. Work read-only first; every command takes `--project DIR` and `--json`.

1. `isora explain --json` shows the minimal conflicting set and why.
2. `isora repair --dry-run --json` lists ranked, resolver-validated plans. Nothing is written.
3. Show the plans and apply one only with the user's approval: `isora repair --apply N --yes` (creates a `.isora-bak` backup).
4. If the roots cannot share an environment, `isora partition --json` splits them.
5. Before an upgrade, `isora impact "pkg==X" --json` predicts changes. Runtime behaviour is always reported "unknown".

Exit codes: 0 ok, 1 conflict or policy failure, 2 usage, 3 unresolvable, 4 environment error, 5 invalid input.
Report the evidence level you obtained. Source builds are not evaluated; use pip or uv for ordinary installs.
