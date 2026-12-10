"""Command implementations. Each returns an exit status."""

from __future__ import annotations

import argparse
import importlib.util
import json
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..exceptions import IsoraError
from ..metadata import normalize_name, parse_requirement
from .main import EXIT_ENVIRONMENT, EXIT_FINDINGS, EXIT_OK, EXIT_UNRESOLVABLE

if TYPE_CHECKING:
    from ..environment.manager import EnvironmentManager
    from ..graph.model import DependencyGraph
    from ..project import Project
    from .main import Out

__all__ = [
    "cache",
    "check",
    "diff",
    "doctor",
    "env",
    "explain",
    "impact",
    "isolate",
    "matrix",
    "partition",
    "repair",
    "run",
    "tree",
    "verify",
]  # fmt: skip


def _project(args: argparse.Namespace) -> Project:
    from ..project import Project

    project = Project(args.project, offline=True if getattr(args, "offline", False) else None)
    wheelhouse = getattr(args, "wheelhouse", None)
    if wheelhouse is None:
        return project

    from dataclasses import replace

    from ..resolver import WheelhouseResolver

    directory = Path(wheelhouse).resolve()
    config = replace(
        project.config, index_url=None, extra_index_urls=(), find_links=(str(directory),)
    )
    resolver = WheelhouseResolver(directory, constraints=project.manifest.constraints)
    return Project(project.root, config=config, resolver=resolver, offline=True)


def check(args: argparse.Namespace, out: Out) -> int:
    """``isora check``."""
    proj = _project(args)
    rep = proj.check(args.source)
    if out.json:
        out.emit(rep.to_dict(), "")
    elif not out.quiet:
        out.emit(None, rep.render())
    if args.ci:
        ci = proj.config.ci
        bad = [
            f
            for f in rep.findings
            if (f.kind in ("conflict", "missing") and ci.fail_on_conflicts)
            or (f.kind == "python" and ci.fail_on_python_incompatible)
        ]
        return EXIT_FINDINGS if bad else EXIT_OK
    return EXIT_FINDINGS if rep.has_conflicts else EXIT_OK


def _render_tree(graph: DependencyGraph, depth: int) -> str:
    lines: list[str] = []

    def label(name: str) -> str:
        node = graph.nodes.get(name)
        return f"{name}=={node.version}" if node else name

    def walk(name: str, prefix: str, level: int, trail: tuple[str, ...]) -> None:
        kids = graph.dependencies_of(name)
        for i, k in enumerate(kids):
            last = i == len(kids) - 1
            cyc = " (circular)" if k in trail else ""
            lines.append(f"{prefix}{'└── ' if last else '├── '}{label(k)}{cyc}")
            if not cyc and (depth == 0 or level + 1 < depth):
                walk(k, prefix + ("    " if last else "│   "), level + 1, (*trail, k))

    tops = sorted({e.child for e in graph.edges if e.parent == "<root>"}) or sorted(graph.nodes)
    for t in tops:
        lines.append(label(t))
        walk(t, "", 0, (t,))
    return "\n".join(lines)


def tree(args: argparse.Namespace, out: Out) -> int:
    """``isora tree``."""
    graph = _project(args).dependencies(args.source)
    if args.reverse:
        names = graph.reverse_dependencies(args.reverse)
        data = {"package": args.reverse, "dependents": names}
        out.emit(data, "\n".join([args.reverse, *[f"  <- {n}" for n in names]]))
    else:
        out.emit(graph.to_dict(), _render_tree(graph, args.depth))
    return EXIT_OK


def explain(args: argparse.Namespace, out: Out) -> int:
    """``isora explain [NAME]``."""
    proj = _project(args)
    if args.name:
        graph = proj.dependencies(args.source)
        text = graph.explain(args.name)
        out.emit({"package": args.name, "explanation": text.splitlines()}, text)
        return EXIT_OK if normalize_name(args.name) in graph.nodes else EXIT_FINDINGS
    rep = proj.check(args.source)
    out.emit(rep.to_dict(), rep.render())
    return EXIT_FINDINGS if rep.has_conflicts else EXIT_OK


