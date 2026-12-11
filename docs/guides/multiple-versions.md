---
description: Run two incompatible versions of a Python package, such as NumPy 1.x and 2.x, in one program with isora.Session worker processes.
---

# Multiple versions in one program

## How do I run two versions of the same package in one script?

`isora.Session` loads each version in its own worker process. Two NumPy majors in one program
(verified locally on CPython 3.12; needs network once):

```python
import isora

with isora.Session(authorize_install=True, python="/path/to/python3.12") as session:
    old = session.load("numpy==1.26.4", module="numpy")
    new = session.load("numpy==2.2.0", module="numpy")
    print(old.__version__, new.__version__)  # 1.26.4 2.2.0
```

## What crosses the process boundary?

Values of simple types and NumPy arrays are copied. Everything else becomes a handle that forwards
calls to the worker. There is no pickle, and no claim that arbitrary objects behave transparently.

## What are the limits?

- Process isolation separates dependencies. It is not a security sandbox.
- Installing needs `authorize_install=True`.
- It helps when plugins or components talk through a narrow API. It does not help when objects of
  the two versions must be mixed freely.

See also [NumPy version conflicts](../troubleshooting/numpy-version-conflicts.md) and
[Partition and isolate](partition-and-isolate.md).
