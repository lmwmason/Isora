"""Format adapters: turn manifest/lock text into :class:`Manifest` values.

Adapters never touch the network and never execute project code. Syntax they
do not understand is reported in ``Manifest.diagnostics`` instead of being
silently dropped.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib import metadata as importlib_metadata
from typing import Any

from packaging.markers import Marker, default_environment
from packaging.requirements import InvalidRequirement, Requirement

from ..metadata import canonical_requirement, normalize_name, parse_requirement
from ..resolver.base import Resolution, ResolvedPackage

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

__all__ = [
    "Manifest",
    "poetry_constraint_to_pep440",
    "read_installed",
    "read_poetry_lock",
    "read_pyproject",
    "read_requirements",
    "read_uv_lock",
]

Reader = Callable[[str], "str | None"]


@dataclass
class Manifest:
    """What a project declares (and, for lockfiles, what it pins)."""

    source: str
    requirements: list[str] = field(default_factory=list)
    groups: dict[str, list[str]] = field(default_factory=dict)
    constraints: list[str] = field(default_factory=list)
    requires_python: str | None = None
    resolution: Resolution | None = None
    diagnostics: list[str] = field(default_factory=list)

    def all_requirements(self, groups: tuple[str, ...] = ()) -> list[str]:
        """Direct requirements plus the named groups, canonical and sorted."""
        out = list(self.requirements)
        for g in groups:
            if g not in self.groups:
                raise KeyError(g)
            out += self.groups[g]
        return sorted(set(out))


def _add(target: list[str], text: str, diag: list[str], where: str) -> None:
    try:
        target.append(canonical_requirement(text))
    except ValueError as exc:
        diag.append(f"{where}: skipped invalid requirement {text!r} ({exc})")


def poetry_constraint_to_pep440(spec: str) -> str | None:
    """Convert a Poetry version constraint to PEP 440, or ``None`` if unsupported (``||``)."""
    spec = spec.strip()
    if spec in ("", "*"):
        return ""
    if "||" in spec:
        return None
    parts = []
    for tok in [t.strip() for t in re.split(r"\s*,\s*|\s+(?=[<>=!^~])", spec) if t.strip()]:
        m = re.fullmatch(r"([\^~])\s*(\d+(?:\.\d+)*)(.*)", tok)
        if m:
            op, ver, rest = m.groups()
            nums = [int(x) for x in ver.split(".")]
            if op == "^":
                idx = next((i for i, n in enumerate(nums) if n), len(nums) - 1)
            else:
                idx = 0 if len(nums) == 1 else 1
            up = nums[: idx + 1]
            up[idx] += 1
            parts += [f">={ver}{rest}", f"<{'.'.join(map(str, up))}"]
        elif re.fullmatch(r"\d[\w.*+!-]*", tok):
            parts.append(f"=={tok}")
        else:
            parts.append(tok)
    return ",".join(parts)


def _poetry_deps(table: Mapping[str, Any], man: Manifest, target: list[str], where: str) -> None:
    for name, val in table.items():
        if name.lower() == "python":
            if isinstance(val, str) and man.requires_python is None:
                man.requires_python = poetry_constraint_to_pep440(val) or None
            continue
        spec, extras, marker = val, [], None
        if isinstance(val, Mapping):
            if any(k in val for k in ("git", "path", "url")):
                man.diagnostics.append(f"{where}: {name} uses a git/path/url source (unsupported)")
                continue
            spec = val.get("version", "*")
            extras = list(val.get("extras", []))
            marker = val.get("markers")
        elif isinstance(val, list):
            man.diagnostics.append(f"{where}: {name} has multiple constraints (unsupported)")
            continue
        pep = poetry_constraint_to_pep440(str(spec))
        if pep is None:
            man.diagnostics.append(f"{where}: {name} uses '||' constraint (unsupported)")
            continue
        text = name + (f"[{','.join(extras)}]" if extras else "") + pep
        if marker:
            text += f" ; {marker}"
        _add(target, text, man.diagnostics, where)


def read_pyproject(text: str, source: str = "pyproject.toml") -> Manifest:
    """Read declared dependencies from ``pyproject.toml`` text.

    Supports ``[project]``, PEP 735 ``[dependency-groups]``, ``[tool.uv]``
    ``dev-dependencies`` and the classic ``[tool.poetry]`` tables.
    """
    man = Manifest(source)
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        man.diagnostics.append(f"{source}: invalid TOML ({exc})")
        return man
    project = data.get("project", {})
    man.requires_python = project.get("requires-python")
    for dep in project.get("dependencies", []):
        _add(man.requirements, dep, man.diagnostics, f"{source} [project].dependencies")
    for extra, deps in project.get("optional-dependencies", {}).items():
        bucket = man.groups.setdefault(f"extra:{normalize_name(extra)}", [])
        for dep in deps:
            _add(bucket, dep, man.diagnostics, f"{source} optional-dependencies.{extra}")
    raw_groups = data.get("dependency-groups", {})

    def expand(name: str, seen: tuple[str, ...]) -> list[str]:
        out: list[str] = []
        for item in raw_groups.get(name, []):
            if isinstance(item, str):
                _add(out, item, man.diagnostics, f"{source} dependency-groups.{name}")
            elif isinstance(item, Mapping) and "include-group" in item:
                inc = normalize_name(str(item["include-group"]))
                if inc in seen:
                    man.diagnostics.append(f"{source}: circular include-group {inc!r}")
                else:
                    out += expand(inc, (*seen, inc))
            else:
                man.diagnostics.append(f"{source}: unsupported dependency-groups entry {item!r}")
        return out

    raw_groups = {normalize_name(k): v for k, v in raw_groups.items()}
    for name in raw_groups:
        man.groups[f"group:{name}"] = sorted(set(expand(name, (name,))))
    for dep in data.get("tool", {}).get("uv", {}).get("dev-dependencies", []):
        _add(man.groups.setdefault("group:dev", []), dep, man.diagnostics, f"{source} tool.uv")
    poetry = data.get("tool", {}).get("poetry")
    if poetry:
        _poetry_deps(poetry.get("dependencies", {}), man, man.requirements, f"{source} poetry")
        for gname, grp in poetry.get("group", {}).items():
            bucket = man.groups.setdefault(f"group:{normalize_name(gname)}", [])
            _poetry_deps(grp.get("dependencies", {}), man, bucket, f"{source} poetry group {gname}")
    man.requirements = sorted(set(man.requirements))
    return man


_OPTION_WITH_ARG = {"-i", "--index-url", "--extra-index-url", "-f", "--find-links"}
_IGNORED_FLAGS = {"--no-index", "--pre", "--prefer-binary", "--only-binary", "--no-binary"}


def read_requirements(
    path: str, reader: Reader, _seen: tuple[str, ...] = (), man: Manifest | None = None
) -> Manifest:
    """Read a requirements file, following ``-r`` and ``-c`` includes via ``reader``.

    Args:
        path: Path of the file (used for relative includes and messages).
        reader: Returns file text for a path or ``None`` if it does not exist.
    """
    man = man or Manifest(path)
    text = reader(path)
    if text is None:
        man.diagnostics.append(f"{path}: file not found")
        return man
    if path in _seen:
        man.diagnostics.append(f"{path}: circular include")
        return man
    base = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
    lines, buf = [], ""
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).rstrip()
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        lines.append((buf + line).strip())
        buf = ""
    for line in lines:
        if not line:
            continue
        line = re.sub(r"\s--hash[= ]\S+", "", line)
        head, _, rest = line.partition(" ")
        opt, eq, val = head.partition("=")
        if opt in ("-r", "--requirement", "-c", "--constraint"):
            target = (val if eq else rest.strip()) or ""
            inc = target if target.startswith("/") else base + target
            sub = Manifest(inc)
            read_requirements(inc, reader, (*_seen, path), sub)
            man.diagnostics += sub.diagnostics
            if opt in ("-r", "--requirement"):
                man.requirements += sub.requirements
                man.constraints += sub.constraints
            else:
                man.constraints += sub.requirements
        elif opt in _OPTION_WITH_ARG or opt in _IGNORED_FLAGS:
            man.diagnostics.append(
                f"{path}: option {opt} is not applied by Isora; use [tool.isora]"
            )
        elif line.startswith("-"):
            man.diagnostics.append(f"{path}: unsupported option {head!r}")
        else:
            try:
                req = Requirement(line)
            except InvalidRequirement:
                man.diagnostics.append(f"{path}: unsupported line {line!r}")
                continue
            if req.url:
                man.diagnostics.append(f"{path}: direct URL requirement {req.name} unsupported")
            else:
                man.requirements.append(canonical_requirement(req))
    man.requirements = sorted(set(man.requirements))
    man.constraints = sorted(set(man.constraints))
    return man


def _env() -> dict[str, str]:
    return {k: str(v) for k, v in default_environment().items()}


def _reachable(
    pkgs: dict[str, ResolvedPackage], roots: list[str], env: Mapping[str, str]
) -> dict[str, ResolvedPackage]:
    seen: set[str] = set()
    stack = [normalize_name(parse_requirement(r).name) for r in roots]
    while stack:
        n = stack.pop()
        if n in seen or n not in pkgs:
            continue
        seen.add(n)
        for text in pkgs[n].requires:
            req = parse_requirement(text)
            if req.marker is None or any(
                req.marker.evaluate({**env, "extra": e}) for e in ("", *pkgs[n].extras)
            ):
                stack.append(normalize_name(req.name))
    return {n: p for n, p in pkgs.items() if n in seen}


def _applies(markers: object, env: Mapping[str, str]) -> bool:
    """Whether a uv.lock entry's ``resolution-markers`` (a fork) holds in ``env``."""
    if not isinstance(markers, list) or not markers:
        return True
    return any(Marker(str(m)).evaluate({**env, "extra": ""}) for m in markers)


