"""Applying a repair plan to manifest files (explicit, previewable, reversible)."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..exceptions import IsoraError
from ..metadata import normalize_name, parse_requirement

if TYPE_CHECKING:
    from ..project.project import Project
    from .engine import RepairPlan

__all__ = ["apply_plan"]

_LITERAL = re.compile(r"""(["'])([^"'\n]+)\1""")


def _rewrite_literal(text: str, name: str, new_spec: str) -> str:
    req = parse_requirement(text)
    extras = f"[{','.join(sorted(req.extras))}]" if req.extras else ""
    marker = f" ; {req.marker}" if req.marker else ""
    return f"{req.name}{extras}{new_spec}{marker}"


def _edit(path: str, text: str, changes: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """Return ``(new_text, preview_lines)`` after rewriting each ``(package, new_spec)``."""
    preview: list[str] = []
    for name, new_spec in changes:
        hits: list[re.Match[str]] = []
        for m in _LITERAL.finditer(text) if path.endswith(".toml") else _line_matches(text):
            try:
                req = parse_requirement(m.group(2))
            except ValueError:
                continue
            if normalize_name(req.name) == name:
                hits.append(m)
        if len(hits) != 1:
            raise IsoraError(
                f"{path}: found {len(hits)} entries for {name}; refusing to guess "
                "(edit the file manually)"
            )
        m = hits[0]
        old = m.group(2)
        new = _rewrite_literal(old, name, new_spec)
        preview.append(f"{path}: {old} -> {new}")
        text = text[: m.start(2)] + new + text[m.end(2) :]
    return text, preview


def _line_matches(text: str) -> list[re.Match[str]]:
    return list(re.finditer(r"^()([^\s#-][^#\n]*?)\s*(?:#.*)?$", text, re.MULTILINE))


def apply_plan(
    project: Project,
    plan: RepairPlan,
    *,
    confirm: bool,
    evidence: dict[str, Any] | None = None,
    min_evidence: str | None = None,
) -> list[str]:
    """See :meth:`isora.Project.apply_repair`."""
    if plan.kind != "constraint-change":
        raise IsoraError("only constraint-change plans can be applied; use `isora partition`")
    if project.file_digests() != dict(plan.digests):
        raise IsoraError("project files changed since this plan was made; re-run the analysis")
    if min_evidence:
        _check_evidence(plan, evidence, min_evidence)
    wanted = [(c.package, c.new) for c in plan.changes]
    root = project.root
    target = "pyproject.toml" if (root / "pyproject.toml").is_file() else "requirements.txt"
    if target == "pyproject.toml" and not project.manifest.requirements:
        target = "requirements.txt"
    path = root / target
    raw = path.read_bytes()
    original = raw.decode("utf-8")
    new_text, preview = _edit(target, original, wanted)
    if not confirm:
        return preview
    backup = _free_backup(path)
    shutil.copy2(path, backup)
    _atomic_write(path, new_text.encode("utf-8"))
    project._manifest = None
    try:
        project.resolver.resolve(project.declared())
    except Exception as exc:
        _atomic_write(path, raw)
        project._manifest = None
        raise IsoraError(f"edited manifest failed validation and was restored: {exc}") from exc
    digest = hashlib.sha256(new_text.encode()).hexdigest()
    return [*preview, f"backup: {backup.name}", f"sha256: {digest[:12]}"]


def _check_evidence(plan: RepairPlan, record: dict[str, Any] | None, minimum: str) -> None:
    from ..verification.verify import EVIDENCE_ORDER

    if minimum not in EVIDENCE_ORDER[1:]:
        raise IsoraError(f"unknown evidence level {minimum!r}; choose from {EVIDENCE_ORDER[1:]}")
    if not record or record.get("schema") != "isora.verify/1":
        raise IsoraError("an isora.verify/1 evidence record is required for --min-evidence")
    if sorted(record.get("target_requirements", [])) != sorted(plan.requirements):
        raise IsoraError("the evidence record was made for a different set of requirements")
    got = record.get("evidence", "unknown")
    if (
        got == "failed"
        or got not in EVIDENCE_ORDER
        or EVIDENCE_ORDER.index(got) < EVIDENCE_ORDER.index(minimum)
    ):
        raise IsoraError(f"evidence is {got!r}; at least {minimum!r} is required to apply")


def _free_backup(path: Path) -> Path:
    """First unused ``<file>.isora-bak[.N]`` so earlier backups are never overwritten."""
    cand = path.with_name(path.name + ".isora-bak")
    n = 0
    while cand.exists():
        n += 1
        cand = path.with_name(f"{path.name}.isora-bak.{n}")
    return cand


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
