"""The :class:`Project` facade: one entry point for dependency intelligence."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..analysis.check import check_resolution
from ..config import Config, load_config
from ..exceptions import IsoraError, ResolutionError, ResolutionImpossible
from ..graph.model import DependencyGraph
from ..paths import cache_dir
from ..reporting import Finding, schema_id
from ..resolver.base import IndexConfig, Resolution, Resolver
from .loader import fs_reader, git_reader, load_manifest
from .manifests import Manifest, read_installed

if TYPE_CHECKING:
    from ..analysis.conflict import ConflictExplanation
    from ..diff.diff import DependencyDiff
    from ..impact.impact import Change, ImpactReport
    from ..partitioning.plan import Plan
    from ..repair.engine import RepairPlan
    from ..verification.verify import VerificationRecord

__all__ = ["CheckReport", "Project"]


@dataclass(frozen=True)
class CheckReport:
    """Result of :meth:`Project.check`.

    Attributes:
        origin: Where the dependency set came from (``installed``, ``lock`` or ``resolved``).
        findings: Metadata-derived findings (conflicts, missing, Python, cycles).
        explanation: Minimal conflicting core when the declared requirements do not resolve.
        diagnostics: Notes about unsupported syntax or missing information.
    """

    origin: str
    findings: tuple[Finding, ...]
    explanation: ConflictExplanation | None = None
    diagnostics: tuple[str, ...] = ()
    _project: Project | None = field(default=None, repr=False, compare=False)

    @property
    def has_conflicts(self) -> bool:
        """``True`` if any conflict, missing requirement or Python incompatibility was found."""
        return any(f.kind in ("conflict", "missing", "python") for f in self.findings)

    def repair(self, strategy: str | None = None, **options: Any) -> list[RepairPlan]:
        """Generate validated repair candidates for the project's declared requirements.

        Nothing is modified; see :func:`isora.repair.repair_roots` for options.
        """
        if self._project is None:
            raise IsoraError("this report is not attached to a project")
        return self._project.repair(strategy, **options)

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation (schema ``isora.check/1``)."""
        return {
            "schema": schema_id("check"),
            "origin": self.origin,
            "has_conflicts": self.has_conflicts,
            "findings": [f.to_dict() for f in self.findings],
            "explanation": None
            if self.explanation is None
            else {
                "core": list(self.explanation.core),
                "higher_order": self.explanation.higher_order,
                "minimum_cardinality": self.explanation.minimum,
                "evidence": list(self.explanation.evidence),
                "message": self.explanation.message,
            },
            "diagnostics": list(self.diagnostics),
        }

    def render(self) -> str:
        """Human-readable summary."""
        if not self.findings:
            return f"No dependency problems found ({self.origin})."
        lines = [f"{len(self.findings)} finding(s) ({self.origin}):"]
        lines += [f"  [{f.level}] {f.kind}: {f.message}" for f in self.findings]
        if self.explanation:
            lines += [f"  {e}" for e in self.explanation.evidence]
        return "\n".join(lines)


