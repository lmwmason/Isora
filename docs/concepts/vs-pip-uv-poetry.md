---
description: How Isora relates to pip, uv and Poetry: it explains and repairs failed resolutions and does not replace your package manager.
---

# Isora, pip, uv and Poetry

## Does Isora replace pip, uv or Poetry?

No. Use your package manager for installation. Isora is for when a resolution fails and you need to
know why, what the smallest change is, or whether the requirements can share an environment at
all. If loosening one pin fixes your error, you do not need Isora.

## How does Isora resolve?

Isora uses `pip install --dry-run --report` for general-purpose resolution and finds pip
automatically, including in `uvx` and `pipx` environments. For an offline directory of stable wheels
compatible with the running interpreter, `WheelhouseResolver` resolves directly from wheel metadata
and returns pinned artifacts with SHA-256 hashes. It reads `pyproject.toml`, `requirements.txt`
(with `-r` and `-c`), `uv.lock`, `poetry.lock` and the installed environment.

The wheelhouse backend uses the running interpreter's markers and filters wheels by
`Requires-Python`. It ranks compatible artifacts by platform and build tag, resolves declared
extras, and rejects ambiguous artifacts and direct URLs. For a larger wheel directory, pass
`workers=4` to parallelize the initial scan.

```python
from isora.repair import repair_roots
from isora.resolver import WheelhouseResolver

plans = repair_roots(
    WheelhouseResolver("wheelhouse"),
    ["app==1.0", "plugin==1.0"],
    protected=["plugin"],
    first_valid=True,
    include_partition=False,
)
```

From a script or coding agent, the same local backend needs no Python:

```bash
isora repair --wheelhouse ./wheels --first-valid --json
```

## How fast is it compared with uv?

Isora's optional native components were faster than uv on the workloads measured, and the default
`pip install isora` path is slower than uv. Scope, charts and the cases where uv is ahead are in
[Benchmarks](../benchmarks.md). The limits of what the resolver supports are in
[Capabilities and limits](capabilities-and-limits.md).
