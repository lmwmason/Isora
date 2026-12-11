---
description: Fix "Cannot install langchain and pydantic<2 because these package versions have conflicting dependencies" (pip ResolutionImpossible, uv No solution found), with the real pip, uv and Isora output.
---

# langchain and pydantic<2: ResolutionImpossible

## What does the error look like?

A project that requires `langchain>=0.3` and `pydantic<2`:

```text
langchain>=0.3
pydantic<2
```

pip fails with:

```text
ERROR: Cannot install -r requirements.txt (line 1) and pydantic<2 because these package versions have conflicting dependencies.
...
    langchain 0.3.0 depends on pydantic<3.0.0 and >=2.7.4

To fix this you could try to:
1. loosen the range of package versions you've specified
2. remove package versions to allow pip to attempt to solve the dependency conflict

ERROR: ResolutionImpossible: for help visit https://pip.pypa.io/en/latest/topics/dependency-resolution/#dealing-with-dependency-conflicts
```

uv reports `No solution found when resolving dependencies` and ends with
`And because you require langchain>=0.3 and pydantic<2, we can conclude that your requirements are unsatisfiable.`

Both outputs are shortened. They were produced on 2026-12-11 with Python 3.12, pip and uv against
PyPI; later releases of the packages can change the exact text.

## What is the cause?

Every `langchain` release in the `>=0.3` range requires `pydantic>=2.7.4`, so `pydantic<2` and
`langchain>=0.3` cannot both hold.

## How do I fix it?

Loosen the `pydantic<2` constraint, or stop requiring `langchain>=0.3`. If nothing else in the
project needs Pydantic 1, removing `pydantic<2` is the conventional fix.

## What does Isora show?

```bash
pip install isora
isora explain --project .
```

```text
1 finding(s) (resolved):
  [metadata-conflict] conflict: langchain>=0.3, pydantic<2 cannot be installed together
  pydantic: no version satisfies all of
      >=2.7.4    root requirement requires langchain>=0.3 -> langchain==1.6.0 requires pydantic>=2.7.4
      <2         root requirement requires pydantic<2
```

`isora repair --project .` lists changes validated by a full resolution, each leaving your files
untouched:

```text
[1] constraint-change (cost 15.00, minimal-change) - validated by resolver
      pydantic: <2 -> (any)  [relaxes your constraint] (selects pydantic==2.14.4)
```

Candidates are metadata-validated, not tested: run your tests against the chosen one. See
[Fix a dependency conflict](../guides/fix-a-conflict.md) and
[ResolutionImpossible](resolution-impossible.md).