def impact(args: argparse.Namespace, out: Out) -> int:
    """``isora impact``."""
    rep = _project(args).impact(*args.changes, baseline=args.baseline)
    out.emit(rep.to_dict(), rep.render())
    return EXIT_OK if rep.resolvable else EXIT_UNRESOLVABLE


def _repair_search_options(args: argparse.Namespace) -> dict[str, Any]:
    if args.max_changes < 1:
        raise IsoraError("--max-changes must be at least 1")
    return {"first_valid": args.first_valid, "max_changes": args.max_changes}


def repair(args: argparse.Namespace, out: Out) -> int:
    """``isora repair``."""
    proj = _project(args)
    search_options = _repair_search_options(args)
    plans = (
        proj.repair(args.strategy, limit=args.limit, **search_options) if args.first_valid else None
    )
    rep = proj.check("resolve", explain=not args.first_valid)
    if not rep.has_conflicts:
        msg = "No conflict in the declared requirements; nothing to repair."
        out.emit({"conflict": False, "plans": []}, msg)
        return EXIT_OK
    if plans is None:
        plans = proj.repair(args.strategy, limit=args.limit, **search_options)
    if args.apply is not None:
        if not 1 <= args.apply <= len(plans):
            raise IsoraError(f"--apply {args.apply}: choose a plan between 1 and {len(plans)}")
        evidence = None
        if args.evidence:
            import json as _json

            evidence = _json.loads(Path(args.evidence).read_text(encoding="utf-8"))
        lines = proj.apply_repair(
            plans[args.apply - 1],
            confirm=args.yes,
            evidence=evidence,
            min_evidence=args.min_evidence,
        )
        head = "Applied:" if args.yes else "Preview (nothing written; add --yes to apply):"
        out.emit(
            {"applied": args.yes, "changes": lines}, "\n".join([head, *[f"  {x}" for x in lines]])
        )
        return EXIT_OK
    status = EXIT_OK if plans else EXIT_UNRESOLVABLE
    if out.json:
        out.emit(
            {"conflict": True, "check": rep.to_dict(), "plans": [p.to_dict() for p in plans]}, ""
        )
        return status
    if out.quiet:
        return status

    lines = [rep.render(), ""]
    for i, p in enumerate(plans, 1):
        lines.append(f"[{i}] {p.kind} (cost {p.cost:.2f}, {p.strategy}) - validated by resolver")
        for c in p.changes:
            flag = "  [relaxes your constraint]" if c.relaxes else ""
            selected = p.resolution.get(c.package) if p.resolution else None
            pin = f" (selects {selected.pin})" if selected is not None else ""
            lines.append(f"      {c.package}: {c.old or '(any)'} -> {c.new or '(any)'}{flag}{pin}")
        if p.partition:
            lines.append("      " + p.partition.explain().replace("\n", "\n      "))
        lines.extend(f"      note: {n}" for n in p.notes)
    if plans:
        lines.append(
            "\nNothing was changed. Candidates are metadata-validated, not tested; "
            "run your tests against the chosen one."
        )
    out.emit(None, "\n".join(lines))
    return status


def diff(args: argparse.Namespace, out: Out) -> int:
    """``isora diff``."""
    proj = _project(args)
    d = proj.diff(args.old, args.new, resolve=args.resolve)
    out.emit(d.to_dict(), d.render())
    if not args.ci:
        return EXIT_OK
    ci = proj.config.ci
    protected = {normalize_name(p) for p in proj.config.protected}
    touched = {c.name for c in d.pin_changes} | {p for p, _, _ in d.constraints_changed}
    for r in (*d.requirements_added, *d.requirements_removed):
        touched.add(normalize_name(parse_requirement(r).name))
    failing = (ci.fail_on_new_conflicts and bool(d.new_conflicts)) or (
        ci.fail_on_protected_change and bool(protected & touched)
    )
    return EXIT_FINDINGS if failing else EXIT_OK


