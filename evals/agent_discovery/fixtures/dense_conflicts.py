"""Fixture for the `dense-conflicts` task: ten randomly generated conflicts (fixed seed).

Usage: python dense_conflicts.py DIRECTORY [--minimum]   (stdlib only; --minimum also needs pip)
Each gadget has three root packages (three versions each) that constrain one shared library
with random ranges, and it is kept only if pip cannot install its roots. Gadgets share no
package, so the minimum number of edits is the sum of per-gadget minima, which `--minimum`
finds by trying every subset of a gadget's roots with the specifier removed.
"""

import itertools
import random
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[3] / "examples" / "conflict-demo"))
from make_demo import wheel

GADGETS = 10
SEED = 20261211


def _range(rng: random.Random) -> str:
    kind = rng.choice(["<", ">=", "==", ""])
    return "" if not kind else f"{kind}{rng.randint(1, 3)}.0"


def build(root: Path) -> list[list[str]]:
    wheels = root / "wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    gadgets: list[list[str]] = []
    while len(gadgets) < GADGETS:
        i = len(gadgets) + 1
        for v in (1, 2, 3):
            wheel(wheels, f"lib-{i}", f"{v}.0")
        roots = [f"p{i}{c}" for c in "abc"]
        specs = [f"{r}{_range(rng)}" for r in roots]
        for r in roots:
            for v in (1, 2, 3):
                wheel(wheels, r, f"{v}.0", (f"lib-{i}{_range(rng)}",))
        if pip_ok(wheels, specs):  # feasible: discard and regenerate this index
            for f in wheels.glob(f"*-{i}*"):
                f.unlink()
            for r in roots:
                for f in wheels.glob(f"{r}-*"):
                    f.unlink()
            continue
        gadgets.append(specs)
    deps = [s for g in gadgets for s in g]
    listing = ", ".join(f'"{d}"' for d in deps)
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "dense"\nversion = "0"\ndependencies = [{listing}]\n\n'
        f'[tool.isora]\noffline = true\nfind-links = ["{wheels}"]\n',
        encoding="utf-8",
    )
    return gadgets


def pip_ok(wheels: Path, reqs: list[str]) -> bool:
    cmd = [sys.executable, "-m", "pip", "--isolated", "install", "--dry-run", "--ignore-installed"]
    cmd += ["--no-index", "--find-links", str(wheels), "-q", *reqs]
    return subprocess.run(cmd, capture_output=True).returncode == 0


def minimum(wheels: Path, gadgets: list[list[str]]) -> int:
    total = 0
    for specs in gadgets:
        bare = [s.split("<")[0].split(">")[0].split("=")[0] for s in specs]
        for k in range(len(specs) + 1):
            if any(
                pip_ok(wheels, [bare[j] if j in c else s for j, s in enumerate(specs)])
                for c in itertools.combinations(range(len(specs)), k)
            ):
                total += k
                break
    return total


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    target = Path(sys.argv[1]).resolve()
    result = build(target)
    print(f"dense conflict project written to {target}")
    if "--minimum" in sys.argv:
        print("minimum edits:", minimum(target / "wheels", result))
