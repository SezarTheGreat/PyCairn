"""Python interpreter version discovery via `uv python list` with fallback."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from pyenvy.core.models import PythonVersionInfo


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
            return True, proc.stdout.strip() or "uv"
    except (OSError, subprocess.SubprocessError):
        pass
    return True, None


def list_python_versions(only_installed: bool = True) -> list[PythonVersionInfo]:
    """List Python versions using `uv python list --output-format json`."""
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

    versions: list[PythonVersionInfo] = []
    seen: set[tuple[str, str | None]] = set()

    for item in raw_items:
        key = str(item.get("key", ""))
        version = str(item.get("version", ""))
        implementation = str(item.get("implementation", "cpython"))
        raw_path = item.get("path")
        path = Path(raw_path) if raw_path else None
        dedup_key = (key, str(path) if path else None)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        path_str = str(path).lower() if path else ""
        managed_by_uv = ("uv\\python" in path_str) or ("uv/python" in path_str)
        versions.append(
            PythonVersionInfo(
                key=key,
                version=version,
                implementation=implementation,
                path=path,
                installed=path is not None,
                managed_by_uv=managed_by_uv,
            )
        )

    return versions