def partition(args: argparse.Namespace, out: Out) -> int:
    """``isora partition``."""
    from ..partitioning import partition as run_partition

    proj = _project(args)
    reqs = args.requirements or proj.declared()
    plan = run_partition(
        reqs,
        proj.resolver,
        strategy="exact" if args.exact else "greedy",
        together=[x.split(",") for x in args.together],
        apart=[x.split(",") for x in args.apart],
    )
    if args.save:
        plan.save(args.save)
    out.emit(plan.summary(), plan.explain())
    return EXIT_OK


def _tool(name: str) -> tuple[bool, str]:
    path = shutil.which(name)
    return (path is not None, path or "not found")


def doctor(args: argparse.Namespace, out: Out) -> int:
    """``isora doctor``."""
    from ..paths import cache_dir

    checks: list[dict[str, object]] = []

    def add(name: str, ok: bool, detail: str, required: bool = True) -> None:
        checks.append({"name": name, "ok": ok, "required": required, "detail": detail})

    add("python", sys.version_info >= (3, 10), sys.version.split()[0])
    try:
        pv = subprocess.run(
            [sys.executable, "-m", "pip", "--version"], capture_output=True, text=True, timeout=60
        ).stdout.split()
        add(
            "pip",
            len(pv) > 1,
            f"{pv[1]} (>= 22.2 needed for --report)" if len(pv) > 1 else "missing",
        )
    except (OSError, subprocess.SubprocessError):
        add("pip", False, "cannot run pip")
    add("venv", importlib.util.find_spec("venv") is not None, "stdlib venv module", False)
    add("ensurepip", importlib.util.find_spec("ensurepip") is not None, "venvs with pip", False)
    add("uv", *_tool("uv"), False)
    ok, where = _tool("git")
    add("git", ok, f"{where} (needed by `isora diff`)", False)
    add("numpy", importlib.util.find_spec("numpy") is not None, "optional, array transport", False)
    cd = cache_dir()
    try:
        cd.mkdir(parents=True, exist_ok=True)
        probe = cd / ".write-test"
        probe.write_text("x")
        probe.unlink()
        add("cache", True, str(cd))
    except OSError as exc:
        add("cache", False, f"{cd}: {exc}")
    try:
        proj = _project(args)
        man = proj.manifest
        add("project", True, f"{proj.root} ({len(man.requirements)} requirements)", False)
        for d in man.diagnostics:
            add("manifest", False, d, False)
    except Exception as exc:
        add("project", False, str(exc), False)
    bad = [c for c in checks if not c["ok"] and c["required"]]
    lines = [
        f"[{'ok' if c['ok'] else ('FAIL' if c['required'] else 'warn')}] {c['name']}: {c['detail']}"
        for c in checks
    ]
    out.emit({"ok": not bad, "checks": checks}, "\n".join(lines))
    return EXIT_ENVIRONMENT if bad else EXIT_OK


def verify(args: argparse.Namespace, out: Out) -> int:
    """``isora verify``."""
    proj = _project(args)
    plan = None
    if args.plan is not None:
        plans = proj.repair(args.strategy, **_repair_search_options(args))
        if not 1 <= args.plan <= len(plans):
            raise IsoraError(f"--plan {args.plan}: choose a plan between 1 and {len(plans)}")
        plan = plans[args.plan - 1]
    rec = proj.verify(
        plan,
        imports=args.imports,
        test=shlex.split(args.test) if args.test else None,
        authorize_install=args.allow_install,
        authorize_tests=args.allow_tests,
        timeout=args.timeout,
        extra_requirements=args.extra,
        backend=args.backend,
        memory_mb=args.memory_mb,
    )
    data = rec.to_dict()
    if args.record:
        Path(args.record).write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    lines = [f"evidence: {rec.evidence}"]
    for e in rec.environments:
        lines.append(
            f"  {e.name}: {e.evidence} (resolution={e.resolution} install={e.installation} "
            f"consistency={e.consistency} imports={e.imports} tests={e.tests})"
        )
        if e.infrastructure_failure:
            lines.append(f"    infrastructure failure: {e.infrastructure_failure}")
    lines.append("Virtual environments are not security sandboxes; tests run with your privileges.")
    out.emit(data, "\n".join(lines))
    if rec.evidence == "failed":
        return EXIT_FINDINGS
    needs = [
        e for e in rec.environments
        if "not-authorized" in (e.installation, e.tests) or e.infrastructure_failure
    ]  # fmt: skip
    return EXIT_ENVIRONMENT if needs else EXIT_OK


