"""Caching wrapper for resolvers (in memory, optionally on disk)."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..exceptions import ResolutionError, ResolutionImpossible
from ..metadata import canonical_requirement
from .base import Resolution, Resolver, resolution_from_dict, resolution_to_dict
from .pip import PipResolver

__all__ = ["CachedResolver"]


class CachedResolver:
    """Memoize ``inner`` by requirement set.

    Successful resolutions and genuine conflicts are cached; environmental
    errors are not. The disk cache expires entries after ``ttl`` seconds because
    package indexes change over time; use a lockfile for long-term reproducibility.

    Args:
        inner: The wrapped resolver.
        key_context: String identifying the index/interpreter configuration.
        cache_dir: Directory for the disk cache, or ``None`` for memory only.
        ttl: Lifetime of disk entries in seconds.
    """

    def __init__(
        self,
        inner: Resolver,
        key_context: str = "",
        cache_dir: Path | None = None,
        ttl: float = 3600.0,
    ) -> None:
        self.inner = inner
        self.key_context = key_context
        self.cache_dir = cache_dir
        self.ttl = ttl
        self._memory: dict[str, Resolution | ResolutionImpossible] = {}
        self._versions: dict[str, list[str]] = {}
        self.hits = 0
        self.misses = 0

    def _key(self, requirements: Sequence[str]) -> str:
        canon = sorted(canonical_requirement(r) for r in requirements)
        raw = json.dumps([self.key_context, canon])
        return hashlib.sha256(raw.encode()).hexdigest()

    def _disk_get(self, key: str) -> Resolution | ResolutionImpossible | None:
        if self.cache_dir is None:
            return None
        path = self.cache_dir / f"{key}.json"
        try:
            if time.time() - path.stat().st_mtime > self.ttl:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["kind"] == "conflict":
                return ResolutionImpossible(data["message"], data["requirements"], data["details"])
            return resolution_from_dict(data["resolution"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _disk_put(self, key: str, value: Resolution | ResolutionImpossible) -> None:
        if self.cache_dir is None:
            return
        if isinstance(value, ResolutionImpossible):
            data: dict[str, object] = {
                "kind": "conflict",
                "message": str(value),
                "requirements": list(value.requirements),
                "details": value.details,
            }
        else:
            data = {"kind": "ok", "resolution": resolution_to_dict(value)}
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.cache_dir, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, sort_keys=True)
            os.replace(tmp, self.cache_dir / f"{key}.json")
        except OSError:
            return

    def versions(self, name: str) -> list[str]:
        """Available versions of ``name`` (memoized); raises if the inner resolver cannot list."""
        if name not in self._versions:
            inner = getattr(self.inner, "versions", None)
            if not callable(inner):
                raise AttributeError("inner resolver cannot list versions")
            self._versions[name] = list(inner(name))
        return self._versions[name]

    @property
    def batches_local_pip(self) -> bool:
        """Independent pip queries can run concurrently against local package sources."""
        return type(self.inner) is PipResolver and (
            self.inner.index.uses_local_wheelhouse() and not self.inner.extra_args
        )

    def resolve_local_batch(
        self, sets: Sequence[Sequence[str]]
    ) -> list[Resolution | ResolutionError]:
        """Resolve independent local requests in order, retaining their individual failures."""
        results: dict[str, Resolution | ResolutionError] = {}
        pending: dict[str, Sequence[str]] = {}
        keys = []
        for requirements in sets:
            key = self._key(requirements)
            keys.append(key)
            if key in results or key in pending:
                self.hits += 1
                continue
            cached = self._memory.get(key) or self._disk_get(key)
            if cached is None:
                pending[key] = requirements
            else:
                self.hits += 1
                results[key] = self._memory[key] = cached

        def load(requirements: Sequence[str]) -> Resolution | ResolutionError:
            try:
                return self.inner.resolve(requirements)
            except ResolutionError as exc:
                return exc

        if len(pending) > 1 and self.batches_local_pip:
            with ThreadPoolExecutor(max_workers=4) as pool:
                results.update(zip(pending, pool.map(load, pending.values()), strict=True))
        else:
            results.update((key, load(reqs)) for key, reqs in pending.items())
        self.misses += len(pending)
        for key in pending:
            value = results[key]
            if isinstance(value, (Resolution, ResolutionImpossible)):
                self._memory[key] = value
                self._disk_put(key, value)
        return [results[key] for key in keys]

    def resolve(self, requirements: Sequence[str]) -> Resolution:
        """Return the cached result for ``requirements`` or delegate to ``inner``."""
        key = self._key(requirements)
        cached = self._memory.get(key) or self._disk_get(key)
        if cached is None:
            self.misses += 1
            try:
                cached = self.inner.resolve(requirements)
            except ResolutionImpossible as exc:
                cached = exc
            self._memory[key] = cached
            self._disk_put(key, cached)
        else:
            self.hits += 1
            self._memory[key] = cached
        if isinstance(cached, ResolutionImpossible):
            raise ResolutionImpossible(str(cached), cached.requirements, cached.details)
        return cached
