"""Empirical verification of a dependency set in an isolated environment.

Stages are reported independently and never merged: resolution, installation,
metadata consistency, imports, tests. Evidence levels, weakest to strongest:

``unknown`` < ``metadata-validated`` < ``installed`` < ``import-verified`` < ``test-verified``

``failed`` is reported when any attempted stage failed. Running imports or tests
executes third-party and project code with your user's privileges; a virtual
environment is **not** a security sandbox. Test execution needs explicit authorization.
"""

from __future__ import annotations

import os
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import __version__
from ..analysis.check import check_resolution
from ..environment.manager import AuthorizationRequired, Environment, EnvironmentManager
from ..exceptions import (
    EnvironmentCreationError,
    NoMatchingDistribution,
    PythonIncompatible,
    ResolutionError,
)
from ..metadata import interpreter_info
from ..partitioning.plan import EnvironmentSpec
from ..reporting import schema_id
from ..resolver.base import Resolution, Resolver, fingerprint

__all__ = ["EVIDENCE_ORDER", "EnvVerification", "VerificationRecord", "verify_specs"]

EVIDENCE_ORDER = ("unknown", "metadata-validated", "installed", "import-verified", "test-verified")
_COUNTS = {k: re.compile(rf"(\d+) {k}") for k in ("passed", "failed", "skipped", "error", "errors")}


@dataclass
class EnvVerification:
    """Outcome of verifying one environment. Each stage is independent."""

    name: str
    roots: tuple[str, ...]
    fingerprint: str | None
    resolution: str = "metadata-validated"  # metadata-validated | failed | unsupported-platform
    installation: str = "skipped"  # ok | failed | skipped | not-authorized | unsupported-platform
    consistency: str = "skipped"  # ok | failed | skipped
    imports: str = "skipped"  # ok | failed | skipped
    tests: str = "skipped"  # passed | failed | timeout | skipped | not-authorized
    infrastructure_failure: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    seconds: dict[str, float] = field(default_factory=dict)

    @property
    def evidence(self) -> str:
        """Strongest evidence reached, or ``failed``."""
        if (
            "failed" in (self.resolution, self.installation, self.consistency, self.imports)
            or self.tests in ("failed", "timeout")
            or self.infrastructure_failure
        ):
            return "failed" if not self.infrastructure_failure else "unknown"
        if self.tests == "passed":
            return "test-verified"
        if self.imports == "ok":
            return "import-verified"
        if self.installation == "ok" and self.consistency in ("ok", "skipped"):
            return "installed"
        if self.resolution == "metadata-validated":
            return "metadata-validated"
        return "unknown"

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation."""
        return {
            "name": self.name, "roots": list(self.roots), "fingerprint": self.fingerprint,
            "evidence": self.evidence, "resolution": self.resolution,
            "installation": self.installation, "consistency": self.consistency,
            "imports": self.imports, "tests": self.tests,
            "infrastructure_failure": self.infrastructure_failure,
            "details": self.details, "seconds": {k: round(v, 3) for k, v in self.seconds.items()},
        }  # fmt: skip


@dataclass
class VerificationRecord:
    """Reproducible record of a verification run (schema ``isora.verify/1``)."""

    target: tuple[str, ...]
    plan_kind: str
    environments: list[EnvVerification]
    options: dict[str, Any]
    started: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    @property
    def evidence(self) -> str:
        """Weakest evidence across environments (``failed`` dominates)."""
        levels = [e.evidence for e in self.environments]
        if "failed" in levels:
            return "failed"
        return min(levels, key=EVIDENCE_ORDER.index) if levels else "unknown"

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation."""
        return {
            "schema": schema_id("verify"),
            "isora": __version__,
            "started": self.started,
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "target_requirements": list(self.target),
            "plan_kind": self.plan_kind,
            "evidence": self.evidence,
            "options": self.options,
            "environments": [e.to_dict() for e in self.environments],
            "note": "virtual environments are not security sandboxes",
        }


def _tail(text: str, limit: int = 4000) -> str:
    return text[-limit:]


