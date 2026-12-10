"""Build tiny pure-Python wheels so pip can be exercised offline."""

from __future__ import annotations

import base64
import hashlib
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path


def build_wheel(
    out: Path,
    name: str,
    version: str,
    requires: Sequence[str] = (),
    module: str | None = None,
    body: str = "",
    requires_python: str | None = None,
    *,
    tag: str = "py3-none-any",
    build: str | None = None,
    purelib: bool = True,
) -> Path:
    """Write ``name-version-py3-none-any.whl`` into ``out`` and return its path."""
    module = module or name.replace("-", "_")
    dist = f"{name.replace('-', '_')}-{version}"
    meta = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    if requires_python:
        meta += f"Requires-Python: {requires_python}\n"
    meta += "".join(f"Requires-Dist: {r}\n" for r in requires)
    extras = sorted(
        {
            part.split('"')[1]
            for r in requires
            if "extra ==" in r
            for part in [r.split("extra ==", 1)[1].strip()]
        }
    )
    meta += "".join(f"Provides-Extra: {e}\n" for e in extras)
    files: Mapping[str, str] = {
        f"{module}/__init__.py": f"__version__ = {version!r}\n{body}",
        f"{dist}.dist-info/METADATA": meta,
        f"{dist}.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: isora-tests\n"
        f"Root-Is-Purelib: {str(purelib).lower()}\nTag: {tag}\n",
        f"{dist}.dist-info/top_level.txt": module + "\n",
    }
    record = []
    filename = f"{dist}-{build}-{tag}.whl" if build else f"{dist}-{tag}.whl"
    path = out / filename
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for fname, text in files.items():
            data = text.encode()
            zf.writestr(fname, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            record.append(f"{fname},sha256={digest},{len(data)}")
        record.append(f"{dist}.dist-info/RECORD,,")
        zf.writestr(f"{dist}.dist-info/RECORD", "\n".join(record) + "\n")
    return path