def matrix(args: argparse.Namespace, out: Out) -> int:
    """``isora matrix``: plan only unless installation is authorized."""
    from ..matrix import parse_vary, plan_matrix, run_matrix
    from ..resolver.base import IndexConfig

    proj = _project(args)
    pythons = [p.strip() for p in args.python.split(",") if p.strip()] or [
        f"{sys.version_info.major}.{sys.version_info.minor}"
    ]
    dims: dict[str, list[str]] = {}
    for text in args.vary:
        name, reqs = parse_vary(text)
        if name in dims:
            raise IsoraError(f"--vary names {name} twice")
        dims[name] = reqs
    plan = plan_matrix(pythons, dims, args.strategy)
    if not args.allow_install:
        data = {"mode": "plan", **plan.to_dict()}
        lines = [
            f"strategy {plan.strategy}: {plan.full_size} full combinations -> "
            f"{len(plan.cells) + len(plan.skipped)} selected, {len(plan.cells)} runnable"
        ]
        lines += [f"  {c.label}" for c in plan.cells]
        lines += [f"  skipped {c.label}: {why}" for c, why in plan.skipped]
        lines.append(
            "Planning only. Add --allow-install (and --allow-tests for --test) to execute."
        )
        out.emit(data, "\n".join(lines))
        return EXIT_OK
    c = proj.config
    report = run_matrix(
        plan, proj.declared(), project_root=proj.root, config=c,
        index=IndexConfig(c.index_url, c.extra_index_urls, c.find_links, no_index=proj.offline),
        imports=args.imports or list(c.verify.imports),
        test_command=shlex.split(args.test) if args.test else (list(c.verify.command) or None),
        authorize_install=True, authorize_tests=args.allow_tests, jobs=args.jobs,
        max_envs=args.max_envs, timeout=args.timeout, memory_mb=args.memory_mb,
        use_cache=not args.no_cache, backend=args.backend, extra_requirements=args.extra,
    )  # fmt: skip
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    lines = [
        f"{r['python']:>5} {r['values']} -> {r['status']}{' (cached)' if r['cached'] else ''}"
        for r in report["cells"]
    ]
    lines += [
        f"summary: {report['summary']}",
        *[f"  skipped: {s['cell']}: {s['reason']}" for s in report["skipped"]],
    ]
    out.emit(report, "\n".join(lines))
    bad = {"failed", "unresolvable", "unsupported"} & set(report["summary"])
    infra = {"infrastructure-failure", "not-authorized"} & set(report["summary"])
    return EXIT_FINDINGS if bad else (EXIT_ENVIRONMENT if infra else EXIT_OK)


def _manager(args: argparse.Namespace, proj: Project | None = None) -> EnvironmentManager:
    from ..environment.manager import EnvironmentManager

    if proj is None:
        return EnvironmentManager()
    from ..resolver.base import IndexConfig

    c = proj.config
    index = IndexConfig(c.index_url, c.extra_index_urls, c.find_links, no_index=proj.offline)
    return EnvironmentManager(
        index=index, backend=getattr(args, "backend", "auto"), python=proj.python
    )


