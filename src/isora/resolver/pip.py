"""Resolver backed by ``pip install --dry-run --report``."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Sequence

from packaging.markers import default_environment

from ..exceptions import (
    NoMatchingDistribution,
    PythonIncompatible,
    ResolutionError,
    ResolutionImpossible,
)
from ..metadata import canonical_requirement, normalize_name, parse_requirement
from .base import IndexConfig, Resolution, ResolvedPackage, sanitize_url
from .pipcmd import pip_base_command

__all__ = ["PipResolver", "merge_requirements"]


def merge_requirements(
    requirements: Sequence[str], env: dict[str, str] | None, merged_out: set[str] | None = None
) -> list[str]:
    """Drop requirements whose marker is false for ``env`` and merge duplicate names.

    pip rejects the same name twice on one command line, so specifiers and
    extras of same-name requirements are combined into one requirement.
    Direct-URL requirements, and requirements with a marker when ``env`` is
    ``None`` (unknown target interpreter), are passed through unchanged.
    """
    merged: dict[str, tuple[set[str], list[str]]] = {}
    seen_names: set[str] = set()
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
        key = normalize_name(req.name)
        if key in merged and merged_out is not None:
            merged_out.add(key)
        seen_names.add(key)
        extras, specs = merged.setdefault(key, (set(), []))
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
        constraints: Sequence[str] = (),
        extra_args: Sequence[str] = (),
        uploaded_prior_to: str | None = None,
    ) -> None:
        self.index = index or IndexConfig()
        self.python = python
        self.timeout = timeout
        self.constraints = tuple(constraints)
        self.extra_args = tuple(extra_args)
        self.uploaded_prior_to = uploaded_prior_to
        if uploaded_prior_to:
            self.extra_args += ("--uploaded-prior-to", uploaded_prior_to)

    def _command(self, reqs: list[str]) -> list[str]:
        cmd = list(pip_base_command(self.python))
        cmd += [
            "install",
            "--dry-run",
            "--ignore-installed",
            "--quiet",
            "--no-input",
            "--disable-pip-version-check",
            "--report",
            "-",
            *self.index.pip_args(),
            *self.extra_args,
        ]
        return [*cmd, *reqs]

    def _versions_before(self, name: str) -> list[str]:
        import json as _json
        import urllib.request

        from packaging.version import InvalidVersion, Version

        cutoff = (self.uploaded_prior_to or "").replace("Z", "+00:00")
        url = f"https://pypi.org/pypi/{name}/json"
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                data = _json.load(resp)
        except (OSError, ValueError) as exc:
            raise ResolutionError(f"cannot list versions of {name}: {exc}") from exc
        out = []
        for ver, files in data.get("releases", {}).items():
            times = [
                f["upload_time_iso_8601"].replace("Z", "+00:00")
                for f in files
                if not f.get("yanked")
            ]
            if times and min(times) < cutoff:
                try:
                    Version(ver)
                except InvalidVersion:
                    continue
                out.append(ver)
        return sorted(out, key=Version, reverse=True)

    def versions(self, name: str) -> list[str]:
        """List available versions of ``name`` (newest first) using ``pip index versions``."""
        if self.uploaded_prior_to:
            return self._versions_before(name)
        cmd = [*pip_base_command(self.python), "index", "versions", name]
        cmd += ["--disable-pip-version-check"]
        cmd += self.index.pip_args()
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ResolutionError(f"could not run pip: {exc}") from exc
        if out.returncode != 0:
            raise NoMatchingDistribution(f"cannot list versions of {name}", (name,), out.stderr)
        for line in out.stdout.splitlines():
            if line.startswith("Available versions:"):
                return [v.strip() for v in line.split(":", 1)[1].split(",") if v.strip()]
        return []

    def resolve(self, requirements: Sequence[str]) -> Resolution:
        """Resolve ``requirements`` for the target interpreter.

        Raises:
            ResolutionImpossible: pip found conflicting requirements.
            NoMatchingDistribution: a requirement has no installable candidate.
            ResolutionError: pip could not run or produced unusable output.
        """
        env = None if self.python else {k: str(v) for k, v in default_environment().items()}
        multi: set[str] = set()
        reqs = merge_requirements(requirements, env, multi)
        canon = tuple(sorted(canonical_requirement(r) for r in requirements))
        if not reqs:
            return Resolution(canon, (), env or {})
        cfile: str | None = None
        cmd = self._command(reqs)
        if self.constraints:
            fd, cname = tempfile.mkstemp(suffix=".txt")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("\n".join(self.constraints) + "\n")
            cfile = cname
            cmd[cmd.index("--report") : cmd.index("--report")] = ["-c", cname]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                env={**os.environ, "PIP_REQUIRE_VIRTUALENV": "0", "PIP_NO_INPUT": "1"},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ResolutionError(f"could not run pip: {exc}", requirements) from exc
        finally:
            if cfile is not None:
                os.unlink(cfile)
        if proc.returncode != 0:
            raise _classify(proc.stderr, canon, multi)
        try:
            report = json.loads(proc.stdout)
        except ValueError as exc:
            raise ResolutionError("pip produced an unreadable report", canon, proc.stderr) from exc
        return _from_report(report, canon)


def _classify(stderr: str, reqs: tuple[str, ...], multi: set[str]) -> ResolutionError:
    low = stderr.lower()
    text = stderr.strip()
    summary = next(
        (ln.strip() for ln in stderr.splitlines() if ln.startswith("ERROR:")), "pip failed"
    )
    if "resolutionimpossible" in low or "conflicting dependencies" in low:
        return ResolutionImpossible(summary, reqs, text)
    if "requires a different python" in low:
        return PythonIncompatible(summary.removeprefix("ERROR: "), reqs, text)
    if any(f"requirement {name}" in low for name in multi) and "from versions:" in low:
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
