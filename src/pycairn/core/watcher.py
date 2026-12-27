"""Debounced live file watcher using `watchfiles`."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from watchfiles import Change, DefaultFilter, awatch

IGNORE_DIR_PARTS = frozenset(
    {
        ".git",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "node_modules",
        "build",
        "dist",
    }
)


@dataclass(slots=True)
class WatchBatch:
    """Categorized batch of filesystem changes."""

    kind: Literal["code", "manifest_or_env"]
    paths: list[Path]


class PycairnWatchFilter(DefaultFilter):
    """Filter out noisy cache/git/bytecode files while keeping .py, manifests, and venvs."""

    def __call__(self, change: Change, path: str) -> bool:
        p = Path(path)
        if any(part in IGNORE_DIR_PARTS for part in p.parts):
            return False
        if p.suffix in {".pyc", ".pyo", ".tmp", ".swp"}:
            return False
        return super().__call__(change, path)


async def watch_project(
    project_root: Path,
    active_env_path: Path | None = None,
    stop_event: asyncio.Event | None = None,
    debounce_ms: int = 400,
) -> AsyncIterator[WatchBatch]:
    """Yield debounced WatchBatch events for project source, manifests, and venvs."""
    watch_targets: list[Path] = [project_root]
    if active_env_path and active_env_path.is_dir():
        site_pkgs = active_env_path / "Lib" / "site-packages"
        if not site_pkgs.is_dir():
            # POSIX layout: lib/pythonX.Y/site-packages
            for cand in active_env_path.glob("lib/python*/site-packages"):
                if cand.is_dir():
                    site_pkgs = cand
                    break
        if site_pkgs.is_dir() and project_root not in site_pkgs.parents:
            watch_targets.append(site_pkgs)

    async for changes in awatch(
        *watch_targets,
        watch_filter=PycairnWatchFilter(),
        debounce=debounce_ms,
        stop_event=stop_event,
    ):
        changed_paths = [Path(raw_path) for _, raw_path in changes]
        if not changed_paths:
            continue

        is_manifest_or_env = any(
            p.name in {"pyproject.toml", "pyvenv.cfg", "uv.lock", ".python-version", ".pycairn.toml"}
            or (p.name.startswith("requirements") and p.suffix == ".txt")
            or "site-packages" in p.parts
            or ".venv" in p.parts
            or "venv" in p.parts
            for p in changed_paths
        )
        yield WatchBatch(
            kind="manifest_or_env" if is_manifest_or_env else "code",
            paths=changed_paths,
        )
