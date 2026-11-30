"""Assemble a :class:`Manifest` from whatever a reader can see (disk or Git)."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

from ..exceptions import IsoraError
from .manifests import (
    Manifest,
    read_installed,
    read_poetry_lock,
    read_pyproject,
    read_requirements,
    read_uv_lock,
)

__all__ = ["Reader", "fs_reader", "git_reader", "load_manifest", "read_installed"]

Reader = Callable[[str], "str | None"]


def fs_reader(root: Path) -> Reader:
    """Read files below ``root``; paths that escape ``root`` are refused."""
    base = root.resolve()

    def read(rel: str) -> str | None:
        target = (base / rel).resolve()
        if base != target and base not in target.parents:
            return None
        try:
            return target.read_text(encoding="utf-8")
        except OSError:
            return None

    return read


def git_reader(root: Path, rev: str) -> Reader:
    """Read files from a Git revision without touching the working tree.

    Raises:
        IsoraError: If ``rev`` is not a commit-ish of the repository at ``root``.
    """
    if rev.startswith("-") or not rev:
        raise IsoraError(f"invalid revision {rev!r}")
    check = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    if check.returncode != 0:
        raise IsoraError(f"{rev!r} is not a Git revision in {root}")
    commit = check.stdout.strip()

    def read(rel: str) -> str | None:
        rel = rel.lstrip("./")
        out = subprocess.run(
            ["git", "-C", str(root), "show", f"{commit}:{rel}"], capture_output=True
        )
        return out.stdout.decode("utf-8", "replace") if out.returncode == 0 else None

    return read


def load_manifest(read: Reader, source: str = "project") -> Manifest:
    """Read declared requirements and, when a supported lockfile exists, its pins.

    Order: ``pyproject.toml`` (declared) then ``requirements.txt``; ``uv.lock``
    then ``poetry.lock`` for pins.
    """
    py = read("pyproject.toml")
    if py is not None:
        man = read_pyproject(py)
    elif read("requirements.txt") is not None:
        man = read_requirements("requirements.txt", read)
    else:
        raise IsoraError(
            "no supported manifest found (looked for pyproject.toml and requirements.txt)"
        )
    man.source = source
    if py is not None and not man.requirements and not man.groups:
        rq = read("requirements.txt")
        if rq is not None:
            alt = read_requirements("requirements.txt", read)
            man.requirements, man.constraints = alt.requirements, alt.constraints
            man.diagnostics += alt.diagnostics
    lock = None
    uv = read("uv.lock")
    if uv is not None:
        lock = read_uv_lock(uv)
    elif (pl := read("poetry.lock")) is not None:
        lock = read_poetry_lock(pl, man.requirements)
    if lock is not None:
        man.resolution = lock.resolution
        man.diagnostics += lock.diagnostics
        man.requires_python = man.requires_python or lock.requires_python
    return man
