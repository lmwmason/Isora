---
description: Fix a Python dependency conflict with Isora: explain the conflict, rank minimal repairs, verify the plan and apply it with a backup.
---

# Fix a dependency conflict

## How do I find out why pip or uv failed?

```bash
isora explain --project . --json
```

Read `core` and `evidence` in the JSON to locate the conflicting requirements. When
`minimum_cardinality` is true, the core is a proven smallest set. Without `--json` the same
information is printed in plain English. `explain` is read-only.

## How do I get a minimal-change repair?

```bash
isora repair --project . --dry-run
```

Each plan lists the requirement edits, the resulting pins and its evidence level. Every plan was
validated by a full resolution. `--dry-run` is the default and writes nothing.

Choose how plans are ranked with `--strategy`: `minimal-change` (default), `minimal-movement`,
`preserve-direct`, `prefer-newer`, `prefer-stable`, `upgrade`, `downgrade` or `partition`. Keep
packages fixed with `protected` in `[tool.isora]`
(see [Configuration](../cli.md#configuration-optional)).

For a quick validated single-environment repair, use `--first-valid --max-changes 4`. For an
offline directory of stable wheels compatible with the running interpreter, add
`--wheelhouse ./wheels`.

## How do I check that a plan works?

```bash
isora verify --plan 1 --allow-install --json
```

This installs the plan in an isolated environment. Add `--import MODULE` to check imports, and
`--test CMD --allow-tests` to run your tests. The record's evidence level is one of
`metadata-validated < installed < import-verified < test-verified`, or `failed`. Repeat the same
search flags you used for `repair`, including `--wheelhouse`, so plan numbers match.
Virtual environments are not security sandboxes.

## How do I apply a plan?

```bash
isora repair --project . --apply 1 --yes
```

This edits the manifest and writes `<file>.isora-bak`; it restores the file if the edit fails.
Without `--yes` it previews the change. To require evidence first, pass
`--evidence FILE --min-evidence import-verified`.

## When should I not use Isora?

If loosening one pin fixes your error, you do not need a tool. Each guide in
[Troubleshooting](../troubleshooting/README.md) lists the conventional fix first and says when Isora
adds nothing.