def _limits(memory_mb: int | None) -> Any:
    if memory_mb is None or sys.platform == "win32":
        return None

    def apply() -> None:  # pragma: no cover - runs in the child
        import resource

        limit = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    return apply


def resolve_command(cmd: Sequence[str], env_vars: dict[str, str]) -> list[str]:
    """Resolve ``cmd[0]`` against the *child's* PATH.

    On Windows ``CreateProcess`` searches the parent's PATH, not ``env=``, so ``python`` would
    silently run the host interpreter instead of the environment's.
    """
    import shutil

    exe = shutil.which(cmd[0], path=env_vars.get("PATH"))
    return [exe or cmd[0], *cmd[1:]]


def _clean_env(env: Environment, project: Path | None) -> dict[str, str]:
    keep = ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")
    out = {k: v for k, v in os.environ.items() if k in keep}
    out["PATH"] = str(env.bin_dir) + os.pathsep + out.get("PATH", "")
    out["VIRTUAL_ENV"] = str(env.path / "venv")
    out["PYTHONNOUSERSITE"] = "1"
    if project is not None:
        paths = [str(project)] + ([str(project / "src")] if (project / "src").is_dir() else [])
        out["PYTHONPATH"] = os.pathsep.join(paths)
    return out


def parse_test_counts(text: str) -> dict[str, int]:
    """Best-effort pytest-style counts from output (empty if none found)."""
    counts: dict[str, int] = {}
    for key, rx in _COUNTS.items():
        m = rx.search(text)
        if m:
            counts["errors" if key == "error" else key] = int(m.group(1))
    return counts


def _classify_resolution_error(exc: ResolutionError) -> tuple[str, str | None]:
    if isinstance(exc, (PythonIncompatible, NoMatchingDistribution)):
        return "unsupported-platform", None
    return "failed", str(exc)


