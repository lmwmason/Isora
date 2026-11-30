"""The result of partitioning: environments, reasons and validation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ..exceptions import PartitionError, ResolutionError
from ..metadata import canonical_requirement, normalize_name, parse_requirement
from ..resolver.base import IndexConfig, Resolution, Resolver

__all__ = ["EnvironmentSpec", "Plan", "Separation"]


@dataclass(frozen=True)
class EnvironmentSpec:
    """One isolated environment: its root requirements and complete pins."""

    name: str
    roots: tuple[str, ...]
    resolution: Resolution
    fingerprint: str

    @property
    def package_count(self) -> int:
        """Number of distribution pins in this environment."""
        return len(self.resolution.packages)


@dataclass(frozen=True)
class Separation:
    """Why two environments could not be merged.

    ``core`` is a minimal set of root requirements that cannot coexist
    (minimal: removing any one makes the rest resolvable). ``higher_order`` is
    true when every proper pair inside the core *is* compatible.
    """

    env_a: str
    env_b: str
    core: tuple[str, ...]
    higher_order: bool
    evidence: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class Plan:
    """A verified partition of root requirements into environments.

    Attributes:
        requirements: All root requirements (canonical spelling).
        environments: Environments in deterministic order.
        strategy: ``"greedy"`` or ``"exact"``.
        optimal: ``True`` only when an exhaustive search proved the objective optimal.
        separations: Pairwise explanations of why environments are distinct.
        index: Package source configuration used to resolve.
    """

    requirements: tuple[str, ...]
    environments: tuple[EnvironmentSpec, ...]
    strategy: str = "greedy"
    optimal: bool = False
    separations: tuple[Separation, ...] = ()
    index: IndexConfig = field(default_factory=IndexConfig)
    python: str = ""
    platform: str = ""
    python_executable: str | None = None
    notes: tuple[str, ...] = ()

    @property
    def objective(self) -> tuple[int, int]:
        """``(number of environments, total pinned packages)``; lower is better."""
        return len(self.environments), sum(e.package_count for e in self.environments)

    def environment_for(self, requirement: str) -> EnvironmentSpec:
        """Find the environment that holds a root requirement or distribution name.

        Raises:
            PartitionError: If nothing matches, or a bare name matches several roots.
        """
        wanted = requirement.strip()
        try:
            canon = canonical_requirement(wanted)
        except ValueError:
            canon = wanted
        exact = [e for e in self.environments if canon in e.roots]
        if len(exact) == 1:
            return exact[0]
        name = normalize_name(parse_requirement(wanted).name)
        by_name = [
            e
            for e in self.environments
            if any(normalize_name(parse_requirement(r).name) == name for r in e.roots)
        ]
        if len(by_name) == 1:
            return by_name[0]
        if not by_name:
            raise PartitionError(f"{requirement!r} is not part of this plan")
        raise PartitionError(f"{requirement!r} matches several environments; be more specific")

    def explain(self) -> str:
        """Human-readable account of every environment and why they are separate."""
        kind = "optimal (exhaustive)" if self.optimal else "heuristic"
        envs, pkgs = self.objective
        lines = [
            f"{len(self.requirements)} requirements -> {envs} environment(s), "
            f"{pkgs} pinned packages in total [{self.strategy}, {kind}]"
        ]
        for env in self.environments:
            lines.append(f"  {env.name}: {env.package_count} packages")
            for root in env.roots:
                lines.append(f"    - {root}")
        if envs > 1:
            lines.append("Why the environments are separate:")
            for sep in self.separations:
                lines.append(f"  {sep.env_a} / {sep.env_b}: {sep.message}")
                lines.extend(f"      {e}" for e in sep.evidence)
        lines.extend(f"Note: {n}" for n in self.notes)
        return "\n".join(lines)

    def validate(self, resolver: Resolver | None = None) -> None:
        """Re-resolve every environment and check the plan is consistent.

        Verifies that each root appears in exactly one environment, that each
        environment still resolves to exactly the recorded pins, and that the
        recorded pins satisfy the roots.

        Raises:
            PartitionError: If any check fails.
        """
        from ..resolver.pip import PipResolver

        resolver = resolver or PipResolver(self.index, python=self.python_executable)
        seen: dict[str, str] = {}
        for env in self.environments:
            for root in env.roots:
                if root in seen:
                    raise PartitionError(f"{root} is in both {seen[root]} and {env.name}")
                seen[root] = env.name
        missing = set(self.requirements) - set(seen)
        if missing:
            raise PartitionError(f"requirements not covered by any environment: {sorted(missing)}")
        for env in self.environments:
            try:
                fresh = resolver.resolve(list(env.roots))
            except ResolutionError as exc:
                raise PartitionError(f"{env.name} no longer resolves: {exc}") from exc
            if fresh.pins() != env.resolution.pins():
                raise PartitionError(
                    f"{env.name} resolves differently now: "
                    f"{sorted(set(fresh.pins()) ^ set(env.resolution.pins()))}"
                )

    def save(self, path: str | Path) -> Path:
        """Write the plan as an Isora lockfile and return its path."""
        from ..lockfile import write_lockfile

        return write_lockfile(self, path)

    @classmethod
    def load(cls, path: str | Path) -> Plan:
        """Read a plan from an Isora lockfile."""
        from ..lockfile import read_lockfile

        return read_lockfile(path)

    def summary(self) -> Mapping[str, object]:
        """Machine-readable summary (used by ``--json`` output)."""
        return {
            "schema": "isora.partition/1",
            "strategy": self.strategy,
            "optimal": self.optimal,
            "environment_count": len(self.environments),
            "package_count": self.objective[1],
            "environments": [
                {
                    "name": e.name,
                    "fingerprint": e.fingerprint,
                    "roots": list(e.roots),
                    "packages": e.resolution.pins(),
                }
                for e in self.environments
            ],
            "separations": [
                {
                    "between": [s.env_a, s.env_b],
                    "core": list(s.core),
                    "higher_order": s.higher_order,
                    "message": s.message,
                    "evidence": list(s.evidence),
                }
                for s in self.separations
            ],
        }

    def with_roots(self, roots: Sequence[str]) -> Plan:
        """Return a copy with a different recorded requirement list."""
        return Plan(
            tuple(roots),
            self.environments,
            self.strategy,
            self.optimal,
            self.separations,
            self.index,
            self.python,
            self.platform,
            self.python_executable,
            self.notes,
        )
