"""Requirement parsing, name normalization and interpreter information."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from .exceptions import IsoraError, RequirementError

__all__ = [
    "InterpreterInfo",
    "canonical_requirement",
    "import_names",
    "interpreter_info",
    "normalize_name",
    "parse_requirement",
]


def normalize_name(name: str) -> str:
    """Return the PEP 503 normalized form of a distribution name."""
    return str(canonicalize_name(name))


def parse_requirement(text: str) -> Requirement:
    """Parse a PEP 508 requirement string.

    Raises:
        RequirementError: If ``text`` is not a valid requirement.
    """
    try:
        return Requirement(text.strip())
    except InvalidRequirement as exc:
        raise RequirementError(f"invalid requirement {text!r}: {exc}") from exc


def canonical_requirement(req: Requirement | str) -> str:
    """Return a deterministic spelling of a requirement.

    The name is normalized, extras and specifiers are sorted and whitespace is
    removed, so equal requirements always compare equal as strings.
    """
    if isinstance(req, str):
        req = parse_requirement(req)
    out = normalize_name(req.name)
    if req.extras:
        out += "[" + ",".join(sorted(normalize_name(e) for e in req.extras)) + "]"
    if req.url:
        out += f" @ {req.url}"
    else:
        out += ",".join(sorted(str(s) for s in req.specifier))
    if req.marker is not None:
        out += f" ; {req.marker}"
    return out


@dataclass(frozen=True)
class InterpreterInfo:
    """Facts about the interpreter that environments are built for."""

    executable: str
    version: str
    implementation: str
    system: str
    machine: str
    platform_tag: str

    @property
    def short_version(self) -> str:
        """``major.minor`` of the interpreter."""
        return ".".join(self.version.split(".")[:2])


_PROBE = (
    "import json,platform,sys,sysconfig;"
    "print(json.dumps({'version':platform.python_version(),"
    "'implementation':sys.implementation.name,'system':platform.system(),"
    "'machine':platform.machine(),'platform_tag':sysconfig.get_platform()}))"
)


@lru_cache(maxsize=16)
def interpreter_info(python: str | None = None) -> InterpreterInfo:
    """Describe ``python`` (default: the running interpreter)."""
    exe = python or sys.executable
    try:
        out = subprocess.run(
            [exe, "-I", "-c", _PROBE], capture_output=True, text=True, check=True, timeout=30
        ).stdout
        data = json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise IsoraError(f"cannot run interpreter {exe!r}: {exc}") from exc
    return InterpreterInfo(executable=exe, **data)


def import_names(distribution: str) -> list[str]:
    """Return importable top-level names provided by an installed distribution.

    Distribution names and import names are different namespaces
    (``pyyaml`` provides ``yaml``). This inspects the *current* interpreter's
    installed metadata.
    """
    from importlib import metadata

    dist = metadata.distribution(distribution)
    top = dist.read_text("top_level.txt")
    if top:
        return sorted(line.strip() for line in top.splitlines() if line.strip())
    names: set[str] = set()
    for f in dist.files or ():
        first = f.parts[0]
        if first.endswith((".dist-info", ".egg-info", ".data")) or first == "__pycache__":
            continue
        if len(f.parts) == 1:
            if first.endswith(".py"):
                names.add(first[:-3])
        elif first.isidentifier():
            names.add(first)
    return sorted(names)
