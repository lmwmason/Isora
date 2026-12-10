"""Argument parsing and dispatch for the ``isora`` command."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from typing import Any

from .. import __version__

EXIT_OK = 0
EXIT_FINDINGS = 1  # policy failure / conflicts found
EXIT_USAGE = 2  # argparse
EXIT_UNRESOLVABLE = 3  # requirements cannot be resolved
EXIT_ENVIRONMENT = 4  # infrastructure problem (pip, filesystem, git)
EXIT_INPUT = 5  # invalid configuration, requirement or lockfile

__all__ = [
    "EXIT_ENVIRONMENT",
    "EXIT_FINDINGS",
    "EXIT_INPUT",
    "EXIT_OK",
    "EXIT_UNRESOLVABLE",
    "EXIT_USAGE",
    "build_parser",
    "main",
]

_SOURCES = ["auto", "lock", "installed", "resolve"]


class Out:
    """Output policy shared by all commands."""

    def __init__(self, json_mode: bool, quiet: bool, verbose: bool) -> None:
        self.json = json_mode
        self.quiet = quiet
        self.verbose = verbose

    def emit(self, data: Any, text: str) -> None:
        """Print ``data`` as JSON in ``--json`` mode, otherwise ``text`` (unless ``--quiet``)."""
        if self.json:
            print(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))
        elif not self.quiet:
            print(text)


def _common(p: argparse.ArgumentParser, *, offline: bool = True) -> None:
    p.add_argument("--project", default=".", metavar="DIR", help="project directory (default: .)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("-q", "--quiet", action="store_true", help="suppress human-readable output")
    p.add_argument("-v", "--verbose", action="store_true", help="show tracebacks and extra detail")
    if offline:
        p.add_argument(
            "--offline", action="store_true", help="never contact a package index (fail instead)"
        )


def _repair_search_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--wheelhouse",
        metavar="DIR",
        help="resolve offline against stable wheels compatible with the running interpreter in DIR",
    )
    parser.add_argument(
        "--first-valid",
        action="store_true",
        help="with minimal-change, try a fast validated repair before ranking candidates",
    )
    parser.add_argument(
        "--max-changes", type=int, default=2, help="maximum number of root constraints to change"
    )


def build_parser() -> argparse.ArgumentParser:
    """Create the top-level parser."""
    parser = argparse.ArgumentParser(
        prog="isora",
        description="Change dependencies with confidence: the dependency intelligence and "
        "compatibility engine for Python.",
        epilog="Exit codes: 0 ok, 1 findings/policy failure, 2 usage, 3 unresolvable, "
        "4 environment/infrastructure, 5 invalid input.",
    )
    parser.add_argument("--version", action="version", version=f"isora {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("check", help="inspect dependency consistency")
    _common(p)
    p.add_argument("--source", default="auto", choices=_SOURCES)
    p.add_argument("--ci", action="store_true", help="apply [tool.isora.ci] failure policies")

    p = sub.add_parser("tree", help="display dependency relationships")
    _common(p)
    p.add_argument("--source", default="auto", choices=_SOURCES)
    p.add_argument("--reverse", metavar="NAME", help="show everything that depends on NAME")
    p.add_argument("--depth", type=int, default=0, help="limit depth (0 = unlimited)")

    p = sub.add_parser("explain", help="explain a dependency (or the conflicts without a name)")
    _common(p)
    p.add_argument("name", nargs="?")
    p.add_argument("--source", default="auto", choices=_SOURCES)

    p = sub.add_parser("impact", help="analyze proposed dependency changes (read-only)")
    _common(p)
    p.add_argument(
        "changes",
        nargs="+",
        metavar="CHANGE",
        help="e.g. numpy==2.2.0, -numpy (remove), python:3.11",
    )
    p.add_argument("--baseline", default="resolve", choices=["resolve", "lock"])

    p = sub.add_parser("repair", help="generate validated repair strategies (never applied)")
    _common(p)
    p.add_argument(
        "--strategy", help="minimal-change (default), minimal-movement, preserve-direct, ..."
    )
    p.add_argument("--limit", type=int, default=5)
    _repair_search_options(p)
    p.add_argument("--dry-run", action="store_true", help="show plans only (the default)")
    p.add_argument("--apply", type=int, metavar="N", help="preview applying plan N to the manifest")
    p.add_argument("--yes", action="store_true", help="with --apply: actually write the change")
    p.add_argument(
        "--evidence", metavar="FILE", help="verification record required by --min-evidence"
    )
    p.add_argument(
        "--min-evidence",
        choices=["installed", "import-verified", "test-verified"],
        help="with --apply --yes: refuse unless the record shows at least this level",
    )

    p = sub.add_parser(
        "verify", help="verify a plan or the declared set in an isolated environment"
    )
    _common(p)
    p.add_argument(
        "--plan", type=int, metavar="N", help="repair plan N (default: the declared set)"
    )
    p.add_argument("--strategy", help="repair strategy used to regenerate plans for --plan")
    _repair_search_options(p)
    p.add_argument(
        "--import", dest="imports", action="append", metavar="MODULE", help="import check"
    )
    p.add_argument("--test", metavar="CMD", help='test command, e.g. "pytest -q"')
    p.add_argument(
        "--with", dest="extra", action="append", default=[], metavar="REQ",
        help="extra requirement installed only in the verification environment",
    )  # fmt: skip
    p.add_argument("--timeout", type=float)
    p.add_argument("--memory-mb", type=int, help="address-space limit for tests (POSIX only)")
    p.add_argument("--backend", default="auto", choices=["auto", "pip", "uv"])
    p.add_argument("--allow-install", action="store_true", help="authorize creating environments")
    p.add_argument("--allow-tests", action="store_true", help="authorize running the test command")
    p.add_argument("--record", metavar="FILE", help="write the verification record (JSON)")

    p = sub.add_parser("matrix", help="test Python x dependency-version combinations")
    _common(p)
    p.add_argument("--python", default="", help="comma-separated versions, e.g. 3.11,3.12")
    p.add_argument(
        "--vary",
        action="append",
        default=[],
        metavar="SPEC",
        help='e.g. "numpy==1.26.4,2.2.0" or "numpy>=1,<2|numpy==2.2.0" (repeatable)',
    )
    p.add_argument("--strategy", default="full", choices=["full", "pairwise", "boundary"])
    p.add_argument("--import", dest="imports", action="append", metavar="MODULE")
    p.add_argument("--test", metavar="CMD", help='test command, e.g. "pytest -q"')
    p.add_argument("--with", dest="extra", action="append", default=[], metavar="REQ")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--max-envs", type=int, default=20, help="refuse to run more cells than this")
    p.add_argument("--timeout", type=float, default=300.0)
    p.add_argument("--memory-mb", type=int, help="address-space limit for tests (POSIX, --jobs 1)")
    p.add_argument("--no-cache", action="store_true", help="ignore cached cell results")
    p.add_argument("--backend", default="auto", choices=["auto", "pip", "uv"])
    p.add_argument("--allow-install", action="store_true", help="authorize creating environments")
    p.add_argument("--allow-tests", action="store_true", help="authorize running the test command")
    p.add_argument("--report", metavar="FILE", help="write the full JSON report")

    p = sub.add_parser("diff", help="compare dependency states (Git revisions)")
    _common(p)
    p.add_argument("old", help="Git revision to compare from")
    p.add_argument("new", nargs="?", help="Git revision to compare to (default: working tree)")
    p.add_argument(
        "--resolve", action="store_true", help="resolve declared requirements when no lock"
    )
    p.add_argument("--ci", action="store_true", help="apply [tool.isora.ci] failure policies")

    p = sub.add_parser("partition", help="partition incompatible requirements into environments")
    _common(p)
    p.add_argument("requirements", nargs="*", help="default: the project's declared requirements")
    p.add_argument("--exact", action="store_true", help="exhaustive optimal search (small inputs)")
    p.add_argument("--together", action="append", default=[], metavar="A,B", help="keep together")
    p.add_argument("--apart", action="append", default=[], metavar="A,B", help="keep apart")
    p.add_argument("--save", metavar="FILE", help="write an isora lockfile")

    p = sub.add_parser("isolate", help="create or reuse the isolated environments for requirements")
    _common(p)
    p.add_argument("requirements", nargs="*", help="default: the project's declared requirements")
    p.add_argument("--exact", action="store_true")
    p.add_argument("--together", action="append", default=[], metavar="A,B")
    p.add_argument("--apart", action="append", default=[], metavar="A,B")
    p.add_argument("--backend", default="auto", choices=["auto", "pip", "uv"])
    p.add_argument("--allow-install", action="store_true", help="authorize creating environments")

    p = sub.add_parser("run", help="run a command inside an isolated environment")
    _common(p)
    p.add_argument("--env", metavar="FINGERPRINT", help="environment fingerprint (prefix ok)")
    p.add_argument("--requirement", metavar="REQ", help="resolve REQ and use its environment")
    p.add_argument(
        "--allow-install", action="store_true", help="authorize creating the environment"
    )
    p.add_argument("cmd", nargs=argparse.REMAINDER, help="-- COMMAND [ARGS...]")

    p = sub.add_parser("env", help="list or remove cached environments")
    _common(p, offline=False)
    p.add_argument("action", choices=["list", "remove"])
    p.add_argument("fingerprint", nargs="?")

    p = sub.add_parser("cache", help="inspect or clean the Isora cache")
    _common(p, offline=False)
    p.add_argument("action", choices=["info", "clean"])
    p.add_argument(
        "--yes", action="store_true", help="confirm deletion (required when not interactive)"
    )

    p = sub.add_parser("doctor", help="diagnose project and environment problems")
    _common(p, offline=False)
    return parser


def _handlers() -> dict[str, Callable[[argparse.Namespace, Out], int]]:
    from . import commands

    return {
        "check": commands.check,
        "tree": commands.tree,
        "explain": commands.explain,
        "impact": commands.impact,
        "repair": commands.repair,
        "diff": commands.diff,
        "verify": commands.verify,
        "isolate": commands.isolate,
        "run": commands.run,
        "env": commands.env,
        "cache": commands.cache,
        "matrix": commands.matrix,
        "partition": commands.partition,
        "doctor": commands.doctor,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Returns the process exit status."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return EXIT_USAGE
    out = Out(getattr(args, "json", False), args.quiet, args.verbose)
    from ..exceptions import (
        ConfigError,
        IsoraError,
        LockfileError,
        PartitionError,
        RequirementError,
        ResolutionError,
    )

    err: Exception
    try:
        return _handlers()[args.command](args, out)
    except (ConfigError, RequirementError, LockfileError) as exc:
        code, err = EXIT_INPUT, exc
    except (ResolutionError, PartitionError) as exc:
        code, err = EXIT_UNRESOLVABLE, exc
    except IsoraError as exc:
        code, err = EXIT_ENVIRONMENT, exc
    except KeyboardInterrupt:
        return 130
    if out.verbose:
        import traceback

        traceback.print_exception(err)
    if out.json:
        print(json.dumps({"error": type(err).__name__, "message": str(err), "exit_code": code}))
    else:
        print(f"isora: error: {err}", file=sys.stderr)
        details = getattr(err, "details", "")
        if details and out.verbose:
            print(details, file=sys.stderr)
    return code
