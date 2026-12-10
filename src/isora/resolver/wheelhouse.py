"""Resolve directly from a directory of compatible Python wheels."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from functools import lru_cache, partial
from hashlib import sha256
from io import BytesIO
from json import loads
from os import fstat, scandir
from os import read as read_fd
from os.path import basename
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, BinaryIO, NamedTuple, TypeVar
from zipfile import BadZipFile, ZipFile

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.tags import Tag, parse_tag, sys_tags
from packaging.utils import parse_wheel_filename
from packaging.version import Version

from ..exceptions import ResolutionError
from ..metadata import normalize_name, parse_requirement
from .base import Resolution, ResolvedPackage
from .index import IndexResolver
from .wheelarchive import metadata_files

if TYPE_CHECKING:
    from multiprocessing.context import BaseContext

__all__ = ["WheelhouseResolver"]

_MAX_METADATA = 256 * 1024
_IN_MEMORY_WHEEL = 1024 * 1024
_READ_FLAGS = os.O_RDONLY | getattr(os, "O_BINARY", 0)
_UNIVERSAL_TAG = Tag("py3", "none", "any")
_UNIVERSAL_TAGS = frozenset({_UNIVERSAL_TAG})
_COMMON_FILENAME = re.compile(
    r"([a-z0-9]+(?:_[a-z0-9]+)*)-([0-9]+(?:\.[0-9]+)*)-"
    r"([a-z0-9_]+-[a-z0-9_]+-[a-z0-9_]+)\.whl"
)
_Artifact = tuple[str, Version, "_Wheel"]
_ScanInput = TypeVar("_ScanInput")


class _Wheel(NamedTuple):
    filename: str
    version: str
    requirements: tuple[str, ...]
    requires_python: str | None
    provided_extras: frozenset[str]
    digest: str


class _Candidate(NamedTuple):
    path: str
    filename: str
    name: str
    version: Version
    tags: frozenset[Tag] | None
    tag_rank: int | None
    build: tuple[()] | tuple[int, str]


@lru_cache(maxsize=1)
def _tag_order() -> dict[Tag, int]:
    return {tag: rank for rank, tag in enumerate(sys_tags())}


@lru_cache(maxsize=32)
def _layout_tags(headers: tuple[str, ...]) -> frozenset[Tag]:
    return frozenset(tag for header in headers for tag in parse_tag(header))


@lru_cache(maxsize=256)
def _version(text: str) -> Version:
    return Version(text)


def _preference(wheel: _Candidate) -> tuple[int, tuple[()] | tuple[int, str]]:
    rank = wheel.tag_rank if wheel.tag_rank is not None else _tag_order()[_UNIVERSAL_TAG]
    return -rank, wheel.build


def _headers(contents: bytes) -> dict[bytes, list[str]]:
    """Read folded wheel headers without parsing the description as an email body."""
    fields: dict[bytes, list[str]] = {}
    name = b""
    for line in contents.splitlines():
        if not line:
            break
        if line.startswith((b" ", b"\t")):
            if not name:
                raise ValueError("unexpected metadata continuation")
            fields[name][-1] += " " + line.lstrip().decode("utf-8")
            continue
        name, delimiter, value = line.partition(b":")
        if not delimiter or not name:
            raise ValueError("invalid metadata header")
        name = name.lower()
        fields.setdefault(name, []).append(value.lstrip().decode("utf-8"))
    return fields


def _field(fields: dict[bytes, list[str]], key: bytes) -> str | None:
    values = fields.get(key)
    if not values:
        return None
    if len(values) != 1:
        raise ValueError(f"duplicate metadata field: {key.decode('ascii')}")
    return values[0]


def _read_layout(contents: bytes) -> tuple[str, str, tuple[str, ...]]:
    fields = _headers(contents)
    return (
        (_field(fields, b"wheel-version") or "").split(".", 1)[0],
        (_field(fields, b"root-is-purelib") or "").lower(),
        tuple(fields.get(b"tag", ())),
    )


_cached_layout = lru_cache(maxsize=32)(_read_layout)


def _wheel_headers(stream: BinaryIO, filename: str) -> tuple[bytes, bytes]:
    with ZipFile(stream) as wheel:
        members = [
            info
            for info in wheel.infolist()
            if info.filename.count("/") == 1 and info.filename.endswith(".dist-info/METADATA")
        ]
        if len(members) != 1 or members[0].file_size > _MAX_METADATA:
            raise ResolutionError(f"wheel must have one bounded METADATA file: {filename}")
        dist_info = members[0].filename.rsplit("/", 1)[0]
        wheel_info = wheel.getinfo(f"{dist_info}/WHEEL")
        if wheel_info.file_size > _MAX_METADATA:
            raise ResolutionError(f"invalid WHEEL metadata size: {filename}")
        wheel.getinfo(f"{dist_info}/RECORD")
        return wheel.read(members[0]), wheel.read(wheel_info)


def _read_small_wheel(fd: int, size: int, filename: str) -> bytes:
    contents = read_fd(fd, size + 1)
    if 0 < len(contents) < size:
        chunks = [contents]
        count = len(contents)
        while count < size:
            chunk = read_fd(fd, size + 1 - count)
            if not chunk:
                break
            chunks.append(chunk)
            count += len(chunk)
        contents = b"".join(chunks)
    if len(contents) != size:
        raise ResolutionError(f"wheel changed while being read: {filename}")
    return contents


def _candidate(path: str) -> _Candidate | None:
    filename = basename(path)
    build: tuple[()] | tuple[int, str]
    try:
        match = _COMMON_FILENAME.fullmatch(filename)
        if match:
            dist, release, tag = match.groups()
            if tag == "py3-none-any":
                return _Candidate(
                    path, filename, dist.replace("_", "-"), _version(release), None, None, ()
                )
            name, version, build, tags = (
                dist.replace("_", "-"),
                _version(release),
                (),
                _layout_tags((tag,)),
            )
        else:
            name, version, build, tags = parse_wheel_filename(filename)
    except ValueError as exc:
        raise ResolutionError(f"invalid wheel filename: {filename}") from exc
    universal = tags == _UNIVERSAL_TAGS
    tag_rank = None
    if not universal:
        order = _tag_order()
        tag_rank = min((order[tag] for tag in tags if tag in order), default=None)
        if tag_rank is None:
            return None
    if version.is_prerelease:
        raise ResolutionError(f"unsupported prerelease wheel: {filename}")
    return _Candidate(path, filename, name, version, None if universal else tags, tag_rank, build)


def _read_wheel(candidate: _Candidate, python_version: str) -> _Wheel | None:
    filename = candidate.filename
    try:
        fd = os.open(candidate.path, _READ_FLAGS)
        try:
            snapshot = fstat(fd)
            contents = None
            if snapshot.st_size <= _IN_MEMORY_WHEEL:
                contents = _read_small_wheel(fd, snapshot.st_size, filename)
                headers = metadata_files(contents, _MAX_METADATA)
                raw_metadata, raw_layout = (
                    headers if headers is not None else _wheel_headers(BytesIO(contents), filename)
                )
            else:
                with os.fdopen(fd, "rb", closefd=False) as stream:
                    raw_metadata, raw_layout = _wheel_headers(stream, filename)
            metadata = _headers(raw_metadata)
            # WHEEL headers are often identical across releases. The archive
            # reader still checks the bytes of each individual member.
            major, pure, tag_headers = (
                _cached_layout(raw_layout) if len(raw_layout) <= 1024 else _read_layout(raw_layout)
            )
            tags_match = (
                tag_headers == ("py3-none-any",)
                if candidate.tags is None
                else candidate.tags == _layout_tags(tag_headers)
            )
            if (
                major != "1"
                or pure not in ("true", "false")
                or (candidate.tags is None and pure != "true")
                or not tags_match
            ):
                raise ResolutionError(f"unsupported WHEEL metadata: {filename}")
            raw_version = _field(metadata, b"version") or ""
            raw_name = _field(metadata, b"name") or ""
            if (raw_name != candidate.name and normalize_name(raw_name) != candidate.name) or (
                _version(raw_version) != candidate.version
            ):
                raise ResolutionError(f"wheel filename and metadata disagree: {filename}")
            requires_python = _field(metadata, b"requires-python")
            if requires_python and not SpecifierSet(requires_python).contains(
                python_version, prereleases=True
            ):
                return None
            requirements = tuple(metadata.get(b"requires-dist", ()))
            provided_extras = frozenset(
                normalize_name(extra.strip()) for extra in metadata.get(b"provides-extra", ())
            )
            if contents is None:
                os.lseek(fd, 0, os.SEEK_SET)
                digest = sha256()
                for chunk in iter(lambda: read_fd(fd, 128 * 1024), b""):
                    digest.update(chunk)
            else:
                digest = sha256(contents)
            latest = fstat(fd)
            if (snapshot.st_size, snapshot.st_mtime_ns, snapshot.st_ctime_ns) != (
                latest.st_size,
                latest.st_mtime_ns,
                latest.st_ctime_ns,
            ):
                raise ResolutionError(f"wheel changed while being read: {filename}")
        finally:
            os.close(fd)
        return _Wheel(
            filename,
            raw_version,
            requirements,
            requires_python,
            provided_extras,
            digest.hexdigest(),
        )
    except (
        BadZipFile,
        KeyError,
        OSError,
        ValueError,
        RuntimeError,
    ) as exc:
        raise ResolutionError(f"cannot read wheel {filename}: {exc}") from exc


def _native_scan(directory: Path, python_version: str) -> list[_Artifact | None] | None:
    """Read universal wheels with the optional ISORA_WHEELSCAN program, or return None.

    The program rejects every wheel outside the ordinary shape, so any failure
    here means the caller repeats the scan with the general reader.
    """
    program = os.environ.get("ISORA_WHEELSCAN")
    if not program:
        return None
    try:
        done = subprocess.run([program, str(directory)], capture_output=True, check=True)
        rows = loads(done.stdout)
        specifiers: dict[str, bool] = {}
        artifacts: list[_Artifact | None] = []
        for filename, release, requires, requires_python, extras, digest in rows:
            version = _version(release)
            if version.is_prerelease:
                return None
            if requires_python:
                allowed = specifiers.get(requires_python)
                if allowed is None:
                    allowed = specifiers[requires_python] = SpecifierSet(requires_python).contains(
                        python_version, prereleases=True
                    )
                if not allowed:
                    artifacts.append(None)
                    continue
            wheel = _Wheel(
                filename,
                release,
                tuple(requires),
                requires_python,
                frozenset(normalize_name(extra.strip()) for extra in extras),
                digest,
            )
            name = filename[: -len("-py3-none-any.whl")].rsplit("-", 1)[0].replace("_", "-")
            artifacts.append((name, version, wheel))
        return artifacts
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _read_path(path: str, python_version: str) -> _Artifact | None:
    candidate = _candidate(path)
    if candidate is None:
        return None
    wheel = _read_wheel(candidate, python_version)
    return (candidate.name, candidate.version, wheel) if wheel is not None else None


def _read_release(candidates: list[_Candidate], python_version: str) -> _Artifact | None:
    if len(candidates) == 1:
        candidate = candidates[0]
        wheel = _read_wheel(candidate, python_version)
        return (candidate.name, candidate.version, wheel) if wheel is not None else None

    selected = None
    for candidate in sorted(candidates, key=_preference, reverse=True):
        preference = _preference(candidate)
        if selected is not None and preference < selected[0]:
            break
        wheel = _read_wheel(candidate, python_version)
        if wheel is None:
            continue
        if selected is not None:
            raise ResolutionError(f"ambiguous wheel for {candidate.name}=={wheel.version}")
        selected = preference, (candidate.name, candidate.version, wheel)
    return selected[1] if selected is not None else None


def _scan(
    inputs: Sequence[_ScanInput],
    reader: Callable[[_ScanInput], _Artifact | None],
    workers: int,
    context: BaseContext | None,
) -> Iterator[_Artifact | None]:
    if workers <= 1 or len(inputs) <= 1:
        yield from map(reader, inputs)
        return

    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    with ProcessPoolExecutor(
        max_workers=min(workers, len(inputs)), mp_context=context or get_context("spawn")
    ) as pool:
        yield from pool.map(reader, inputs, chunksize=32)


class WheelhouseResolver:
    """Snapshot a local directory and resolve its wheel metadata in-process.

    Supports stable wheels compatible with the running interpreter, version
    specifiers, markers, and declared extras. Compatible artifacts of the same
    release are ordered by interpreter tag and build tag. Direct URLs require
    a different backend. Only wheels in the given directory are candidates.

    Set ``workers`` above one to read and hash separate archives in worker
    processes. Parallel scans use the spawn context unless the caller passes
    an explicit ``mp_context``.
    """

    def __init__(
        self,
        directory: str | Path,
        *,
        constraints: Sequence[str] = (),
        workers: int = 1,
        mp_context: BaseContext | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        if workers < 1:
            raise ValueError("wheelhouse workers must be positive")
        self.directory = Path(directory).resolve()
        env = {key: str(value) for key, value in default_environment().items()}
        if environment is not None:
            env.update(environment)
        constraint_env = {**env, "extra": ""}
        active_constraints = []
        for text in constraints:
            constraint = parse_requirement(text)
            if constraint.marker is not None and not constraint.marker.evaluate(constraint_env):
                continue
            if constraint.url or constraint.extras:
                raise ResolutionError(f"unsupported wheelhouse constraint: {text}")
            active_constraints.append(f"{constraint.name}{constraint.specifier}")
        self._wheels: dict[tuple[str, str], _Wheel] = {}
        index: dict[str, dict[str, tuple[str, ...]]] = {}
        parsed: dict[str, Requirement] = {}
        provided: dict[tuple[str, str], frozenset[str]] = {}
        wheels = []
        try:
            with scandir(self.directory) as entries:
                for entry in entries:
                    if entry.name.endswith(".whl"):
                        wheels.append(entry.path)
                    elif entry.is_file():
                        raise ResolutionError(f"wheelhouse contains a non-wheel file: {entry.name}")
        except OSError as exc:
            raise ResolutionError(f"cannot list wheelhouse {directory!s}: {exc}") from exc
        wheels.sort()
        if environment is not None:
            # shortcut: another target environment has no wheel tags to rank, so only
            # universal wheels are candidates; upgrade when tag sets are supplied per target
            wheels = [path for path in wheels if (c := _candidate(path)) and c.tags is None]

        python_version = env["python_full_version"]
        if all(
            (filename := basename(path)).endswith("-py3-none-any.whl") and filename.count("-") == 4
            for path in wheels
        ):
            native = _native_scan(self.directory, python_version) if workers == 1 else None
            if native is not None:
                artifacts: Iterable[_Artifact | None] = native
            else:
                read_path = partial(_read_path, python_version=python_version)
                artifacts = _scan(wheels, read_path, workers, mp_context)
        else:
            releases: dict[tuple[str, Version], list[_Candidate]] = {}
            for path in wheels:
                candidate = _candidate(path)
                if candidate is not None:
                    releases.setdefault((candidate.name, candidate.version), []).append(candidate)
            read_release = partial(_read_release, python_version=python_version)
            artifacts = _scan(list(releases.values()), read_release, workers, mp_context)

        seen: set[tuple[str, Version]] = set()
        stable_versions: dict[str, Version] = {}
        for artifact in artifacts:
            if artifact is None:
                continue
            name, version, wheel = artifact
            key = name, version
            if key in seen:
                raise ResolutionError(f"ambiguous wheel for {name}=={wheel.version}")
            seen.add(key)
            stable_versions[wheel.version] = version
            for text in wheel.requirements:
                req = parsed.get(text)
                if req is None:
                    req = parsed[text] = parse_requirement(text)
            if wheel.provided_extras:
                provided[name, wheel.version] = wheel.provided_extras
            self._wheels[name, wheel.version] = wheel
            index.setdefault(name, {})[wheel.version] = wheel.requirements
        self._index = IndexResolver(
            index,
            env,
            constraints=active_constraints,
            _parsed_requirements=parsed,
            _provided_extras=provided,
            _stable_versions=stable_versions,
            _package_factory=self._make_package,
        )
        self._lock = Lock()
        self._resolve_snapshot = lru_cache(maxsize=32)(self._index.resolve)

    def versions(self, name: str) -> list[str]:
        """Return the available versions for the running interpreter."""
        return self._index.versions(name)

    def _make_package(
        self, name: str, version: str, extras: tuple[str, ...], requested: bool
    ) -> ResolvedPackage:
        wheel = self._wheels[name, version]
        return ResolvedPackage(
            name,
            version,
            wheel.requirements,
            wheel.requires_python,
            extras,
            requested,
            (f"sha256:{wheel.digest}",),
            wheel.filename,
        )

    def resolve(self, requirements: Sequence[str]) -> Resolution:
        """Resolve from the snapshot and attach artifact identities and hashes."""
        with self._lock:
            result = self._resolve_snapshot(tuple(requirements))
        # Expose an independent marker map while sharing immutable package data.
        return replace(result, marker_environment=dict(result.marker_environment))