def read_uv_lock(
    text: str, source: str = "uv.lock", environment: Mapping[str, str] | None = None
) -> Manifest:
    """Read pins from ``uv.lock``. Dependency specifiers are only known for the root project.

    A forked lock lists one package several times, each with ``resolution-markers``. The entry
    whose markers hold in ``environment`` (default: the running interpreter) is used.
    """
    env = environment if environment is not None else _env()
    man = Manifest(source)
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        man.diagnostics.append(f"{source}: invalid TOML ({exc})")
        return man
    man.requires_python = data.get("requires-python")
    pkgs: dict[str, ResolvedPackage] = {}
    forked: set[str] = set()
    roots: list[str] = []
    for p in data.get("package", []):
        name = normalize_name(p["name"])
        src = p.get("source", {})
        if "virtual" in src or "editable" in src:
            for r in p.get("metadata", {}).get("requires-dist", []):
                spec = r.get("specifier", "")
                extras = f"[{','.join(r['extras'])}]" if r.get("extras") else ""
                mk = f" ; {r['marker']}" if r.get("marker") else ""
                _add(roots, f"{r['name']}{extras}{spec}{mk}", man.diagnostics, source)
            continue
        requires = []
        for d in p.get("dependencies", []):
            extras = f"[{','.join(d['extra'])}]" if d.get("extra") else ""
            mk = f" ; {d['marker']}" if d.get("marker") else ""
            requires.append(f"{d['name']}{extras}{mk}")
        if not _applies(p.get("resolution-markers"), env):
            continue
        if name in pkgs:
            forked.add(name)
        pkgs[name] = ResolvedPackage(name, str(p.get("version", "")), tuple(requires))
    man.requirements = sorted(set(roots))
    if forked:
        # shortcut: overlapping forks keep the last entry, upgrade if uv.lock ever nests them
        man.diagnostics.append(
            f"{source}: several entries of {', '.join(sorted(forked))} apply to this environment; "
            "only the last is used"
        )
    man.resolution = Resolution(
        tuple(man.requirements), tuple(_reachable(pkgs, roots, env).values()), dict(env)
    )
    man.diagnostics.append(f"{source}: lock records exact pins only; dependency ranges unknown")
    return man


