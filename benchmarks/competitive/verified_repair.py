"""Measure a verified repair workflow on incompatible public Boto3/Botocore wheels."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
import time
from pathlib import Path

from isora import Project, __version__

ROOTS = ["boto3==1.34.0", "botocore==1.36.26"]
TEST = (
    "import boto3, botocore; "
    "assert 'us-east-1' in boto3.Session().get_available_regions('s3'); "
    "print(boto3.__version__, botocore.__version__)"
)


def run(
    wheelhouse: Path,
    *,
    roots: list[str] = ROOTS,
    imports: list[str] | None = None,
    test: str = TEST,
    protected: tuple[str, ...] = (),
    higher_order: bool = False,
    expect_conflict: bool = True,
    expected_core: tuple[str, ...] | None = None,
    backend: str = "auto",
) -> dict:
    seconds = {}
    total = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="isora-verified-repair-") as tmp:
        root = Path(tmp)
        os.environ.update(
            ISORA_CACHE_DIR=str(root / "cache"), UV_CACHE_DIR=str(root / "uv-cache"),
            AWS_EC2_METADATA_DISABLED="true",
        )  # fmt: skip
        (root / "pyproject.toml").write_text(
            '[project]\nname = "repair-probe"\nversion = "0"\n'
            f"dependencies = {json.dumps(roots)}\n"
            "[tool.isora]\noffline = true\n"
            f"protected = {json.dumps(protected)}\n"
            f"find-links = {json.dumps([wheelhouse.as_posix()])}\n",
            encoding="utf-8",
        )
        project = Project(root)
        start = time.perf_counter()
        report = project.check("resolve")
        seconds["diagnose"] = time.perf_counter() - start
        if expect_conflict:
            if (
                report.explanation is None
                or set(report.explanation.core) != set(expected_core or roots)
                or report.explanation.higher_order != higher_order
            ):
                raise RuntimeError(f"unexpected initial conflict: {report.render()}")
        elif report.has_conflicts:
            raise RuntimeError(f"unexpected conflict: {report.render()}")

        start = time.perf_counter()
        plans = project.repair()
        plan = (
            next(plan for plan in plans if plan.kind == "constraint-change")
            if expect_conflict
            else None
        )
        seconds["plan"] = time.perf_counter() - start
        if plan is not None and len(plan.changes) != 1:
            raise RuntimeError(f"expected a one-change plan: {plan.changes}")
        if not expect_conflict and plans:
            raise RuntimeError("expected no repair for an already compatible project")

        start = time.perf_counter()
        evidence = project.verify(
            plan, imports=["boto3", "botocore"] if imports is None else imports,
            test=["python", "-c", test],
            authorize_install=True, authorize_tests=True, backend=backend,
        )  # fmt: skip
        seconds["verify"] = time.perf_counter() - start
        if evidence.evidence != "test-verified":
            raise RuntimeError(f"verification failed: {evidence.to_dict()}")

        start = time.perf_counter()
        if plan is not None:
            project.apply_repair(
                plan, confirm=True, evidence=evidence.to_dict(), min_evidence="test-verified"
            )
        verified = project.check("resolve")
        seconds["apply_and_recheck"] = time.perf_counter() - start
        if verified.has_conflicts:
            raise RuntimeError(f"applied repair failed recheck: {verified.render()}")
        data = {
            "isora": __version__,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "roots": roots,
            "conflict_core": list(report.explanation.core) if report.explanation else [],
            "higher_order": bool(report.explanation and report.explanation.higher_order),
            "applied_requirements": project.declared(),
            "seconds": seconds,
            "wall_seconds": time.perf_counter() - total,
            "evidence": evidence.to_dict(),
        }
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not args.wheelhouse.is_dir():
        parser.error("--wheelhouse must be a directory")
    result = run(args.wheelhouse.resolve())
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
