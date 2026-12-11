---
description: Check Python dependency conflicts in CI with the isora-action GitHub Action, isora check --ci and isora diff --ci.
---

# Dependency checks in CI

## How do I fail a CI job when requirements conflict?

Use the [`isora-action`](https://github.com/lmwmason/isora-action) GitHub Action. It installs Isora
and runs `isora explain`, so the step fails and prints the cause when the declared requirements
cannot be resolved together:

```yaml
- uses: actions/checkout@v4
- uses: actions/setup-python@v5
  with:
    python-version: "3.12"
- uses: lmwmason/isora-action@v0.1.2
```

Choose another command with `command:` (`explain`, `repair`, `partition`, `check`, `tree`,
`impact`, `diff`, `doctor`) and pass extra flags with `args:`. The Action is read-only: `--apply`
and `--yes` are rejected.

## How do I use Isora's own CI policy?

```bash
isora check --ci
isora diff origin/main HEAD --ci --json
```

Both exit with status 1 on a configured policy failure. Configure it in `pyproject.toml`:

```toml
[tool.isora.ci]
fail-on-conflicts = true
fail-on-new-conflicts = true
fail-on-protected-change = false
fail-on-python-incompatible = false
```

Exit codes: 0 ok, 1 conflict or policy failure, 2 usage error, 3 unresolvable, 4 environment
problem, 5 invalid input. See the [CLI reference](../cli.md).
