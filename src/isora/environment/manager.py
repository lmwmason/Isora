"""Create, reuse, inspect and remove isolated virtual environments.

Environments live under ``<cache>/envs/<fingerprint>``. Creation is serialized per
fingerprint by a file lock and completed by writing a marker file last, so a crash
leaves a recognisably incomplete directory that the next creator wipes. Installation
uses exact pins (``--no-deps``) with hashes when every package has one, and wheels only
unless source builds are explicitly allowed. The user's own environment is never touched.

Installing packages downloads and may execute third-party code (source builds, ``.pth``
files at import time); a virtual environment is not a security sandbox. Creation
therefore requires ``authorize_install=True``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from packaging.requirements import Requirement
from packaging.utils import parse_wheel_filename
from packaging.version import Version

from .. import __version__
from ..exceptions import EnvironmentCreationError, EnvironmentNotFound, IsoraError
from ..paths import cache_dir
from ..resolver.base import IndexConfig, Resolution, ResolvedPackage
from ..resolver.pipcmd import pip_base_command
from .locking import FileLock

if TYPE_CHECKING:
    from ..partitioning.plan import EnvironmentSpec

__all__ = ["AuthorizationRequired", "Environment", "EnvironmentManager"]

MARKER = ".isora-complete"
_HASH = re.compile(r"^sha256:[0-9a-f]{64}$")
_LIST_SCRIPT = (
    "import json,platform;from importlib import metadata as m;out=[];seen=set()\n"
    "for d in m.distributions():\n"
    "  meta=d.metadata;n=meta['Name']\n"
    "  if n and n.lower() not in seen:\n"
    "    seen.add(n.lower())\n"
    "    requires=meta.get_all('Requires-Dist') or d.requires or []\n"
    "    out.append({'name':n,'version':meta['Version'],'requires':requires,"
    "'requires_python':meta['Requires-Python']})\n"
    "print(json.dumps([platform.python_version(),out]))"
)


class AuthorizationRequired(IsoraError):
    """Installing packages needs explicit authorization (``authorize_install=True``)."""


@dataclass(frozen=True)
class Environment:
    """A complete environment in the Isora cache."""

    fingerprint: str
    path: Path
    python: Path
    packages: tuple[str, ...]
    backend: str
    created: str
    python_version: str

    @property
    def bin_dir(self) -> Path:
        """Directory containing the environment's executables."""
        return self.python.parent

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation."""
        return {
            "fingerprint": self.fingerprint,
            "path": str(self.path),
            "python": str(self.python),
            "packages": list(self.packages),
            "backend": self.backend,
            "created": self.created,
            "python_version": self.python_version,
        }


def _venv_python(path: Path) -> Path:
    return path / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def _run(cmd: list[str], what: str, timeout: float) -> subprocess.CompletedProcess[str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EnvironmentCreationError(f"{what} failed to run: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-8:]
        raise EnvironmentCreationError(f"{what} failed:\n" + "\n".join(tail))
    return proc


def requirements_lines(
    packages: tuple[ResolvedPackage, ...], *, wheelhouse: Path | None = None
) -> tuple[list[str], bool]:
    """Validated ``name==version [--hash=...]`` lines; second item says whether hashes are used.

    Names, versions and hashes come from untrusted package metadata, so each is checked
    against strict grammar before it is written into a requirements file.
    """
    lines: list[str] = []
    all_hashed = bool(packages)
    for p in packages:
        req = Requirement(f"{p.name}=={p.version}")
        if str(req) != f"{p.name}=={p.version}" and req.name != p.name:
            raise EnvironmentCreationError(f"suspicious package metadata: {p.name} {p.version}")
        hashes = [h for h in p.hashes if h.startswith("sha256:")]
        if not hashes or not all(_HASH.match(h) for h in hashes):
            all_hashed = False
        if wheelhouse is None:
            lines.append(f"{p.name}=={p.version}")
            continue
        source = p.source
        if source is None or Path(source).name != source:
            raise EnvironmentCreationError(f"missing wheel filename for {p.pin}")
        try:
            wheel_name, wheel_version, _, _ = parse_wheel_filename(source)
            if wheel_name != _norm(p.name) or wheel_version != Version(p.version):
                raise ValueError("filename disagrees with the resolution")
        except ValueError as exc:
            raise EnvironmentCreationError(f"invalid wheel filename for {p.pin}: {source}") from exc
        lines.append(f"{p.name} @ {(wheelhouse / source).as_uri()}")
    if wheelhouse is not None and packages and not all_hashed:
        raise EnvironmentCreationError("local wheel installation requires SHA-256 for all packages")
    if all_hashed:
        lines = [
            f"{ln} " + " ".join(f"--hash={h}" for h in sorted(p.hashes) if h.startswith("sha256:"))
            for ln, p in zip(lines, packages, strict=True)
        ]
    return lines, all_hashed


class EnvironmentManager:
    """Manage cached environments.

    Args:
        root: Cache root (default: :func:`isora.paths.cache_dir`).
        backend: ``"pip"``, ``"uv"`` or ``"auto"`` (defaults to pip).
        index: Where packages are installed from.
        python: Interpreter used to create environments (default: the running one).
        allow_sdist: Permit source distributions (executes build code).
    """

    def __init__(
        self,
        root: Path | None = None,
        backend: str = "auto",
        index: IndexConfig | None = None,
        python: str | None = None,
        allow_sdist: bool = False,
        timeout: float = 1800.0,
        *,
        wheelhouse: Path | None = None,
    ) -> None:
        if backend not in ("auto", "pip", "uv"):
            raise IsoraError(f"unknown backend {backend!r}; use auto, pip or uv")
        self.root = (root or cache_dir()) / "envs"
        self.backend = backend
        self.index = index or IndexConfig()
        self.python = python or sys.executable
        self.allow_sdist = allow_sdist
        self.timeout = timeout
        self.wheelhouse = wheelhouse.resolve() if wheelhouse is not None else None

    def _backend(self) -> str:
        if self.backend != "auto":
            if self.backend == "uv" and shutil.which("uv") is None:
                raise EnvironmentCreationError("backend 'uv' requested but uv is not on PATH")
            return self.backend
        return "pip"

    def _dir(self, fingerprint: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{16,64}", fingerprint):
            raise IsoraError(f"invalid fingerprint {fingerprint!r}")
        return self.root / fingerprint[:24]

    def get(self, fingerprint: str) -> Environment | None:
        """Return the complete environment for ``fingerprint`` (prefix ok) or ``None``."""
        for env in self.environments():
            if env.fingerprint.startswith(fingerprint[:24]) and len(fingerprint) >= 6:
                return env
        return None

    def environments(self) -> list[Environment]:
        """All complete environments, sorted by fingerprint."""
        out = []
        if self.root.is_dir():
            for d in sorted(self.root.iterdir()):
                env = self._load(d)
                if env is not None:
                    out.append(env)
        return out

    def _load(self, d: Path) -> Environment | None:
        try:
            meta = json.loads((d / MARKER).read_text(encoding="utf-8"))
            py = _venv_python(d / "venv")
            if not py.exists():
                return None
            return Environment(
                meta["fingerprint"], d, py, tuple(meta["packages"]), meta["backend"],
                meta["created"], meta["python_version"],
            )  # fmt: skip
        except (OSError, ValueError, KeyError):
            return None

    def ensure(self, spec: EnvironmentSpec, *, authorize_install: bool = False) -> Environment:
        """Return the environment for ``spec``, creating it if necessary.

        Reuse needs no authorization; creation does.

        Raises:
            AuthorizationRequired: Creation is needed but installation was not authorized.
            EnvironmentCreationError: Creation or installation failed (partial state is removed).
        """
        return self.ensure_resolution(
            spec.resolution, spec.fingerprint, authorize_install=authorize_install
        )

    def ensure_resolution(
        self, res: Resolution, fingerprint: str, *, authorize_install: bool = False
    ) -> Environment:
        """Like :meth:`ensure` for a bare resolution."""
        if self.wheelhouse is not None:
            # A name/version pair may identify different builds of a local wheel.
            artifacts = [(p.name, p.source, sorted(p.hashes)) for p in res.packages]
            identity = json.dumps([fingerprint, artifacts], separators=(",", ":"))
            fingerprint = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        d = self._dir(fingerprint)
        existing = self._load(d)
        if existing is not None:
            return existing
        if not authorize_install:
            raise AuthorizationRequired(
                "this environment does not exist yet; creating it downloads and installs "
                f"{len(res.packages)} packages (re-run with explicit installation authorization)"
            )
        self.root.mkdir(parents=True, exist_ok=True)
        with FileLock(self.root / f".{d.name}.lock"):
            existing = self._load(d)
            if existing is not None:
                return existing
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)
            try:
                self._build(d, res, fingerprint)
            except BaseException:
                shutil.rmtree(d, ignore_errors=True)
                raise
        env = self._load(d)
        if env is None:
            raise EnvironmentCreationError("environment vanished after creation")
        return env

    def _build(self, d: Path, res: Resolution, fingerprint: str) -> None:
        backend = self._backend()
        venv = d / "venv"
        d.mkdir(parents=True)
        if backend == "uv":
            _run(["uv", "venv", "-q", "--python", self.python, str(venv)], "uv venv", self.timeout)
        else:
            _run(
                [self.python, "-m", "venv", "--without-pip", str(venv)],
                "venv creation",
                self.timeout,
            )
        py = _venv_python(venv)
        lines, hashed = requirements_lines(res.packages, wheelhouse=self.wheelhouse)
        if lines:
            fd, req_path = tempfile.mkstemp(dir=d, suffix=".txt")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            flags = ["--no-deps"] + ([] if self.allow_sdist else ["--only-binary=:all:"])
            if hashed:
                flags.append("--require-hashes")
            if backend == "uv":
                cmd = [
                    "uv",
                    "pip",
                    "install",
                    "-q",
                    "--python",
                    str(py),
                    "--no-deps",
                    "-r",
                    req_path,
                ]
                if not self.allow_sdist:
                    cmd.append("--no-build")
                if hashed:
                    cmd.append("--require-hashes")
                cmd += _uv_index_args(self.index)
            else:
                cmd = [
                    *self._pip_for(py),
                    "install",
                    "--no-input",
                    "--no-compile",
                    "--disable-pip-version-check",
                    "--quiet",
                    *flags,
                    *self.index.pip_args(),
                    "-r",
                    req_path,
                ]
            _run(cmd, "package installation", self.timeout)
            os.unlink(req_path)
        python_version, installed = self._probe_environment(py)
        want = {p.name: p.version for p in res.packages}
        have = {_norm(i["name"]): i["version"] for i in installed}
        missing = {n: v for n, v in want.items() if have.get(n) != v}
        if missing:
            raise EnvironmentCreationError(f"installed set differs from the plan: {missing}")
        meta = {
            "fingerprint": fingerprint, "packages": res.pins(), "backend": backend,
            "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "python_version": python_version, "isora": __version__,
        }  # fmt: skip
        tmp = d / (MARKER + ".tmp")
        tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        os.replace(tmp, d / MARKER)

    def _pip_for(self, venv_python: Path) -> list[str]:
        """pip command installing into ``venv_python`` via a pip found once for ``self.python``.

        A fresh ``--without-pip`` venv never has pip, so asking for pip *of the venv* would
        re-run discovery for every environment; discovery is done once for the creating
        interpreter instead and the venv is targeted with ``--python``.
        """
        base = list(pip_base_command(self.python))
        if "--python" in base:
            base[base.index("--python") + 1] = str(venv_python)
        else:
            base += ["--python", str(venv_python)]
        return base

    @staticmethod
    def installed(python: str | Path) -> list[dict[str, Any]]:
        """Distributions installed in the environment of ``python`` (name, version, requires)."""
        return EnvironmentManager._probe_environment(python)[1]

    @staticmethod
    def _probe_environment(python: str | Path) -> tuple[str, list[dict[str, Any]]]:
        out = _run([str(python), "-I", "-c", _LIST_SCRIPT], "environment inspection", 120)
        python_version, packages = json.loads(out.stdout)
        return python_version, packages

    def inspect(self, env: Environment) -> Resolution:
        """Read the environment's *actual* installed metadata as a resolution."""
        from packaging.markers import default_environment

        pkgs = [
            ResolvedPackage(
                _norm(i["name"]), i["version"], tuple(i["requires"]), i["requires_python"]
            )
            for i in self.installed(env.python)
        ]
        return Resolution((), tuple(pkgs), {k: str(v) for k, v in default_environment().items()})

    def remove(self, fingerprint: str) -> bool:
        """Delete one environment; returns whether it existed."""
        d = self._dir(fingerprint) if re.fullmatch(r"[0-9a-f]{24,64}", fingerprint) else None
        if d is None:
            env = self.get(fingerprint)
            d = env.path if env else None
        if d is None or not self.root.is_dir():
            return False
        with FileLock(self.root / f".{d.name}.lock"):
            if not d.exists():
                return False
            shutil.rmtree(d, ignore_errors=False)
        return True

    def clean(self, *, include_incomplete: bool = True) -> int:
        """Remove every environment (and incomplete leftovers); returns the number removed."""
        n = 0
        if not self.root.is_dir():
            return 0
        for d in sorted(self.root.iterdir()):
            if d.is_dir() and (include_incomplete or self._load(d) is not None):
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        return n

    def info(self) -> dict[str, Any]:
        """Cache location, environment count and size on disk."""
        size = (
            sum(f.stat().st_size for f in self.root.rglob("*") if f.is_file())
            if self.root.is_dir()
            else 0
        )
        incomplete = (
            [d.name for d in self.root.iterdir() if d.is_dir() and self._load(d) is None]
            if self.root.is_dir()
            else []
        )
        return {
            "root": str(self.root),
            "environments": len(self.environments()),
            "incomplete": incomplete,
            "bytes": size,
        }

    def require(self, fingerprint: str) -> Environment:
        """Like :meth:`get` but raises :class:`EnvironmentNotFound`."""
        env = self.get(fingerprint)
        if env is None:
            raise EnvironmentNotFound(f"no environment with fingerprint {fingerprint!r}")
        return env


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _uv_index_args(index: IndexConfig) -> list[str]:
    args: list[str] = []
    if index.no_index:
        args.append("--no-index")
    elif index.index_url:
        args += ["--index-url", index.index_url]
    for u in index.extra_index_urls:
        args += ["--extra-index-url", u]
    for f in index.find_links:
        args += ["--find-links", f]
    return args
