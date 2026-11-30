"""Locate a usable pip for a target interpreter."""

from __future__ import annotations

import functools
import glob
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence

from ..exceptions import ResolutionError

__all__ = ["pip_base_command"]

_RUNPY = (
    "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));"
    "runpy.run_module('pip',run_name='__main__',alter_sys=True)"
)


def _works(cmd: Sequence[str]) -> bool:
    try:
        out = subprocess.run([*cmd, "--version"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0


def _bootstrap(python: str) -> tuple[str, ...] | None:
    """Install pip privately into the Isora cache using the interpreter's own ensurepip."""
    from ..paths import cache_dir

    root = (
        cache_dir() / "pip-bootstrap" / os.path.basename(os.path.dirname(os.path.dirname(python)))
    )
    found = glob.glob(str(root / "**" / "site-packages" / "pip"), recursive=True)
    if not found:
        try:
            subprocess.run(
                [python, "-m", "ensurepip", "--root", str(root), "--default-pip"],
                capture_output=True,
                timeout=300,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        found = glob.glob(str(root / "**" / "site-packages" / "pip"), recursive=True)
    if not found:
        return None
    return (python, "-c", _RUNPY, os.path.dirname(found[0]))


@functools.lru_cache(maxsize=32)
def pip_base_command(python: str | None = None) -> tuple[str, ...]:
    """Return the command prefix that runs pip for ``python`` (default: this interpreter).

    If the target interpreter has no pip (for example inside ``uvx`` or ``pipx``
    environments), pip found elsewhere on the machine is run with
    ``--python <target>`` (needs pip >= 22.3). As a last resort pip is installed
    privately into Isora's cache with the interpreter's own ``ensurepip``.

    Raises:
        ResolutionError: If no pip can be found or bootstrapped.
    """
    target = python or sys.executable
    if _works([target, "-I", "-m", "pip"]):
        return (target, "-m", "pip")
    candidates: list[tuple[str, ...]] = []
    if os.path.realpath(sys.executable) != os.path.realpath(target):
        candidates.append((sys.executable, "-m", "pip"))
    for name in ("pip3", "pip"):
        exe = shutil.which(name)
        if exe:
            candidates.append((exe,))
    for py in ("/usr/bin/python3", "/usr/local/bin/python3", shutil.which("python3")):
        if py and os.path.realpath(py) != os.path.realpath(target):
            candidates.append((py, "-m", "pip"))
    for cand in dict.fromkeys(candidates):
        if _works(cand):
            return (*cand, "--python", target)
    boot = _bootstrap(target)
    if boot is not None and _works([boot[0], "-c", _RUNPY, boot[3]]):
        return boot
    raise ResolutionError(
        "pip is not available for this interpreter and could not be bootstrapped; "
        "install pip (python -m ensurepip) or run isora from an environment that has it"
    )
