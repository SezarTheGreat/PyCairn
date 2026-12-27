"""Snapshot orchestration combining environment, Python version, AST, and package inspection."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

from pycairn.core.ast_scanner import scan_project_imports
from pycairn.core.config import load_config
from pycairn.core.env_detector import detect_environments, read_pinned_python_version
from pycairn.core.models import EnvInfo, ProjectSnapshot
from pycairn.core.pkg_inspector import (
    EnvPackageProbe,
    has_dependency_manifest,
    parse_declared_dependencies,
    probe_environment_packages,
    reconcile_dependencies,
)
from pycairn.core.python_versions import get_uv_info, list_python_versions


def build_snapshot(
    project_root: Path,
    selected_env_path: Path | None = None,
    include_downloadable_pythons: bool = False,
) -> ProjectSnapshot:
    """Build a complete ProjectSnapshot for the given project directory."""
    root = project_root.resolve()
    config = load_config(root)
    uv_available, uv_version = get_uv_info()
    environments = detect_environments(root)
    python_versions = list_python_versions(only_installed=not include_downloadable_pythons)

    target_env: EnvInfo | None = None
    if selected_env_path is not None:
        resolved_sel = selected_env_path.resolve()
        for env in environments:
            if env.path == resolved_sel:
                target_env = env
                break
    if target_env is None:
        target_env = next((e for e in environments if e.is_active), None)
    if target_env is None and environments:
        target_env = environments[0]

    if target_env is not None and not target_env.is_broken:
        probe = probe_environment_packages(target_env.python_executable)
    else:
        probe = EnvPackageProbe(stdlib_names=sys.stdlib_module_names)

    scan_result = scan_project_imports(
        root,
        stdlib_names=probe.stdlib_names,
        extra_ignore_dirs=config.ignore_dirs,
    )
    declared = parse_declared_dependencies(root)

    self_pkg_name: str | None = None
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            self_pkg_name = tomllib.loads(pyproject.read_text(encoding="utf-8")).get(
                "project", {}
            ).get("name")
        except (OSError, tomllib.TOMLDecodeError):
            pass

    dependencies = reconcile_dependencies(
        declared,
        probe,
        scan_result,
        self_pkg_name=self_pkg_name,
        has_manifest=has_dependency_manifest(root),
        ignore_unused=set(config.ignore_unused),
    )

    return ProjectSnapshot(
        project_root=root,
        environments=environments,
        active_env=target_env,
        python_versions=python_versions,
        dependencies=dependencies,
        scan_errors=scan_result.errors,
        uv_available=uv_available,
        uv_version=uv_version,
        pinned_python_version=read_pinned_python_version(root),
        check_outdated=config.check_outdated,
        config_warning=config.warning,
    )
