"""Create a self-contained conflict demo project (stdlib only, no network).

Usage: python make_demo.py DIRECTORY
Builds tiny local wheels and a pyproject.toml whose requirements conflict.
Then run, from anywhere:  isora explain --project DIRECTORY
"""

from __future__ import annotations

import base64
import hashlib
import sys
import zipfile
from pathlib import Path


def wheel(out: Path, name: str, version: str, requires: tuple[str, ...] = ()) -> None:
    mod, dist = name.replace("-", "_"), f"{name.replace('-', '_')}-{version}"
    meta = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    meta += "".join(f"Requires-Dist: {r}\n" for r in requires)
    files = {
        f"{mod}/__init__.py": f"__version__ = {version!r}\n",
        f"{dist}.dist-info/METADATA": meta,
        f"{dist}.dist-info/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = []
    with zipfile.ZipFile(out / f"{dist}-py3-none-any.whl", "w") as zf:
        for fname, text in files.items():
            data = text.encode()
            zf.writestr(fname, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            record.append(f"{fname},sha256={digest},{len(data)}")
        record.append(f"{dist}.dist-info/RECORD,,")
        zf.writestr(f"{dist}.dist-info/RECORD", "\n".join(record) + "\n")


def main(target: str) -> None:
    root = Path(target).resolve()
    wheels = root / "wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    wheel(wheels, "base-lib", "1.0")
    wheel(wheels, "base-lib", "2.0")
    wheel(wheels, "old-app", "1.0", ("base-lib<2",))
    wheel(wheels, "old-app", "2.0", ("base-lib>=2",))
    wheel(wheels, "new-app", "1.0", ("base-lib>=2",))
    wheel(wheels, "neutral", "1.0", ("util",))
    wheel(wheels, "util", "1.0")
    (root / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0"\n'
        'dependencies = ["old-app<2", "new-app", "neutral"]\n\n'
        f"[tool.isora]\noffline = true\nfind-links = [{str(wheels)!r}]\n".replace("'", '"'),
        encoding="utf-8",
    )
    print(f"demo project written to {root}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