def read_poetry_lock(
    text: str, roots: list[str] | None = None, source: str = "poetry.lock"
) -> Manifest:
    """Read pins from ``poetry.lock``; ``roots`` are the direct requirements from ``pyproject``."""
    man = Manifest(source)
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        man.diagnostics.append(f"{source}: invalid TOML ({exc})")
        return man
    pkgs: dict[str, ResolvedPackage] = {}
    for p in data.get("package", []):
        reqs: list[str] = []
        scratch = Manifest(source)
        _poetry_deps(p.get("dependencies", {}), scratch, reqs, f"{source} {p['name']}")
        man.diagnostics += scratch.diagnostics
        pkgs[normalize_name(p["name"])] = ResolvedPackage(
            normalize_name(p["name"]),
            str(p["version"]),
            tuple(reqs),
            requires_python=p.get("python-versions"),
        )
    rp = data.get("metadata", {}).get("python-versions")
    man.requires_python = (poetry_constraint_to_pep440(rp) or None) if rp else None
    declared = roots if roots is not None else sorted(pkgs)
    man.requirements = sorted(declared)
    kept = _reachable(pkgs, declared, _env()) if roots is not None else pkgs
    man.resolution = Resolution(tuple(man.requirements), tuple(kept.values()), _env())
    return man


