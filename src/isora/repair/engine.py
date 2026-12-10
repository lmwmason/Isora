"""Multi-strategy repair: validated candidate fixes for conflicting requirements.

Every candidate is produced by changing *explicit* root constraints (or by
partitioning) and is accepted only when the resolver succeeds on the complete
resulting requirement set. Candidates are ranked by a documented linear cost;
the ranking is a heuristic over the candidates that were generated, **not** a
proof of global optimality.

Cost components (see :class:`CostWeights`):

``constraints``  number of root constraints rewritten
``relaxed``      rewrites whose new constraint admits versions the old one forbade
``direct``       root packages whose resolved version differs from the reference
``transitive``   other packages whose resolved version differs from the reference
``movement``     summed version distance of changed packages (major 1.0, minor 0.1, micro 0.01)
``behind``       rank of the chosen version among available versions (0 = newest)
``environments`` extra environments beyond the first

Partition plans are always ranked after every single-environment candidate
(unless the ``partition`` strategy is requested) because isolation is a last resort.

The reference is the currently installed/locked pins when supplied, otherwise
the versions each root resolves to on its own.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

from ..exceptions import PartitionError, ResolutionError, ResolutionImpossible
from ..metadata import canonical_requirement, normalize_name, parse_requirement
from ..partitioning.partitioner import partition
from ..partitioning.plan import Plan
from ..reporting import schema_id
from ..resolver.base import Resolution, Resolver
from ..resolver.cache import CachedResolver

__all__ = ["STRATEGIES", "ConstraintChange", "CostWeights", "RepairPlan", "repair_roots"]


@dataclass(frozen=True)
class CostWeights:
    """Weights of the linear cost function (all non-negative)."""

    constraints: float = 0.0
    relaxed: float = 0.0
    direct: float = 0.0
    transitive: float = 0.0
    movement: float = 0.0
    behind: float = 0.0
    environments: float = 0.0


@dataclass(frozen=True)
class _Strategy:
    weights: CostWeights
    direction: str | None = None  # "up" | "down"
    stable_only: bool = False
    partition_only: bool = False


STRATEGIES: dict[str, _Strategy] = {
    "minimal-change": _Strategy(CostWeights(10, 5, 3, 1, 1, 0, 20)),
    "minimal-movement": _Strategy(CostWeights(1, 5, 1, 0.5, 20, 0, 20)),
    "preserve-direct": _Strategy(CostWeights(5, 20, 50, 0.5, 1, 0, 5)),
    "prefer-newer": _Strategy(CostWeights(10, 5, 1, 1, 0, 3, 20)),
    "prefer-stable": _Strategy(CostWeights(10, 5, 3, 1, 1, 0, 20), stable_only=True),
    "upgrade": _Strategy(CostWeights(10, 5, 3, 1, 1, 0, 20), direction="up"),
    "downgrade": _Strategy(CostWeights(10, 5, 3, 1, 1, 0, 20), direction="down"),
    "partition": _Strategy(CostWeights(environments=1), partition_only=True),
}


@dataclass(frozen=True)
class ConstraintChange:
    """An explicit proposal to rewrite one root requirement."""

    package: str
    old: str
    new: str
    relaxes: bool

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation."""
        return asdict(self)


