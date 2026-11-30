"""Resolver backed by ``pip install --dry-run --report``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Sequence

from packaging.markers import default_environment

from ..exceptions import (
    NoMatchingDistribution,
    ResolutionError,
    ResolutionImpossible,
)
from ..metadata import canonical_requirement, normalize_name, parse_requirement
from .base import IndexConfig, Resolution, ResolvedPackage, sanitize_url

__all__ = ["PipResolver", "merge_requirements"]


def merge_requirements(requirements: Sequence[str], env: dict[str, str] | None) -> list[str]:
    """Drop requirements whose marker is false for ``env`` and merge duplicate names.

    pip rejects the same name twice on one command line, so specifiers and
    extras of same-name requirements are combined into one requirement.
    Direct-URL requirements, and requirements with a marker when ``env`` is
    ``None`` (unknown target interpreter), are passed through unchanged.
    """
    merged: dict[str, tuple[set[str], list[str]]] = {}
    passthrough: list[str] = []
    for text in requirements:
        req = parse_requirement(text)
        if req.marker is not None:
            if env is None:
                passthrough.append(str(req))
                continue
            if not req.marker.evaluate({**env, "extra": ""}):
                continue
        if req.url:
            passthrough.append(str(req))
            continue
        extras, specs = merged.setdefault(normalize_name(req.name), (set(), []))
        extras.update(req.extras)
        specs.extend(str(s) for s in req.specifier)
    out = []
    for name in sorted(merged):
        extras, specs = merged[name]
        spec = ",".join(sorted(set(specs)))
        extra = f"[{','.join(sorted(extras))}]" if extras else ""
        out.append(f"{name}{extra}{spec}")
    return out + sorted(passthrough)


def _edges_requires(meta: dict[str, object]) -> tuple[str, ...]:
    raw = meta.get("requires_dist") or []
    return tuple(str(r) for r in raw) if isinstance(raw, list) else ()


class PipResolver:
    """Resolve with the pip installed for the target interpreter.

    Args:
        index: Package index configuration.
        python: Interpreter to resolve for. Defaults to the running one.
        timeout: Seconds before the pip subprocess is abandoned.
    """

    def __init__(
        self,
        index: IndexConfig | None = None,
        python: str | None = None,
        timeout: float = 600.0,
    ) -> None:
        self.index = index or IndexConfig()
        self.python = python
        self.timeout = timeout

    def _command(self, reqs: list[str]) -> list[str]:
        cmd = [sys.executable, "-m", "pip"]
        if self.python and os.path.realpath(self.python) != os.path.realpath(sys.executable):
            cmd += ["--python", self.python]
        cmd += [
            "install", "--dry-run", "--ignore-installed", "--quiet", "--no-input",
            "--disable-pip-version-check", "--report", "-", *self.index.pip_args(),
        ]  # fmt: skip
        return [*cmd, *reqs]

    def resolve(self, requirements: Sequence[str]) -> Resolution:
        """Resolve ``requirements`` for the target interpreter.

        Raises:
            ResolutionImpossible: pip found conflicting requirements.
            NoMatchingDistribution: a requirement has no installable candidate.
            ResolutionError: pip could not run or produced unusable output.
        """
        env = None if self.python else {k: str(v) for k, v in default_environment().items()}
        reqs = merge_requirements(requirements, env)
        canon = tuple(sorted(canonical_requirement(r) for r in requirements))
        if not reqs:
            return Resolution(canon, (), env or {})
        try:
            proc = subprocess.run(
                self._command(reqs),
                capture_output=True,
                text=True,
                timeout=self.timeout,
                env={**os.environ, "PIP_REQUIRE_VIRTUALENV": "0", "PIP_NO_INPUT": "1"},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ResolutionError(f"could not run pip: {exc}", requirements) from exc
        if proc.returncode != 0:
            raise _classify(proc.stderr, canon)
        try:
            report = json.loads(proc.stdout)
        except ValueError as exc:
            raise ResolutionError("pip produced an unreadable report", canon, proc.stderr) from exc
        return _from_report(report, canon)


def _classify(stderr: str, reqs: tuple[str, ...]) -> ResolutionError:
    low = stderr.lower()
    text = stderr.strip()
    summary = next(
        (ln.strip() for ln in stderr.splitlines() if ln.startswith("ERROR:")), "pip failed"
    )
    if "resolutionimpossible" in low or "conflicting dependencies" in low:
        return ResolutionImpossible(summary, reqs, text)
    if "no matching distribution" in low or "could not find a version" in low:
        return NoMatchingDistribution(summary, reqs, text)
    return ResolutionError(summary, reqs, text)


def _from_report(report: dict[str, object], reqs: tuple[str, ...]) -> Resolution:
    raw_env = report.get("environment")
    env = {str(k): str(v) for k, v in raw_env.items()} if isinstance(raw_env, dict) else {}
    items = report.get("install")
    if not isinstance(items, list):
        raise ResolutionError("pip report has no 'install' list", reqs)
    packages = []
    for item in items:
        meta = item["metadata"]
        info = item.get("download_info", {})
        hashes = info.get("archive_info", {}).get("hashes", {}) if isinstance(info, dict) else {}
        url = info.get("url") if isinstance(info, dict) else None
        packages.append(
            ResolvedPackage(
                name=normalize_name(meta["name"]),
                version=str(meta["version"]),
                requires=_edges_requires(meta),
                requires_python=meta.get("requires_python"),
                extras=tuple(sorted(item.get("requested_extras", []))),
                requested=bool(item.get("requested")),
                hashes=tuple(sorted(f"{k}:{v}" for k, v in hashes.items())),
                source=sanitize_url(url) if url else None,
            )
        )
    return Resolution(reqs, tuple(packages), env)
