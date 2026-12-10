"""Build an opt-in Linux wheel with the native Isora launcher."""

from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    """Use the compiled launcher when ISORA_NATIVE_WHEEL=1."""

    _target: TemporaryDirectory[str] | None = None
    _entry_point: str | None = None

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if os.environ.get("ISORA_NATIVE_WHEEL") != "1":
            return
        if version != "standard" or platform.system() != "Linux" or platform.machine() != "x86_64":
            raise RuntimeError("native wheels require a standard Linux x86-64 wheel build")

        manifest = Path(self.root) / "benchmarks/competitive/native_installed_check/Cargo.toml"
        target = TemporaryDirectory(prefix="isora-native-wheel-")
        try:
            subprocess.run(
                [
                    "cargo",
                    "build",
                    "--release",
                    "--locked",
                    "--manifest-path",
                    str(manifest),
                    "--target-dir",
                    target.name,
                ],
                check=True,
                cwd=self.root,
            )
            launcher = Path(target.name) / "release/isora-native-check-bench"
            if not launcher.is_file():
                raise RuntimeError(f"Cargo did not produce the native launcher: {launcher}")
            build_data["shared_scripts"][str(launcher)] = "isora"
            build_data["tag"] = "py3-none-linux_x86_64"
            build_data["pure_python"] = False
            self._entry_point = self.metadata.core.scripts.pop("isora")
            self._target = target
        except BaseException:
            target.cleanup()
            raise

    def finalize(self, version: str, build_data: dict[str, Any], artifact_path: str) -> None:
        if self._entry_point is not None:
            self.metadata.core.scripts["isora"] = self._entry_point
            self._entry_point = None
        if self._target is not None:
            self._target.cleanup()
            self._target = None
