"""Python interpreter version discovery via `uv python list` with fallback."""

from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from pycairn.core.models import PythonVersionInfo


def format_uv_version(raw: str) -> str:
    """Trim `uv --version` output to `uv <major.minor.patch>`."""
    match = re.search(r"\buv\s+\d+\.\d+\.\d+\b", raw.strip())
    if match:
        return " ".join(match.group(0).split())
    parts = raw.strip().split()
    if len(parts) >= 2:
        return f"{parts[0]} {parts[1]}"
    return raw.strip() or "uv"


def _compatible_arches() -> set[str]:
    machine = platform.machine().lower()
    if machine in {"amd64", "x86_64"}:
        return {"x86_64", "amd64", ""}
    if machine in {"arm64", "aarch64"}:
        return {"aarch64", "arm64", ""}
    if machine in {"x86", "i386", "i686"}:
        return {"x86", "i386", "i686", ""}
    return {machine, ""}


def get_uv_info() -> tuple[bool, str | None]:
    """Return (uv_available, uv_version_string)."""
    uv_bin = shutil.which("uv")
    if not uv_bin:
        return False, None

    try:
        proc = subprocess.run(
            [uv_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            raw = proc.stdout.strip()
            return True, format_uv_version(raw) if raw else "uv"
    except (OSError, subprocess.SubprocessError):
        pass
    return True, None


def list_python_versions(only_installed: bool = True) -> list[PythonVersionInfo]:
    """List deduplicated, host-architecture-compatible Python versions."""
    uv_bin = shutil.which("uv")
    if not uv_bin:
        return [
            PythonVersionInfo(
                key=f"cpython-{platform.python_version()}",
                version=platform.python_version(),
                implementation=platform.python_implementation().lower(),
                path=Path(sys.executable),
                installed=True,
                managed_by_uv=False,
            )
        ]

    cmd = [uv_bin, "python", "list", "--output-format", "json"]
    if only_installed:
        cmd.append("--only-installed")

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        raw_items = json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return []

    allowed_arches = _compatible_arches()
    by_identity: dict[tuple[str, str, bool], PythonVersionInfo] = {}

    for item in raw_items:
        arch = str(item.get("arch") or "").lower()
        if arch not in allowed_arches:
            continue

        variant = str(item.get("variant") or "default").lower()
        if variant not in {"default", ""}:
            continue

        key = str(item.get("key", ""))
        version = str(item.get("version", ""))
        implementation = str(item.get("implementation", "cpython"))
        raw_path = item.get("path")
        path = Path(raw_path) if raw_path else None
        installed = path is not None

        path_str = str(path).lower() if path else ""
        managed_by_uv = ("uv\\python" in path_str) or ("uv/python" in path_str)

        dedup_key = (version, implementation, installed)
        candidate = PythonVersionInfo(
            key=key,
            version=version,
            implementation=implementation,
            path=path,
            installed=installed,
            managed_by_uv=managed_by_uv,
        )

        existing = by_identity.get(dedup_key)
        if existing is None:
            by_identity[dedup_key] = candidate
        elif candidate.managed_by_uv and not existing.managed_by_uv:
            by_identity[dedup_key] = candidate
        elif (
            existing.path is not None
            and candidate.path is not None
            and item.get("symlink") is None
            and "bin\\python" in str(existing.path).lower()
        ):
            by_identity[dedup_key] = candidate

    return list(by_identity.values())
