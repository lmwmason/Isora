"""Optional ``[tool.isora]`` configuration with strict validation."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any

from .exceptions import ConfigError

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

__all__ = ["CIConfig", "Config", "VerifyConfig", "load_config", "parse_config"]


@dataclass(frozen=True)
class VerifyConfig:
    """``[tool.isora.verify]``."""

    command: tuple[str, ...] = ()
    timeout: float = 300.0
    imports: tuple[str, ...] = ()


@dataclass(frozen=True)
class CIConfig:
    """``[tool.isora.ci]`` failure policies (all off unless enabled)."""

    fail_on_conflicts: bool = True
    fail_on_protected_change: bool = False
    fail_on_python_incompatible: bool = False
    fail_on_new_conflicts: bool = True


@dataclass(frozen=True)
class Config:
    """Effective configuration. Precedence: CLI flag > ``[tool.isora]`` > built-in default."""

    strategy: str = "minimal-change"
    protected: tuple[str, ...] = ()
    offline: bool = False
    index_url: str | None = None
    extra_index_urls: tuple[str, ...] = ()
    find_links: tuple[str, ...] = ()
    verify: VerifyConfig = field(default_factory=VerifyConfig)
    ci: CIConfig = field(default_factory=CIConfig)


def _strs(val: Any, key: str) -> tuple[str, ...]:
    if not isinstance(val, list) or not all(isinstance(v, str) for v in val):
        raise ConfigError(f"[tool.isora] {key} must be a list of strings")
    return tuple(val)


def _only(table: dict[str, Any], allowed: set[str], where: str) -> None:
    extra = set(table) - allowed
    if extra:
        raise ConfigError(f"unknown key(s) in {where}: {sorted(extra)}")


def parse_config(table: dict[str, Any]) -> Config:
    """Validate a ``[tool.isora]`` table.

    Raises:
        ConfigError: On unknown keys or wrongly typed values.
    """
    from .repair.engine import STRATEGIES

    _only(
        table,
        {
            "strategy",
            "protected",
            "offline",
            "index-url",
            "extra-index-url",
            "find-links",
            "verify",
            "ci",
        },
        "[tool.isora]",
    )
    strategy = table.get("strategy", "minimal-change")
    if strategy not in STRATEGIES:
        raise ConfigError(f"strategy must be one of {sorted(STRATEGIES)}, got {strategy!r}")
    v = dict(table.get("verify", {}))
    _only(v, {"command", "timeout", "imports"}, "[tool.isora.verify]")
    c = dict(table.get("ci", {}))
    _only(
        c,
        {
            "fail-on-conflicts",
            "fail-on-protected-change",
            "fail-on-python-incompatible",
            "fail-on-new-conflicts",
        },
        "[tool.isora.ci]",
    )
    for key, val in c.items():
        if not isinstance(val, bool):
            raise ConfigError(f"[tool.isora.ci] {key} must be true or false")
    timeout = v.get("timeout", 300)
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise ConfigError("[tool.isora.verify] timeout must be a positive number")
    if not isinstance(table.get("offline", False), bool):
        raise ConfigError("[tool.isora] offline must be true or false")
    return Config(
        strategy=strategy,
        protected=_strs(table.get("protected", []), "protected"),
        offline=table.get("offline", False),
        index_url=table.get("index-url"),
        extra_index_urls=_strs(table.get("extra-index-url", []), "extra-index-url"),
        find_links=_strs(table.get("find-links", []), "find-links"),
        verify=VerifyConfig(
            _strs(v.get("command", []), "verify.command"),
            float(timeout),
            _strs(v.get("imports", []), "verify.imports"),
        ),
        ci=CIConfig(
            c.get("fail-on-conflicts", True),
            c.get("fail-on-protected-change", False),
            c.get("fail-on-python-incompatible", False),
            c.get("fail-on-new-conflicts", True),
        ),
    )


def load_config(pyproject_text: str | None) -> Config:
    """Read ``[tool.isora]`` from ``pyproject.toml`` text (``None`` = defaults)."""
    if not pyproject_text:
        return Config()
    try:
        data = tomllib.loads(pyproject_text)
    except tomllib.TOMLDecodeError:
        return Config()
    table = data.get("tool", {}).get("isora", {})
    return Config() if table == {} else parse_config(table)