class Project:
    """A Python project's dependencies, read from its manifests.

    Reading and analysis never modify the project or the installed environment.

    Args:
        path: Project directory.
        resolver: Custom resolver (default: pip with a persistent resolution cache).
        config: Explicit configuration (default: ``[tool.isora]`` in ``pyproject.toml``).
        offline: Never contact a package index; resolution then needs local ``find-links``.
        groups: Dependency groups/extras to include (``extra:name`` / ``group:name``).
        python: Interpreter executable to resolve for (default: the running one).
    """

    def __init__(
        self,
        path: str | Path = ".",
        *,
        resolver: Resolver | None = None,
        config: Config | None = None,
        offline: bool | None = None,
        groups: Sequence[str] = (),
        python: str | None = None,
    ) -> None:
        self.root = Path(path).resolve()
        if not self.root.is_dir():
            raise IsoraError(f"project path {path!r} is not a directory")
        self._read = fs_reader(self.root)
        self.config = config or load_config(self._read("pyproject.toml"))
        self.offline = self.config.offline if offline is None else offline
        self.groups = tuple(groups)
        self.python = python
        self._resolver = resolver
        self._manifest: Manifest | None = None

    @property
    def manifest(self) -> Manifest:
        """Declared requirements (and lock pins, if a supported lockfile exists)."""
        if self._manifest is None:
            self._manifest = load_manifest(self._read, str(self.root))
        return self._manifest

    def declared(self) -> list[str]:
        """Direct requirements, including any selected groups."""
        return self.manifest.all_requirements(self.groups)

    @property
    def resolver(self) -> Resolver:
        """The resolver used for every operation of this project."""
        if self._resolver is None:
            from ..resolver.cache import CachedResolver
            from ..resolver.pip import PipResolver

            c = self.config
            index = IndexConfig(
                c.index_url, c.extra_index_urls, c.find_links, no_index=self.offline
            )
            inner = PipResolver(index, self.python, constraints=self.manifest.constraints)
            ctx = f"{index.digest()}|{self.python}|{'|'.join(self.manifest.constraints)}"
            self._resolver = CachedResolver(inner, ctx, cache_dir() / "resolutions")
        return self._resolver

    def _resolve(self, requirements: Sequence[str]) -> Resolution:
        try:
            return self.resolver.resolve(list(requirements))
        except ResolutionError as exc:
            if self.offline and not isinstance(exc, ResolutionImpossible):
                raise ResolutionError(
                    f"offline mode: metadata unavailable ({exc})", exc.requirements, exc.details
                ) from exc
            raise

    def snapshot(self, source: str = "auto") -> tuple[Resolution, str]:
        """Return ``(resolution, origin)`` for ``source``.

        ``auto`` uses a lockfile when present and otherwise resolves the declared
        requirements (which needs an index unless offline ``find-links`` are set).
        ``installed`` reads the running interpreter's environment.
        """
        if source not in ("auto", "lock", "installed", "resolve"):
            raise IsoraError(f"unknown source {source!r}; use auto, lock, installed or resolve")
        if source == "installed":
            res = read_installed().resolution
            assert res is not None
            return res, "installed"
        if source in ("auto", "lock") and self.manifest.resolution is not None:
            return self.manifest.resolution, "lock"
        if source == "lock":
            raise IsoraError("no supported lockfile (uv.lock or poetry.lock) found")
        return self._resolve(self.declared()), "resolved"

    def dependencies(self, source: str = "auto") -> DependencyGraph:
        """Build the dependency graph (see ``explain`` and ``reverse_dependencies``)."""
        return DependencyGraph.from_resolution(self.snapshot(source)[0])

    def check(self, source: str = "auto", *, explain: bool = True) -> CheckReport:
        """Check consistency of the dependency set from ``source`` (see :meth:`snapshot`)."""
        try:
            res, origin = self.snapshot(source)
        except ResolutionImpossible as exc:
            expl = None
            if explain:
                from ..analysis.conflict import explain_conflict

                expl = explain_conflict(self.resolver, self.declared())
            msg = expl.message if expl else str(exc)
            return CheckReport(
                "resolved",
                (Finding("conflict", "", msg),),
                expl,
                tuple(self.manifest.diagnostics),
                self,
            )
        return CheckReport(
            origin, tuple(check_resolution(res)), None, tuple(self.manifest.diagnostics), self
        )

    def impact(self, *changes: str | Change, baseline: str = "resolve") -> ImpactReport:
        """Predict the effect of changes like ``"numpy==2.2.0"``, ``"-numpy"``, ``"python:3.11"``.

        ``baseline`` is ``"resolve"`` (declared requirements resolved now) or
        ``"lock"`` (pins from the lockfile).
        """
        from ..impact.impact import Change, analyze_impact, parse_change

        parsed = [c if isinstance(c, Change) else parse_change(c) for c in changes]
        base = None
        if baseline == "lock":
            base = self.snapshot("lock")[0]
        return analyze_impact(
            self.resolver,
            self.declared(),
            parsed,
            baseline=base,
            python_version=None,
        )

    def repair(self, strategy: str | None = None, **options: Any) -> list[RepairPlan]:
        """Generate validated repair candidates for the declared requirements (never applied)."""
        from ..repair.engine import STRATEGIES, repair_roots

        strategy = strategy or self.config.strategy
        if strategy not in STRATEGIES:
            raise IsoraError(f"unknown strategy {strategy!r}; choose from {sorted(STRATEGIES)}")
        options.setdefault("protected", self.config.protected)
        if "current" not in options and self.manifest.resolution is not None:
            options["current"] = self.manifest.resolution
        plans = repair_roots(self.resolver, self.declared(), strategy=strategy, **options)
        digests = self.file_digests()
        return [replace(p, digests=digests) for p in plans]

    def file_digests(self) -> dict[str, str]:
        """SHA-256 of each manifest file, used to detect edits between planning and applying."""
        import hashlib

        out = {}
        for name in ("pyproject.toml", "requirements.txt"):
            text = self._read(name)
            if text is not None:
                out[name] = hashlib.sha256(text.encode()).hexdigest()
        return out

    def verify(
        self,
        plan: RepairPlan | None = None,
        *,
        imports: Sequence[str] | None = None,
        test: Sequence[str] | None = None,
        authorize_install: bool = False,
        authorize_tests: bool = False,
        timeout: float | None = None,
        extra_requirements: Sequence[str] = (),
        backend: str = "auto",
        memory_mb: int | None = None,
    ) -> VerificationRecord:
        """Verify the current declared set (or a repair plan) in isolated environments.

        Never touches the project's own environment. Installing and running tests need
        ``authorize_install`` / ``authorize_tests`` (see :mod:`isora.verification`).
        """
        from ..environment.manager import EnvironmentManager
        from ..resolver import WheelhouseResolver
        from ..verification.verify import spec_from_resolution, verify_specs

        resolver = self.resolver
        wheelhouse = resolver.directory if isinstance(resolver, WheelhouseResolver) else None
        c = self.config.verify
        index = IndexConfig(
            self.config.index_url, self.config.extra_index_urls, self.config.find_links,
            no_index=self.offline,
        )  # fmt: skip
        if wheelhouse is not None:
            index = IndexConfig(no_index=True, find_links=(str(wheelhouse),))
        manager = EnvironmentManager(
            index=index, backend=backend, python=self.python, wheelhouse=wheelhouse
        )
        if plan is None:
            res, _ = self.snapshot("resolve")
            specs = [spec_from_resolution("current", self.declared(), res, self.python)]
            kind = "current"
        elif plan.partition is not None:
            specs = list(plan.partition.environments)
            kind = plan.kind
        else:
            assert plan.resolution is not None
            specs = [spec_from_resolution("plan", plan.requirements, plan.resolution, self.python)]
            kind = plan.kind
        cmd = list(test) if test is not None else list(c.command)
        return verify_specs(
            specs, manager, plan_kind=kind, resolver=resolver,
            imports=list(imports) if imports is not None else list(c.imports),
            test_command=cmd or None, authorize_install=authorize_install,
            authorize_tests=authorize_tests, timeout=timeout or c.timeout,
            project_root=self.root, extra_requirements=extra_requirements, memory_mb=memory_mb,
        )  # fmt: skip

    def apply_repair(
        self,
        plan: RepairPlan,
        *,
        confirm: bool = False,
        evidence: dict[str, Any] | None = None,
        min_evidence: str | None = None,
    ) -> list[str]:
        """Apply a ``constraint-change`` plan to the manifest files.

        Without ``confirm=True`` nothing is written and the preview lines are returned.
        With it, files are backed up as ``<file>.isora-bak``, rewritten atomically, and
        restored automatically if the result no longer resolves.

        Raises:
            IsoraError: Partition plans, files edited since planning, or ambiguous entries.
        """
        from ..repair.apply import apply_plan

        return apply_plan(self, plan, confirm=confirm, evidence=evidence, min_evidence=min_evidence)

    def partition(
        self,
        strategy: str = "greedy",
        together: Sequence[Sequence[str]] = (),
        apart: Sequence[Sequence[str]] = (),
    ) -> Plan:
        """Partition the declared requirements into consistent environments."""
        from ..partitioning.partitioner import partition

        return partition(
            self.declared(),
            self.resolver,
            strategy=strategy,
            together=together,
            apart=apart,
            python=self.python,
        )

    def _state(self, ref: str | None) -> tuple[Manifest, str]:
        if ref is None:
            return self.manifest, "working tree"
        return load_manifest(git_reader(self.root, ref), ref), ref

    def diff(self, old: str, new: str | None = None, *, resolve: bool = False) -> DependencyDiff:
        """Compare Git revision ``old`` with ``new`` (default: the working tree).

        Reads files through ``git show``; the working tree is never modified.
        With ``resolve=True`` both sides' declared requirements are resolved when
        no lockfile pins exist (network unless offline find-links are configured).
        """
        from ..diff.diff import diff_manifests

        a, la = self._state(old)
        b, lb = self._state(new)
        if resolve:
            for m in (a, b):
                if m.resolution is None:
                    m.resolution = self._resolve(m.all_requirements(self.groups))
        return diff_manifests(a, b, la, lb)
