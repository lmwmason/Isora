"""Resolve from the PyPI simple API with an optional native program, falling back to pip."""

from __future__ import annotations

import json
import os
import platform
import subprocess
from collections.abc import Sequence
from pathlib import Path

from packaging.markers import default_environment
from packaging.tags import sys_tags

from ..metadata import canonical_requirement, normalize_name, parse_requirement
from .base import IndexConfig, Resolution, ResolvedPackage, sanitize_url
from .pip import PipResolver, merge_requirements

__all__ = ["RemoteResolver"]

_PYPI = "https://pypi.org/simple"


class RemoteResolver:
    """Use ``isora-remote-resolve`` (set ``ISORA_REMOTE_RESOLVE``) for the default PyPI index.

    The program only handles wheels with separate metadata, for the running
    interpreter and without constraints. For anything else, or if it fails for
    any reason (including a genuine conflict), the request goes to pip, which
    produces the authoritative result and error. ``cache`` enables the
    program's HTTP-aware on-disk cache.
    """

    def __init__(
        self,
        index: IndexConfig | None = None,
        *,
        cache: str | Path | None = None,
        timeout: float = 120.0,
    ) -> None:
        self.index = index or IndexConfig()
        self.cache = str(Path(cache).expanduser()) if cache else None
        self.timeout = timeout
        self._pip = PipResolver(self.index)
        self._tags = [str(tag) for tag in sys_tags()]

    def _eligible(self) -> str | None:
        program = os.environ.get("ISORA_REMOTE_RESOLVE")
        index = self.index
        if (
            not program
            or index.no_index
            or index.extra_index_urls
            or index.find_links
            or (index.index_url or _PYPI).rstrip("/") != _PYPI
        ):
            return None
        return program

    def resolve(self, requirements: Sequence[str]) -> Resolution:
        """Resolve natively when possible, otherwise with pip."""
        program = self._eligible()
        env = {key: str(value) for key, value in default_environment().items()}
        roots = merge_requirements(requirements, env)
        if program is None or not roots or any(parse_requirement(r).url for r in roots):
            return self._pip.resolve(requirements)
        request = {
            "roots": roots,
            "env": env,
            "tags": self._tags,
            "python": platform.python_version(),
            "index": _PYPI,
            "cache": self.cache,
        }
        try:
            done = subprocess.run(
                [program],
                input=json.dumps(request),
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=True,
            )
            pins = json.loads(done.stdout)["pins"]
            packages = tuple(
                ResolvedPackage(
                    name=normalize_name(pin["name"]),
                    version=pin["version"],
                    requires=tuple(pin["requires"]),
                    requires_python=pin["requires_python"],
                    extras=tuple(sorted(pin["extras"])),
                    requested=bool(pin["requested"]),
                    hashes=(f"sha256:{pin['sha256']}",),
                    source=sanitize_url(pin["url"]),
                )
                for pin in pins
            )
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            return self._pip.resolve(requirements)
        canon = tuple(sorted(canonical_requirement(r) for r in requirements))
        return Resolution(canon, packages, env)