@dataclass(frozen=True)
class RepairPlan:
    """A validated candidate fix.

    ``validated`` is always ``True`` for plans returned by the engine: it means
    the resolver accepted the complete requirement set (or every environment of
    the partition). It does **not** mean the code works; use ``isora verify``.
    """

    strategy: str
    kind: str
    changes: tuple[ConstraintChange, ...]
    requirements: tuple[str, ...]
    cost: float
    breakdown: Mapping[str, float]
    resolution: Resolution | None = None
    partition: Plan | None = None
    validated: bool = True
    notes: tuple[str, ...] = field(default=())
    digests: Mapping[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe representation (schema ``isora.repair-plan/1``)."""
        return {
            "schema": schema_id("repair-plan"),
            "strategy": self.strategy,
            "kind": self.kind,
            "validated": self.validated,
            "evidence": "metadata (resolver-validated); runtime behaviour unverified",
            "cost": round(self.cost, 4),
            "cost_breakdown": {k: round(v, 4) for k, v in sorted(self.breakdown.items())},
            "changes": [c.to_dict() for c in self.changes],
            "requirements": list(self.requirements),
            "pins": self.resolution.pins() if self.resolution else [],
            "partition": self.partition.summary() if self.partition else None,
            "notes": list(self.notes),
        }


class _BudgetExhausted(Exception):
    pass


class _Budgeted:
    """Counts resolver calls and aborts candidate generation when the budget is spent."""

    def __init__(self, inner: Resolver, limit: int | None) -> None:
        self.inner, self.limit, self.calls = inner, limit, 0
        if callable(getattr(inner, "versions", None)):
            self.versions = inner.versions  # type: ignore[attr-defined]

    def resolve(self, requirements: Sequence[str]) -> Resolution:
        if self.limit is not None and self.calls >= self.limit:
            raise _BudgetExhausted
        self.calls += 1
        return self.inner.resolve(requirements)


def _descend(
    resolver: Resolver,
    roots: list[str],
    core: Sequence[str],
    candidates: Callable[[str], list[tuple[str, ConstraintChange, int]]],
    evaluate: Callable[[list[str], list[ConstraintChange], Resolution], bool],
    singles: Mapping[tuple[str, ...], Resolution | ResolutionError],
    max_changes: int,
    protected: set[str],
    stop_at_first: bool,
) -> None:
    """Visit each conflicting set of rewritten requirements once."""
    from ..analysis.conflict import _deletion_core, _Probe

    visited: set[tuple[str, ...]] = set()
    probe = _Probe(resolver)
    learned: dict[frozenset[str], tuple[str, ...]] = {}

    def next_core(requirements: tuple[str, ...]) -> tuple[str, ...]:
        # The caller has already validated that this candidate fails. A known
        # conflict still present in it can guide the next edit.
        present = frozenset(requirements)
        for members, conflict in learned.items():
            if members <= present:
                return conflict
        conflict = tuple(_deletion_core(probe, requirements))
        learned[frozenset(conflict)] = conflict
        return conflict

    def visit(current: list[str], changes: list[ConstraintChange], conflict: Sequence[str]) -> bool:
        changed = {change.package for change in changes}
        for root in conflict:
            name = normalize_name(parse_requirement(root).name)
            if name in changed or name in protected:
                continue
            for replacement, change, _rank in candidates(root):
                updated = [r for r in current if r != root] + [replacement]
                key = tuple(sorted(updated))
                if key in visited:
                    continue
                visited.add(key)
                next_changes = [*changes, change]
                try:
                    previous = singles.get(key)
                    if isinstance(previous, ResolutionError):
                        raise previous
                    resolved = previous if previous is not None else resolver.resolve(updated)
                except ResolutionImpossible:
                    if len(next_changes) < max_changes and visit(
                        updated, next_changes, next_core(key)
                    ):
                        return True
                except ResolutionError:
                    continue
                else:
                    if evaluate(updated, next_changes, resolved) and stop_at_first:
                        return True
        return False

    visit(roots, [], core)


def _relaxable_roots(roots: list[str], protected: set[str]) -> dict[str, str]:
    relaxed = {}
    for root in roots:
        req = parse_requirement(root)
        if req.specifier and normalize_name(req.name) not in protected:
            relaxed[root] = _rewrite(root, "")
    return relaxed


def _relaxed_candidate(
    resolver: Resolver,
    roots: list[str],
    relaxed: dict[str, str],
    max_changes: int,
    prefetched: Resolution | ResolutionError | None,
    reuse_exact_pins: bool,
) -> tuple[list[str], list[ConstraintChange], Resolution] | None:
    """Keep original constraints already satisfied by one relaxed resolution."""
    if isinstance(prefetched, ResolutionError):
        return None
    relaxed_roots = [relaxed.get(root, root) for root in roots]
    try:
        resolved = prefetched if prefetched is not None else resolver.resolve(relaxed_roots)
        exact_witness = reuse_exact_pins
        candidate = list(roots)
        changes = []
        for i, root in enumerate(roots):
            if root not in relaxed:
                continue
            req = parse_requirement(root)
            if req.marker is not None and not req.marker.evaluate(
                {**resolved.marker_environment, "extra": ""}
            ):
                continue
            name = normalize_name(req.name)
            package = resolved.get(name)
            if package is None:
                exact_witness = False
                continue
            if req.specifier.contains(package.version, prereleases=True):
                spec = next(iter(req.specifier))
                exact_witness &= (
                    len(req.specifier) == 1
                    and spec.operator == "=="
                    and not spec.version.endswith(".*")
                    and not Version(package.version).is_prerelease
                )
                continue
            candidate[i] = relaxed[root]
            changes.append(ConstraintChange(name, _spec(root), "", True))
        if (
            not changes
            or len(changes) > max_changes
            or len({c.package for c in changes}) != len(changes)
        ):
            return None
        if sorted(candidate) == sorted(relaxed_roots):
            final = resolved
        elif exact_witness:
            # Each restored active root pins its already selected stable version.
            # Markers, extras, selected artifacts and pip's transitive solution stay intact.
            final = replace(resolved, requirements=tuple(sorted(candidate)))
        else:
            final = resolver.resolve(candidate)
    except ResolutionError:
        return None
    return candidate, changes, final


def _vdist(a: str, b: str) -> float:
    try:
        x, y = Version(a), Version(b)
    except InvalidVersion:
        return 1.0
    xs, ys = list(x.release) + [0] * 3, list(y.release) + [0] * 3
    return abs(xs[0] - ys[0]) + 0.1 * abs(xs[1] - ys[1]) + 0.01 * abs(xs[2] - ys[2])


def _reference(
    resolver: Resolver, roots: Sequence[str], current: Resolution | None
) -> dict[str, str]:
    if current is not None:
        return {p.name: p.version for p in current.packages}

    def resolutions() -> Iterator[Resolution]:
        if isinstance(resolver, CachedResolver) and resolver.batches_local_pip:
            for result in resolver.resolve_local_batch([(root,) for root in roots]):
                if isinstance(result, Resolution):
                    yield result
            return
        for root in roots:
            try:
                yield resolver.resolve([root])
            except ResolutionError:
                continue

    ref: dict[str, str] = {}
    for resolution in resolutions():
        for package in resolution.packages:
            previous = ref.get(package.name)
            if previous is None or Version(package.version) > Version(previous):
                ref[package.name] = package.version
    return ref


def _behind(
    res: Resolution, changes: Sequence[ConstraintChange], avail: Mapping[str, list[str]]
) -> list[int]:
    """Position (0 = newest) of each rewritten root's resolved version among known versions."""
    out = []
    for c in changes:
        pkg = res.get(c.package)
        known = avail.get(c.package, [])
        out.append(known.index(pkg.version) if pkg and pkg.version in known else 0)
    return out


def _spec(req: str) -> str:
    return ",".join(sorted(str(s) for s in parse_requirement(req).specifier))


def _rewrite(req: str, new_spec: str) -> str:
    r = parse_requirement(req)
    extras = f"[{','.join(sorted(r.extras))}]" if r.extras else ""
    mk = f" ; {r.marker}" if r.marker else ""
    return canonical_requirement(f"{normalize_name(r.name)}{extras}{new_spec}{mk}")


def repair_roots(
    resolver: Resolver,
    roots: Sequence[str],
    *,
    strategy: str = "minimal-change",
    current: Resolution | None = None,
    protected: Sequence[str] = (),
    weights: CostWeights | None = None,
    limit: int = 5,
    versions_per_root: int = 25,
    include_partition: bool = True,
    core: Sequence[str] | None = None,
    max_resolves: int | None = None,
    max_changes: int = 2,
    first_valid: bool = False,
) -> list[RepairPlan]:
    """Generate up to ``limit`` validated repair candidates, best first.

    Returns an empty list if ``roots`` already resolve. Protected packages are
    never rewritten and plans that change their resolved version are discarded.

    Args:
        resolver: Resolution backend used to validate every candidate.
        roots: The conflicting root requirements.
        strategy: One of :data:`STRATEGIES`.
        current: Installed/locked pins used as the movement reference.
        protected: Package names that must not change.
        weights: Overrides the strategy's cost weights.
        limit: Maximum number of plans returned.
        versions_per_root: How many available versions to try per root.
        include_partition: Add a partition candidate when constraint edits do not suffice
            or when ranking prefers it.
        core: Pre-computed minimal conflicting core (computed when omitted).
        max_changes: Largest number of root constraints a candidate may rewrite (default 2).
            Search is guided: after one rewrite, the new minimal conflict is recomputed and only
            its members are rewritten next, which is complete up to ``max_changes`` within the
            tried version sets. Larger values cost many more resolver calls.
        first_valid: Try a validated, bounded relaxation before ranking candidates. If it
            succeeds, return that plan. Otherwise stop the guided search at its first valid plan.
        max_resolves: Stop generating candidates after this many resolver calls; the
            result then carries a note that the candidate set is incomplete.

    Raises:
        PartitionError: Unknown ``strategy``.
    """
    from ..analysis.conflict import minimal_core

    if strategy not in STRATEGIES:
        raise PartitionError(
            f"unknown repair strategy {strategy!r}; choose from {sorted(STRATEGIES)}"
        )
    strat = STRATEGIES[strategy]
    w = weights or strat.weights
    prot = {normalize_name(p) for p in protected}
    roots = sorted({canonical_requirement(r) for r in roots})
    fast = first_valid and strategy == "minimal-change" and limit > 0
    relaxed = _relaxable_roots(roots, prot) if fast else {}
    reuse_exact_pins = (
        bool(relaxed) and isinstance(resolver, CachedResolver) and resolver.batches_local_pip
    )
    prefetched: Resolution | ResolutionError | None = None
    if (
        relaxed
        and reuse_exact_pins
        and isinstance(resolver, CachedResolver)
        and max_resolves is None
    ):
        initial, prefetched = resolver.resolve_local_batch(
            [roots, [relaxed.get(root, root) for root in roots]]
        )
        if isinstance(initial, Resolution):
            return []
        if not isinstance(initial, ResolutionImpossible):
            raise initial
    else:
        try:
            resolver.resolve(roots)
            return []
        except ResolutionImpossible:
            pass
    resolver = _Budgeted(resolver, max_resolves)
    ref: dict[str, str] | None = None

    def reference() -> dict[str, str]:
        nonlocal ref
        if ref is None:
            ref = _reference(resolver.inner, roots, current)
        return ref

    list_versions = getattr(resolver, "versions", None)
    notes: list[str] = []
    seen: set[tuple[str, ...]] = set()
    plans: list[RepairPlan] = []

    avail_cache: dict[str, list[str]] = {}

    def evaluate(
        new_roots: list[str],
        changes: list[ConstraintChange],
        res: Resolution,
    ) -> bool:
        key = tuple(sorted(new_roots))
        if key in seen:
            return False
        seen.add(key)
        root_names = {normalize_name(parse_requirement(r).name) for r in new_roots}
        ref = reference()
        changed = {
            p.name: (ref[p.name], p.version)
            for p in res.packages
            if p.name in ref and ref[p.name] != p.version
        }
        if prot & set(changed) or any(c.package in prot for c in changes):
            return False
        if strat.direction == "up" and any(Version(b) < Version(a) for a, b in changed.values()):
            return False
        if strat.direction == "down" and any(Version(b) > Version(a) for a, b in changed.values()):
            return False
        comp = {
            "constraints": float(len(changes)),
            "relaxed": float(sum(c.relaxes for c in changes)),
            "direct": float(sum(1 for n in changed if n in root_names)),
            "transitive": float(sum(1 for n in changed if n not in root_names)),
            "movement": sum(_vdist(a, b) for a, b in changed.values()),
            "behind": float(sum(_behind(res, changes, avail_cache))),
            "environments": 0.0,
        }
        cost = sum(getattr(w, k) * v for k, v in comp.items())
        plans.append(
            RepairPlan(strategy, "constraint-change", tuple(changes), tuple(key), cost, comp, res)
        )
        return True

    def candidates(root: str) -> list[tuple[str, ConstraintChange, int]]:
        name = normalize_name(parse_requirement(root).name)
        if name in prot:
            return []
        old = _spec(root)
        out: list[tuple[str, ConstraintChange, int]] = []
        if old:
            new_req = _rewrite(root, "")
            out.append((new_req, ConstraintChange(name, old, "", True), 99))
        if callable(list_versions):
            try:
                if name not in avail_cache:
                    avail_cache[name] = list(list_versions(name))
                avail = avail_cache[name]
            except AttributeError:
                avail = []
                notes.append("resolver cannot list versions; only constraint removal was tried")
            except ResolutionError as exc:
                notes.append(f"cannot list versions of {name}: {exc}")
                avail = []
            for rank, v in enumerate(avail[:versions_per_root]):
                try:
                    if strat.stable_only and Version(v).is_prerelease:
                        continue
                except InvalidVersion:
                    continue
                spec = f"=={v}"
                if spec == old:
                    continue
                relaxes = bool(old) and not SpecifierSet(old).contains(v, prereleases=True)
                out.append((_rewrite(root, spec), ConstraintChange(name, old, spec, relaxes), rank))
        else:
            notes.append("resolver cannot list versions; only constraint removal was tried")
        return out

    if not strat.partition_only:
        try:
            if relaxed:
                quick = _relaxed_candidate(
                    resolver, roots, relaxed, max_changes, prefetched, reuse_exact_pins
                )
                if quick is not None and evaluate(*quick):
                    return [replace(plans[0], notes=("first validated repair",))]
            core = list(core) if core is not None else minimal_core(resolver.inner, roots)
            singles = {r: candidates(r) for r in core}
            singles_to_check = [
                ([x for x in roots if x != r] + [new_req], change)
                for r, proposals in singles.items()
                for new_req, change, _ in proposals
            ]
            inner = resolver.inner
            results = None
            if (
                not fast
                and max_resolves is None
                and isinstance(inner, CachedResolver)
                and inner.batches_local_pip
            ):
                results = iter(inner.resolve_local_batch([reqs for reqs, _ in singles_to_check]))
            checked: dict[tuple[str, ...], Resolution | ResolutionError] = {}
            for reqs, change in singles_to_check:
                key = tuple(sorted(reqs))
                if results is not None:
                    result = next(results)
                else:
                    try:
                        result = resolver.resolve(reqs)
                    except ResolutionError as exc:
                        result = exc
                checked[key] = result
                if isinstance(result, Resolution) and evaluate(reqs, [change], result) and fast:
                    return [replace(plans[0], notes=("first validated repair",))]
            if not plans and max_changes >= 2:
                _descend(
                    resolver, roots, core, candidates, evaluate, checked, max_changes, prot, fast
                )
                if fast and plans:
                    return [replace(plans[0], notes=("first validated repair",))]
        except _BudgetExhausted:
            notes.append(
                f"resolver-call budget ({max_resolves}) exhausted: candidate set is incomplete"
            )
    if include_partition or strat.partition_only:
        try:
            pplan = partition(roots, resolver.inner)
        except (PartitionError, ResolutionError) as exc:
            notes.append(f"partition candidate unavailable: {exc}")
        else:
            partition_ref = reference() if prot else {}
            changed_by_env = {
                p.name
                for e in pplan.environments
                for p in e.resolution.packages
                if p.name in partition_ref and partition_ref[p.name] != p.version
            }
            if not (prot & changed_by_env):
                n = len(pplan.environments)
                comp = {
                    k: 0.0
                    for k in (
                        "constraints",
                        "relaxed",
                        "direct",
                        "transitive",
                        "movement",
                        "behind",
                    )
                }
                comp["environments"] = float(n - 1)
                plans.append(
                    RepairPlan(
                        strategy,
                        "partition",
                        (),
                        tuple(roots),
                        sum(getattr(w, k) * v for k, v in comp.items()),
                        comp,
                        None,
                        pplan,
                        notes=(f"{n} environments; use isora isolate/run to execute them",),
                    )
                )
    demote = not strat.partition_only
    plans.sort(
        key=lambda p: (
            demote and p.kind == "partition",
            p.cost,
            len(p.changes),
            p.kind,
            p.requirements,
        )
    )
    return [
        RepairPlan(**{**p.__dict__, "notes": (*p.notes, *notes)}) if notes else p
        for p in plans[:limit]
    ]
