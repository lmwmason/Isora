"""Run NumPy 1.x and NumPy 2.x side by side in one program (needs network once).

    python examples/numpy_two_versions.py [PYTHON_EXECUTABLE]

Both versions need wheels for the chosen interpreter (CPython 3.9-3.12 for 1.26.4 + 2.2.0).
Installation of the two environments is authorized explicitly below.
"""

from __future__ import annotations

import sys

import isora


def main(python: str | None) -> None:
    with isora.Session(authorize_install=True, python=python) as session:
        old = session.load("numpy==1.26.4", module="numpy")
        new = session.load("numpy==2.2.0", module="numpy")
        print("old:", old.__version__, " new:", new.__version__)
        print("old sum:", old.arange(10).sum(), " new sum:", new.arange(10).sum())
        data = new.linspace(0.0, 1.0, 5)  # arrays cross as copies
        print("array from the NumPy 2 worker:", data.tolist() if hasattr(data, "tolist") else data)
        print("worker pids differ:", {w.pid for w in session.workers().values()})


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
