---
description: What uv's "No solution found when resolving dependencies" means, how to read its cause chain, and how to find the smallest change that fixes it.
---

# uv: "No solution found when resolving dependencies"

## What does the message mean?

uv could not find a set of versions that satisfies every requirement. It prints a `cause:` chain
that ends with the requirements you wrote. For example, for `langchain>=0.3` and `pydantic<2`:

```text
error: No solution found when resolving dependencies
  cause: Because all of:
             langchain>=0.3.0,<=0.4.0.dev0
             ...
         depend on pydantic>=2.7.4,<3.0.0 ...
         And because you require langchain>=0.3 and pydantic<2, we can conclude that your requirements are unsatisfiable.
```

(Shortened; produced on 2026-12-11 with uv against PyPI.)

## How do I read it?

1. Find the last line: it names the requirements from your project that cannot hold together
   (`langchain>=0.3` and `pydantic<2` above).
2. Read upward: each `Because ... depend on X` line shows which dependency forces the clash.
3. Loosen one of the named requirements, then run the resolution again.

## Is there a shorter explanation?

`isora explain` prints the conflicting requirements and the dependency chain behind each side in a
fixed layout, and `isora repair` lists validated edits:

```bash
pip install isora
isora explain --project .
isora repair  --project .
```

For the same example it reports `pydantic: <2 -> (any)` as a validated change. See
[langchain and pydantic<2](langchain-pydantic-conflict.md) for the full output, and
[ResolutionImpossible](resolution-impossible.md) for pip's version of this error.