def verify_specs(
    specs: Sequence[EnvironmentSpec],
    manager: EnvironmentManager,
    *,
    plan_kind: str = "constraint-change",
    resolver: Resolver | None = None,
    imports: Sequence[str] = (),
    test_command: Sequence[str] | None = None,
    authorize_install: bool = False,
    authorize_tests: bool = False,
    timeout: float = 300.0,
    project_root: Path | None = None,
    extra_requirements: Sequence[str] = (),
    memory_mb: int | None = None,
) -> VerificationRecord:
    """Verify each environment spec in an isolated environment, stage by stage.

    Args:
        specs: Environments to verify (from a plan or a resolution).
        manager: Where environments are created/reused.
        resolver: Needed only with ``extra_requirements`` (tools such as ``pytest``
            added to the verification environment, never to the plan).
        imports: Module names to import in each environment.
        test_command: Command run with the environment's ``bin`` first on ``PATH``.
        authorize_install: Allow creating environments (downloads/installs packages).
        authorize_tests: Allow executing ``test_command`` (runs project code).
        timeout: Seconds per import check and for the test command.
        project_root: Working directory (and import path) for tests.
        memory_mb: Address-space limit for tests (POSIX only).
    """
    results: list[EnvVerification] = []
    info = interpreter_info(manager.python)
    tag = f"{info.implementation}-{info.short_version}"
    for spec in specs:
        res_v = EnvVerification(spec.name, spec.roots, spec.fingerprint)
        results.append(res_v)
        res, fp = spec.resolution, spec.fingerprint
        if extra_requirements:
            if resolver is None:
                raise ValueError("extra_requirements needs a resolver")
            try:
                t0 = time.perf_counter()
                res = resolver.resolve([*spec.roots, *extra_requirements])
                fp = fingerprint(res, tag, info.platform_tag)
                res_v.seconds["resolve_extra"] = time.perf_counter() - t0
                res_v.fingerprint = fp
            except ResolutionError as exc:
                res_v.resolution, res_v.infrastructure_failure = _classify_resolution_error(exc)
                res_v.details["resolution_error"] = _tail(str(exc), 800)
                continue
        t0 = time.perf_counter()
        try:
            env = manager.ensure_resolution(res, fp, authorize_install=authorize_install)
            res_v.fingerprint = env.fingerprint
            res_v.installation = "ok"
            res_v.details["backend"] = env.backend
        except AuthorizationRequired as exc:
            res_v.installation = "not-authorized"
            res_v.details["installation"] = str(exc)
            continue
        except EnvironmentCreationError as exc:
            msg = str(exc)
            unsupported = "No matching distribution" in msg or "not a supported wheel" in msg
            res_v.installation = "unsupported-platform" if unsupported else "failed"
            res_v.details["installation_error"] = _tail(msg, 1500)
            if not unsupported and re.search(
                r"(timed out|Connection|Temporary failure|Name or service)", msg
            ):
                res_v.infrastructure_failure = "network or timeout during installation"
            continue
        finally:
            res_v.seconds["install"] = time.perf_counter() - t0
        t0 = time.perf_counter()
        try:
            actual = manager.inspect(env)
            problems = [
                f.message for f in check_resolution(actual) if f.kind in ("conflict", "missing")
            ]
            res_v.consistency = "failed" if problems else "ok"
            if problems:
                res_v.details["consistency"] = problems[:10]
        except EnvironmentCreationError as exc:
            res_v.infrastructure_failure = f"cannot inspect environment: {exc}"
        res_v.seconds["inspect"] = time.perf_counter() - t0
        if imports:
            res_v.imports = "ok"
            for mod in imports:
                t0 = time.perf_counter()
                try:
                    with tempfile.TemporaryDirectory() as scratch:
                        proc = subprocess.run(
                            [str(env.python), "-I", "-c",
                             "import importlib,sys;importlib.import_module(sys.argv[1])", mod],
                            capture_output=True, text=True, timeout=timeout, cwd=scratch,
                        )  # fmt: skip
                    if proc.returncode != 0:
                        res_v.imports = "failed"
                        res_v.details.setdefault("import_errors", {})[mod] = _tail(proc.stderr, 800)
                except subprocess.TimeoutExpired:
                    res_v.imports = "failed"
                    res_v.details.setdefault("import_errors", {})[mod] = "timeout"
                res_v.seconds[f"import:{mod}"] = time.perf_counter() - t0
        if test_command:
            if not authorize_tests:
                res_v.tests = "not-authorized"
                continue
            t0 = time.perf_counter()
            try:
                test_env = _clean_env(env, project_root)
                proc = subprocess.run(
                    resolve_command(test_command, test_env),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    cwd=project_root,
                    env=test_env,
                    preexec_fn=_limits(memory_mb),
                )
                out = proc.stdout + "\n" + proc.stderr
                res_v.tests = "passed" if proc.returncode == 0 else "failed"
                res_v.details["test"] = {
                    "command": list(test_command), "returncode": proc.returncode,
                    "counts": parse_test_counts(out), "output_tail": _tail(out),
                }  # fmt: skip
            except subprocess.TimeoutExpired as exc:
                res_v.tests = "timeout"
                partial = (
                    exc.stdout.decode(errors="replace")
                    if isinstance(exc.stdout, bytes)
                    else (exc.stdout or "")
                )
                res_v.details["test"] = {"command": list(test_command), "timeout_seconds": timeout,
                                         "output_tail": _tail(partial)}  # fmt: skip
            except OSError as exc:
                res_v.infrastructure_failure = f"cannot start test command: {exc}"
            res_v.seconds["tests"] = time.perf_counter() - t0
    opts = {
        "imports": list(imports),
        "test_command": shlex.join(test_command) if test_command else None,
        "authorize_install": authorize_install, "authorize_tests": authorize_tests,
        "timeout": timeout, "extra_requirements": list(extra_requirements),
        "backend": manager.backend, "memory_mb": memory_mb,
    }  # fmt: skip
    target = tuple(sorted({r for s in specs for r in s.roots}))
    return VerificationRecord(target, plan_kind, results, opts)


def spec_from_resolution(
    name: str, roots: Sequence[str], res: Resolution, python: str | None
) -> EnvironmentSpec:
    """Build an :class:`EnvironmentSpec` for a bare resolution."""
    info = interpreter_info(python)
    fp = fingerprint(res, f"{info.implementation}-{info.short_version}", info.platform_tag)
    return EnvironmentSpec(name, tuple(sorted(roots)), res, fp)
