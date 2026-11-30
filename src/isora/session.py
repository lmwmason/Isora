"""``isora.Session``: use incompatible package versions side by side in one application.

Each distinct environment gets one persistent worker process. ``load`` returns a
:class:`~isora.proxy.RemoteObject` for the imported module; calls cross a process
boundary, so arguments and results are copied or become handles (see the proxy module).
Process isolation separates *dependencies*; it is not a security sandbox.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType

from .environment.manager import AuthorizationRequired, Environment, EnvironmentManager
from .exceptions import IsoraError, PartitionError
from .metadata import normalize_name, parse_requirement
from .partitioning.partitioner import partition
from .partitioning.plan import EnvironmentSpec, Plan
from .proxy.remote import RemoteObject
from .resolver.base import IndexConfig, Resolver
from .resolver.cache import CachedResolver
from .resolver.pip import PipResolver
from .runtime.worker import Worker

__all__ = ["Session"]


class Session:
    """Load packages into isolated, persistent workers.

    Args:
        authorize_install: Allow creating missing environments (downloads and installs
            packages; may execute build code if ``allow_sdist``). Defaults to the
            ``ISORA_AUTHORIZE_INSTALL=1`` environment variable, otherwise ``False``:
            only already-existing environments are reused.
        index: Package index configuration.
        backend: ``"auto"``, ``"pip"`` or ``"uv"`` for environment creation.
        python: Interpreter for new environments (default: the running one).
        resolver: Custom resolver (default: pip).
        cache_dir: Environment cache root.
        call_timeout: Default per-call timeout in seconds (``None`` = wait forever).
        shm: Use the shared-memory hand-off for large NumPy arrays (POSIX). Off by default:
            measurements showed no throughput advantage over the pipe (see docs/benchmarks.md).
    """

    def __init__(
        self,
        *,
        authorize_install: bool | None = None,
        index: IndexConfig | None = None,
        backend: str = "auto",
        python: str | None = None,
        resolver: Resolver | None = None,
        cache_dir: str | Path | None = None,
        call_timeout: float | None = None,
        shm: bool = False,
        allow_sdist: bool = False,
    ) -> None:
        if authorize_install is None:
            authorize_install = os.environ.get("ISORA_AUTHORIZE_INSTALL") == "1"
        self.authorize_install = authorize_install
        self.index = index or IndexConfig()
        self.python = python
        self.call_timeout = call_timeout
        self._shm = shm
        self.resolver: Resolver = resolver or CachedResolver(
            PipResolver(self.index, python=python), f"{self.index.digest()}|{python}"
        )
        self.manager = EnvironmentManager(
            Path(cache_dir) if cache_dir else None,
            backend=backend, index=self.index, python=python, allow_sdist=allow_sdist,
        )  # fmt: skip
        self.plan: Plan | None = None
        self._workers: dict[str, Worker] = {}
        self._envs: dict[str, Environment] = {}

    def __enter__(self) -> Session:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def prepare(
        self,
        requirements: Sequence[str],
        *,
        strategy: str = "greedy",
        together: Sequence[Sequence[str]] = (),
        apart: Sequence[Sequence[str]] = (),
    ) -> Plan:
        """Partition requirements and create or reuse every environment (needs authorization)."""
        plan = partition(
            requirements, self.resolver, strategy=strategy, together=together, apart=apart,
            index=self.index, python=self.python,
        )  # fmt: skip
        for spec in plan.environments:
            self._environment(spec)
        self.plan = plan
        return plan

    def _environment(self, spec: EnvironmentSpec) -> Environment:
        env = self._envs.get(spec.fingerprint)
        if env is None:
            try:
                env = self.manager.ensure(spec, authorize_install=self.authorize_install)
            except AuthorizationRequired as exc:
                raise AuthorizationRequired(
                    f"{exc}. Pass Session(authorize_install=True) or set ISORA_AUTHORIZE_INSTALL=1."
                ) from None
            self._envs[spec.fingerprint] = env
        return env

    def _worker(self, env: Environment) -> Worker:
        w = self._workers.get(env.fingerprint)
        if w is None or not w.alive:
            w = Worker(
                env.python, f"env-{env.fingerprint[:8]}",
                shm_threshold=(1 << 20) if self._shm else None,
            ).start()  # fmt: skip
            self._workers[env.fingerprint] = w
        return w

    def _spec_for(self, requirement: str) -> EnvironmentSpec:
        if self.plan is not None:
            try:
                return self.plan.environment_for(requirement)
            except PartitionError:
                pass
        plan = partition([requirement], self.resolver, index=self.index, python=self.python)
        return plan.environments[0]

    def load(
        self, requirement: str, module: str | None = None, *, timeout: float | None = None
    ) -> RemoteObject:
        """Import ``module`` from the environment that satisfies ``requirement``.

        Without a prior :meth:`prepare` each distinct requirement gets its own isolated
        environment (shared if the pins are identical). ``module`` may be omitted when the
        distribution provides exactly one top-level import name.
        """
        spec = self._spec_for(requirement)
        env = self._environment(spec)
        worker = self._worker(env)
        t = timeout if timeout is not None else self.call_timeout
        if module is None:
            dist = normalize_name(parse_requirement(requirement).name)
            names = worker.request("top_level", timeout=t, dist=dist)
            if len(names) != 1:
                raise IsoraError(
                    f"{dist} provides import names {names}; pass module=... to choose one"
                )
            module = names[0]
        return worker.request("import", timeout=t, module=module)  # type: ignore[no-any-return]

    def workers(self) -> dict[str, Worker]:
        """Live workers by environment fingerprint."""
        return dict(self._workers)

    def close(self) -> None:
        """Shut down every worker and release shared-memory segments."""
        for w in self._workers.values():
            w.close()
        self._workers.clear()