def _simple_installed_metadata(
    dist: importlib_metadata.Distribution,
) -> tuple[str, str, tuple[str, ...], str | None] | None:
    if type(dist) is not importlib_metadata.PathDistribution:
        return None
    contents = dist.read_text("METADATA")
    if not contents:
        return None
    headers = contents.partition("\n\n")[0]
    if not headers.isascii() or "=?" in headers:
        return None
    fields: dict[str, str] = {}
    requirements = []
    for line in headers.rstrip("\n").split("\n"):
        header, separator, value = line.partition(":")
        if not separator or not header or not header.isprintable() or " " in header:
            # Folded or malformed headers use the standard metadata parser.
            return None
        value = value.lstrip(" \t")
        if value and not value.isprintable():
            return None
        key = header.lower()
        if key == "requires-dist":
            requirements.append(value)
        elif key in ("name", "version", "requires-python"):
            fields.setdefault(key, value)
    name, version = fields.get("name"), fields.get("version")
    if not name or version is None:
        return None
    if not requirements and dist.read_text("requires.txt"):
        return None
    return name, version, tuple(requirements), fields.get("requires-python")


def read_installed() -> Manifest:
    """Describe the packages installed in the *running* interpreter's environment."""
    man = Manifest("installed")
    pkgs: dict[str, ResolvedPackage] = {}
    for dist in importlib_metadata.distributions():
        simple = _simple_installed_metadata(dist)
        if simple is not None:
            name, version, requirements, python_constraint = simple
            key = normalize_name(name)
            if key not in pkgs:
                pkgs[key] = ResolvedPackage(key, version, requirements, python_constraint)
            continue
        metadata = dist.metadata
        if "Name" not in metadata or not (name := metadata["Name"]):
            man.diagnostics.append("installed: distribution without a name skipped")
            continue
        key = normalize_name(name)
        if key in pkgs:
            continue
        requires = metadata.get_all("Requires-Dist")
        if requires is None and (
            type(dist) is not importlib_metadata.PathDistribution or dist.read_text("requires.txt")
        ):
            # Legacy egg-info may store dependencies in requires.txt.
            requires = dist.requires
        requires_python = metadata.get_all("Requires-Python")
        pkgs[key] = ResolvedPackage(
            key, metadata["Version"], tuple(requires or ()), next(iter(requires_python or ()), None)
        )
    man.resolution = Resolution((), tuple(pkgs.values()), _env())
    return man
