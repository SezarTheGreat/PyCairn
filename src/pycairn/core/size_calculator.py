"""Async per-package disk usage calculation from site-packages metadata."""

from __future__ import annotations

import asyncio
import csv
import os
from pathlib import Path

from packaging.utils import canonicalize_name


def find_site_packages(venv_path: Path) -> Path | None:
    """Locate the `site-packages` directory inside a virtual or Conda environment."""
    candidates = [
        venv_path / "Lib" / "site-packages",  # Windows venv / conda
        venv_path / "lib" / "site-packages",
    ]
    for c in candidates:
        if c.is_dir():
            return c
    lib_dir = venv_path / "lib"
    if lib_dir.is_dir():
        for child in sorted(lib_dir.iterdir()):
            if child.is_dir() and child.name.startswith("python"):
                sp = child / "site-packages"
                if sp.is_dir():
                    return sp
    return None


def _dir_size(path: Path) -> int:
    """Recursively sum file sizes without following symlinks."""
    total = 0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _dist_name_from_dist_info(dist_info: Path) -> str:
    """Extract canonical package name from `<name>-<version>.dist-info`."""
    stem = dist_info.name[:-len(".dist-info")]
    parts = stem.split("-", 1)
    return canonicalize_name(parts[0])


def _compute_sizes_sync(venv_path: Path) -> dict[str, int]:
    sp = find_site_packages(venv_path)
    if sp is None:
        return {}

    sizes: dict[str, int] = {}
    sp_resolved = sp.resolve()
    try:
        entries = list(sp.iterdir())
    except OSError:
        return {}

    for entry in entries:
        if not (entry.is_dir() and entry.name.endswith(".dist-info")):
            continue
        pkg_name = _dist_name_from_dist_info(entry)
        record_file = entry / "RECORD"
        total = 0
        seen: set[Path] = set()

        if record_file.is_file():
            try:
                with record_file.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                    reader = csv.reader(fh)
                    for row in reader:
                        if not row or not row[0]:
                            continue
                        rel = row[0]
                        target = (sp / rel).resolve()
                        if target in seen:
                            continue
                        seen.add(target)
                        try:
                            # Guard against weird ../../ paths outside site-packages
                            if sp_resolved in target.parents or target.parent == sp_resolved:
                                if target.is_file():
                                    total += target.stat().st_size
                        except OSError:
                            continue
            except OSError:
                total = 0

        if total == 0:
            # Fallback to matching top-level folder or single-file module
            top_name = entry.name[:-len(".dist-info")].split("-", 1)[0]
            for cand_name in (top_name, top_name.replace("-", "_"), top_name.lower()):
                cand_dir = sp / cand_name
                if cand_dir.is_dir():
                    total = _dir_size(cand_dir)
                    break
                cand_file = sp / f"{cand_name}.py"
                if cand_file.is_file():
                    try:
                        total = cand_file.stat().st_size
                    except OSError:
                        pass
                    break
            total += _dir_size(entry)

        sizes[pkg_name] = total

    return sizes


async def compute_package_sizes(venv_path: Path) -> dict[str, int]:
    """Compute installed package disk footprints asynchronously."""
    return await asyncio.to_thread(_compute_sizes_sync, venv_path)


def format_pkg_size(size_bytes: int | None) -> str:
    """Format a package's disk footprint for compact table display."""
    if size_bytes is None:
        return "-"
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.0f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"
