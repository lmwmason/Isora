---
description: Isora's Python API: Project, check, repair and partition, WheelhouseResolver, RemoteResolver and Session.
---

# Python API

The CLI, the Python API and the CI integration call the same functions.

## How do I check a project and get repairs from Python?

```python
import isora

project = isora.Project(".")
report = project.check("resolve")
if report.has_conflicts:
    for plan in report.repair(strategy="minimal-change"):
        print(plan.to_dict())
print(project.partition().explain())
```

## How do I plan a repair from a local wheelhouse?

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

## How do I resolve for several environments?

`resolve_forks()` resolves one requirement set for each environment you list and groups
environments with identical pins. It works on a local wheelhouse of pure-Python wheels and is not
uv-style universal resolution. See [Capabilities and limits](../concepts/capabilities-and-limits.md).

## How do I load two versions of a package?

`isora.Session` loads each version in its own worker process. See
[Multiple versions in one program](../guides/multiple-versions.md).

The API may still change before 1.0.
