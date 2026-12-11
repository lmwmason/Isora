"""Fixture for the `layered-conflicts` task: five conflicts, one of which interacts with another.

Usage: python layered_conflicts.py DIRECTORY   (stdlib only, no network)
Four independent gadgets (`ga<2` against `gb`, which need different majors of a shared library)
plus one interacting gadget: `svc-a<3` conflicts with `svc-b>=2` over `core`, and the newest
`svc-b` also needs `codec>=2`, which `svc-c` forbids. The minimal repair edits five requirements.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[3] / "examples" / "conflict-demo"))
from make_demo import wheel  # noqa: E402


def main(target: str) -> None:
    root = Path(target).resolve()
    wheels = root / "wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    deps = []
    for i in range(1, 5):
        wheel(wheels, f"shared-{i}", "1.0")
        wheel(wheels, f"shared-{i}", "2.0")
        wheel(wheels, f"ga-{i}", "1.0", (f"shared-{i}<2",))
        wheel(wheels, f"ga-{i}", "2.0", (f"shared-{i}>=2",))
        wheel(wheels, f"gb-{i}", "1.0", (f"shared-{i}>=2",))
        deps += [f"ga-{i}<2", f"gb-{i}"]
    for v in ("1.0", "2.0", "3.0"):
        wheel(wheels, "core", v)
    for v in ("1.0", "2.0"):
        wheel(wheels, "codec", v)
    wheel(wheels, "svc-a", "1.0", ("core<2",))
    wheel(wheels, "svc-a", "2.0", ("core>=2,<3",))
    wheel(wheels, "svc-a", "3.0", ("core>=3",))
    wheel(wheels, "svc-b", "1.0", ("core<2",))
    wheel(wheels, "svc-b", "2.0", ("core>=3",))
    wheel(wheels, "svc-b", "3.0", ("core>=3", "codec>=2"))
    wheel(wheels, "svc-c", "1.0", ("codec<2",))
    deps += ["svc-a<3", "svc-b>=2", "svc-c"]
    listing = ", ".join(f'"{d}"' for d in deps)
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "layered"\nversion = "0"\ndependencies = [{listing}]\n\n'
        f'[tool.isora]\noffline = true\nfind-links = ["{wheels}"]\n',
        encoding="utf-8",
    )
    print(f"layered conflict project written to {root}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