def isolate(args: argparse.Namespace, out: Out) -> int:
    """``isora isolate``: partition, then create/reuse one environment per partition."""
    from ..environment.manager import AuthorizationRequired
    from ..partitioning import partition as run_partition

    proj = _project(args)
    reqs = args.requirements or proj.declared()
    plan = run_partition(
        reqs, proj.resolver, strategy="exact" if args.exact else "greedy",
        together=[x.split(",") for x in args.together], apart=[x.split(",") for x in args.apart],
    )  # fmt: skip
    mgr = _manager(args, proj)
    rows: list[dict[str, Any]] = []
    missing = False
    for spec in plan.environments:
        row: dict[str, Any] = {"name": spec.name, "roots": list(spec.roots)}
        try:
            env = mgr.ensure(spec, authorize_install=args.allow_install)
            row |= {"fingerprint": env.fingerprint, "python": str(env.python), "status": "ready"}
        except AuthorizationRequired:
            missing = True
            row |= {
                "fingerprint": spec.fingerprint,
                "python": None,
                "status": "not-created (installation not authorized)",
            }
        rows.append(row)
    data = {"environments": rows, "plan": plan.summary()}
    lines = [
        f"{r['name']}: {r['status']}  {', '.join(r['roots'])}"
        + (f"\n    {r['python']}" if r["python"] else "")
        for r in rows
    ]
    if missing:
        lines.append(
            "Add --allow-install to create the missing environments "
            "(downloads and installs packages)."
        )
    out.emit(data, "\n".join(lines))
    return EXIT_ENVIRONMENT if missing else EXIT_OK


def run(args: argparse.Namespace, out: Out) -> int:
    """``isora run``: execute a command with the environment's interpreter first on PATH."""
    import os
    import subprocess

    from ..partitioning import partition as run_partition

    proj = _project(args)
    mgr = _manager(args, proj)
    cmd = list(args.cmd)
    if cmd[:1] == ["--"]:
        cmd = cmd[1:]
    if not cmd:
        raise IsoraError("no command given; use: isora run --env FP -- python script.py")
    if args.env:
        env = mgr.require(args.env)
    elif args.requirement:
        plan = run_partition([args.requirement], proj.resolver)
        env = mgr.ensure(plan.environments[0], authorize_install=args.allow_install)
    else:
        raise IsoraError("choose an environment with --env FINGERPRINT or --requirement REQ")
    environ = dict(os.environ)
    environ["PATH"] = str(env.bin_dir) + os.pathsep + environ.get("PATH", "")
    environ["VIRTUAL_ENV"] = str(env.path / "venv")
    environ.pop("PYTHONHOME", None)
    try:
        from ..verification.verify import resolve_command

        return subprocess.run(resolve_command(cmd, environ), env=environ, check=False).returncode
    except OSError as exc:
        raise IsoraError(f"cannot run {cmd[0]!r}: {exc}") from exc


def env(args: argparse.Namespace, out: Out) -> int:
    """``isora env list|remove``."""
    mgr = _manager(args)
    if args.action == "list":
        envs = mgr.environments()
        out.emit(
            {"environments": [e.to_dict() for e in envs]},
            "\n".join(
                f"{e.fingerprint[:16]}  py{e.python_version}  "
                f"{len(e.packages)} packages  {e.backend}"
                for e in envs
            )
            or "no environments",
        )
        return EXIT_OK
    if not args.fingerprint:
        raise IsoraError("env remove needs a fingerprint")
    removed = mgr.remove(args.fingerprint)
    out.emit({"removed": removed}, "removed" if removed else "no such environment")
    return EXIT_OK if removed else EXIT_FINDINGS


def cache(args: argparse.Namespace, out: Out) -> int:
    """``isora cache info|clean`` (deletion needs --yes unless interactive)."""
    from ..paths import cache_dir

    mgr = _manager(args)
    if args.action == "info":
        info = mgr.info()
        info["cache_root"] = str(cache_dir())
        out.emit(info, "\n".join(f"{k}: {v}" for k, v in info.items()))
        return EXIT_OK
    if not args.yes:
        if not sys.stdin.isatty():
            raise IsoraError("refusing to delete without --yes (stdin is not interactive)")
        if (
            input(f"delete all Isora environments under {cache_dir()}? [y/N] ").strip().lower()
            != "y"
        ):
            return EXIT_FINDINGS
    n = mgr.clean()
    import shutil

    for sub in ("resolutions", "matrix-results", "pip-bootstrap"):
        shutil.rmtree(cache_dir() / sub, ignore_errors=True)
    out.emit({"removed_environments": n}, f"removed {n} environment(s) and cached results")
    return EXIT_OK
