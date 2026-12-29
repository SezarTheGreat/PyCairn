"""Project configuration loader and writer for `.pyvessy.toml` / `[tool.pyvessy]`."""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.utils import canonicalize_name

CONFIG_FILENAME = ".pyvessy.toml"


@dataclass(slots=True)
class PyvessyConfig:
    """Project-level configuration loaded from `.pyvessy.toml` or `[tool.pyvessy]`."""

    ignore_unused: list[str] = field(default_factory=list)
    ignore_dirs: list[str] = field(default_factory=list)
    check_outdated: bool = True
    source: str | None = None
    warning: str | None = None


def _normalize_ignore_unused(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()
        if not cleaned:
            continue
        norm = canonicalize_name(cleaned)
        if norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


def _normalize_ignore_dirs(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _config_from_dict(data: dict[str, Any], source: str) -> PyvessyConfig:
    raw_check = data.get("check_outdated", True)
    check_outdated = raw_check if isinstance(raw_check, bool) else True
    return PyvessyConfig(
        ignore_unused=_normalize_ignore_unused(data.get("ignore_unused")),
        ignore_dirs=_normalize_ignore_dirs(data.get("ignore_dirs")),
        check_outdated=check_outdated,
        source=source,
    )


def load_config(project_root: Path) -> PyvessyConfig:
    """Load configuration from `.pyvessy.toml`, falling back to `[tool.pyvessy]`."""
    cfg_path = project_root / CONFIG_FILENAME
    if cfg_path.is_file():
        try:
            data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            return PyvessyConfig(
                source=CONFIG_FILENAME,
                warning=f"Invalid TOML in {CONFIG_FILENAME}: {exc}",
            )
        return _config_from_dict(data, source=CONFIG_FILENAME)

    pyproject = project_root / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            return PyvessyConfig(
                source="pyproject.toml",
                warning=f"Invalid TOML in pyproject.toml: {exc}",
            )
        tool_sec = data.get("tool", {})
        pyvessy_sec = tool_sec.get("pyvessy") if isinstance(tool_sec, dict) else None
        if isinstance(pyvessy_sec, dict):
            return _config_from_dict(pyvessy_sec, source="pyproject.toml")

    return PyvessyConfig()


def _format_toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        inner = ", ".join(_format_toml_value(item) for item in value)
        return f"[{inner}]"
    return json.dumps(str(value))


def _serialize_toml(data: dict[str, Any], prefix: str = "") -> str:
    scalar_lines: list[str] = []
    table_blocks: list[str] = []

    for key, value in data.items():
        if isinstance(value, dict):
            table_name = f"{prefix}.{key}" if prefix else key
            body = _serialize_toml(value, prefix=table_name).rstrip("\n")
            if body:
                table_blocks.append(f"[{table_name}]\n{body}\n")
            else:
                table_blocks.append(f"[{table_name}]\n")
        else:
            scalar_lines.append(f"{key} = {_format_toml_value(value)}")

    parts: list[str] = []
    if scalar_lines:
        parts.append("\n".join(scalar_lines) + "\n")
    parts.extend(table_blocks)
    return "\n".join(parts)


def add_ignored_unused_package(project_path: Path, package_name: str) -> Path:
    """Add `package_name` (canonicalized) to `ignore_unused` in `.pyvessy.toml`.

    Preserves existing keys in `.pyvessy.toml`, or seeds from `[tool.pyvessy]` when
    creating `.pyvessy.toml` for the first time. Raises `ValueError` if an existing
    `.pyvessy.toml` contains malformed TOML.
    """
    norm = canonicalize_name(package_name)
    cfg_path = project_path / CONFIG_FILENAME
    data: dict[str, Any] = {}

    if cfg_path.is_file():
        try:
            loaded = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"Cannot update malformed {CONFIG_FILENAME}: {exc}") from exc
        if isinstance(loaded, dict):
            data = dict(loaded)
    else:
        pyproject = project_path / "pyproject.toml"
        if pyproject.is_file():
            try:
                py_data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
                tool_sec = py_data.get("tool", {})
                pyvessy_sec = tool_sec.get("pyvessy") if isinstance(tool_sec, dict) else None
                if isinstance(pyvessy_sec, dict):
                    data = dict(pyvessy_sec)
            except (OSError, tomllib.TOMLDecodeError):
                pass

    ignored = _normalize_ignore_unused(data.get("ignore_unused"))
    if norm not in ignored:
        ignored.append(norm)
    data["ignore_unused"] = ignored

    cfg_path.write_text(_serialize_toml(data), encoding="utf-8", newline="\n")
    return cfg_path


def remove_ignored_unused_package(project_path: Path, package_name: str) -> Path:
    """Remove `package_name` (canonicalized) from `ignore_unused` in `.pyvessy.toml`.

    Preserves existing keys in `.pyvessy.toml`, or seeds from `[tool.pyvessy]` when
    creating `.pyvessy.toml` for the first time. Raises `ValueError` if an existing
    `.pyvessy.toml` contains malformed TOML.
    """
    norm = canonicalize_name(package_name)
    cfg_path = project_path / CONFIG_FILENAME
    data: dict[str, Any] = {}

    if cfg_path.is_file():
        try:
            loaded = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"Cannot update malformed {CONFIG_FILENAME}: {exc}") from exc
        if isinstance(loaded, dict):
            data = dict(loaded)
    else:
        pyproject = project_path / "pyproject.toml"
        if pyproject.is_file():
            try:
                py_data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
                tool_sec = py_data.get("tool", {})
                pyvessy_sec = tool_sec.get("pyvessy") if isinstance(tool_sec, dict) else None
                if isinstance(pyvessy_sec, dict):
                    data = dict(pyvessy_sec)
            except (OSError, tomllib.TOMLDecodeError):
                pass

    ignored = [pkg for pkg in _normalize_ignore_unused(data.get("ignore_unused")) if pkg != norm]
    data["ignore_unused"] = ignored

    cfg_path.write_text(_serialize_toml(data), encoding="utf-8", newline="\n")
    return cfg_path
