"""Matrix execution: resolve, install and verify each cell, with caching and limits."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..analysis.conflict import explain_conflict
from ..config import Config
from ..environment.manager import EnvironmentManager
from ..exceptions import (
    IsoraError,
    NoMatchingDistribution,
    PythonIncompatible,
    ResolutionError,
    ResolutionImpossible,
)
from ..metadata import normalize_name, parse_requirement
from ..paths import cache_dir
from ..reporting import schema_id
from ..resolver.base import IndexConfig
from ..resolver.cache import CachedResolver
from ..resolver.pip import PipResolver
from ..verification.verify import spec_from_resolution, verify_specs
from .plan import Cell, MatrixPlan

__all__ = ["CellResult", "run_matrix", "tree_digest"]

_SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    "node_modules",
}


@dataclass
class CellResult:
    """Outcome of one matrix cell."""

    cell: Cell
    status: str  # one of verify evidence levels, or failed/unresolvable/unsupported/skipped/...
    evidence: str
    detail: dict[str, Any]
    seconds: float
    cached: bool = False

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation."""
        return {
            "python": self.cell.python,
            "values": dict(self.cell.values),
            "status": self.status,
            "evidence": self.evidence,
            "detail": self.detail,
            "seconds": round(self.seconds, 3),
            "cached": self.cached,
        }


def tree_digest(root: Path) -> str:
    """Cheap content digest of a project tree (path, size, mtime) for result caching."""
    h = hashlib.sha256()
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for f in sorted(files):
            p = Path(dirpath) / f
            try:
                st = p.stat()
            except OSError:
                continue
            h.update(f"{p.relative_to(root)}:{st.st_size}:{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def _apply(base: Sequence[str], values: Sequence[tuple[str, str]]) -> list[str]:
    names = {normalize_name(parse_requirement(v).name) for _, v in values}
    kept = [r for r in base if normalize_name(parse_requirement(r).name) not in names]
    return sorted([*kept, *(v for _, v in values)])


def run_matrix(
    plan: MatrixPlan,
    base_requirements: Sequence[str],
    *,
    project_root: Path,
    config: Config,
    index: IndexConfig,
    imports: Sequence[str] = (),
    test_command: Sequence[str] | None = None,
    authorize_install: bool,
    authorize_tests: bool,
    jobs: int = 1,
    max_envs: int = 20,
    timeout: float = 300.0,
    memory_mb: int | None = None,
    use_cache: bool = True,
    backend: str = "auto",
    extra_requirements: Sequence[str] = (),
) -> dict[str, Any]:
    """Execute ``plan`` and return a report of schema ``isora.matrix/1``.

    Raises:
        IsoraError: More cells than ``max_envs``, or a memory limit with parallel jobs.
    """
    if len(plan.cells) > max_envs:
        raise IsoraError(
            f"matrix has {len(plan.cells)} runnable cells (> --max-envs {max_envs}); "
            "choose a reduction strategy or raise the limit explicitly"
        )
    if memory_mb is not None and jobs > 1:
        raise IsoraError("--memory-mb requires --jobs 1")
    project_digest = tree_digest(project_root) if use_cache else ""
    results_dir = cache_dir() / "matrix-results"
    started = time.perf_counter()

    def one(cell: Cell) -> CellResult:
        t0 = time.perf_counter()
        interp = plan.interpreters[cell.python]
        assert interp is not None
        roots = _apply(base_requirements, cell.values)
        resolver = CachedResolver(
            PipResolver(index, python=interp, constraints=()),
            f"{index.digest()}|{interp}",
            cache_dir() / "resolutions" if use_cache else None,
        )
        try:
            res = resolver.resolve(roots)
        except ResolutionImpossible as exc:
            expl = explain_conflict(resolver, roots)
            msg = expl.message if expl else str(exc)
            return CellResult(
                cell,
                "unresolvable",
                "metadata-conflict",
                {"message": msg},
                time.perf_counter() - t0,
            )
        except (NoMatchingDistribution, PythonIncompatible) as exc:
            return CellResult(
                cell,
                "unsupported",
                "unknown",
                {"message": str(exc)[:500]},
                time.perf_counter() - t0,
            )
        except ResolutionError as exc:
            return CellResult(
                cell,
                "infrastructure-failure",
                "unknown",
                {"message": str(exc)[:500]},
                time.perf_counter() - t0,
            )
        spec = spec_from_resolution("cell", roots, res, interp)
        key = hashlib.sha256(
            json.dumps(
                [
                    spec.fingerprint,
                    project_digest,
                    list(imports),
                    list(test_command or []),
                    list(extra_requirements),
                    authorize_install,
                    authorize_tests,
                    timeout,
                    memory_mb,
                ],
                sort_keys=True,
            ).encode()
        ).hexdigest()
        cache_file = results_dir / f"{key}.json"
        if use_cache and cache_file.is_file():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
                return CellResult(
                    cell,
                    data["status"],
                    data["evidence"],
                    data["detail"],
                    time.perf_counter() - t0,
                    True,
                )
            except (OSError, ValueError, KeyError):
                pass
        manager = EnvironmentManager(index=index, backend=backend, python=interp)
        rec = verify_specs(
            [spec],
            manager,
            resolver=resolver,
            imports=imports,
            test_command=test_command,
            authorize_install=authorize_install,
            authorize_tests=authorize_tests,
            timeout=timeout,
            project_root=project_root,
            extra_requirements=extra_requirements,
            memory_mb=memory_mb,
        )
        env = rec.environments[0]
        if env.infrastructure_failure:
            status = "infrastructure-failure"
        elif env.installation == "not-authorized":
            status = "not-authorized"
        elif env.installation == "unsupported-platform":
            status = "unsupported"
        else:
            status = rec.evidence
        detail = env.to_dict()
        result = CellResult(cell, status, rec.evidence, detail, time.perf_counter() - t0)
        timed_out = (
            env.tests == "timeout" or "timeout" in env.details.get("import_errors", {}).values()
        )
        if (
            use_cache
            and not timed_out
            and status in ("installed", "import-verified", "test-verified", "failed")
        ):
            try:
                results_dir.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(
                    json.dumps({"status": status, "evidence": rec.evidence, "detail": detail}),
                    encoding="utf-8",
                )
            except OSError:
                pass
        return result

    if jobs <= 1:
        results = [one(cell) for cell in plan.cells]
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(one, plan.cells))
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    failures = [
        f"{r.cell.label}: {r.status}"
        + (f" ({r.detail.get('message')})" if r.detail.get("message") else "")
        for r in results
        if r.status in ("failed", "unresolvable", "unsupported", "infrastructure-failure")
    ]
    return {
        "schema": schema_id("matrix"),
        "plan": plan.to_dict(),
        "options": {
            "imports": list(imports),
            "test_command": shlex.join(test_command) if test_command else None,
            "jobs": jobs,
            "timeout": timeout,
            "memory_mb": memory_mb,
            "cache": use_cache,
        },
        "cells": [r.to_dict() for r in results],
        "skipped": plan.to_dict()["skipped"],
        "summary": counts,
        "failures": failures,
        "seconds": round(time.perf_counter() - started, 3),
        "note": "virtual environments are not security sandboxes",
    }
