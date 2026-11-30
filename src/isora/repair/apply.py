"""Applying a repair plan to manifest files (explicit, previewable, reversible)."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from typing import TYPE_CHECKING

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


def apply_plan(project: Project, plan: RepairPlan, *, confirm: bool) -> list[str]:
    """See :meth:`isora.Project.apply_repair`."""
    if plan.kind != "constraint-change":
        raise IsoraError("only constraint-change plans can be applied; use `isora partition`")
    if project.file_digests() != dict(plan.digests):
        raise IsoraError("project files changed since this plan was made; re-run the analysis")
    wanted = [(c.package, c.new) for c in plan.changes]
    root = project.root
    target = "pyproject.toml" if (root / "pyproject.toml").is_file() else "requirements.txt"
    if target == "pyproject.toml" and not project.manifest.requirements:
        target = "requirements.txt"
    path = root / target
    original = path.read_text(encoding="utf-8")
    new_text, preview = _edit(target, original, wanted)
    if not confirm:
        return preview
    backup = path.with_name(path.name + ".isora-bak")
    shutil.copy2(path, backup)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
        fh.write(new_text)
    os.replace(tmp, path)
    project._manifest = None
    try:
        project.resolver.resolve(project.declared())
    except Exception as exc:
        shutil.copy2(backup, path)
        project._manifest = None
        raise IsoraError(f"edited manifest failed validation and was restored: {exc}") from exc
    digest = hashlib.sha256(new_text.encode()).hexdigest()
    return [*preview, f"backup: {backup.name}", f"sha256: {digest[:12]}"]
