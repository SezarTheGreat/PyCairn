"""Target-environment dependency graph and cycle-safe forward/reverse trees."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

_TREE_PROBE_SCRIPT = """
import importlib.metadata as md
import json
import os
import platform
import re
import sys

def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()

dists = {}
for dist in md.distributions():
    raw_name = dist.metadata.get("Name") or dist.name
    if not raw_name:
        continue
    key = norm(raw_name)
    dists[key] = {
        "name": raw_name,
        "version": dist.version,
        "requires": list(dist.requires or []),
    }

env_markers = {
    "os_name": os.name,
    "sys_platform": sys.platform,
    "platform_machine": platform.machine(),
    "platform_python_implementation": platform.python_implementation(),
    "platform_release": platform.release(),
    "platform_system": platform.system(),
    "platform_version": platform.version(),
    "python_version": f"{sys.version_info.major}.{sys.version_info.minor}",
    "python_full_version": platform.python_version(),
    "implementation_name": sys.implementation.name,
}

print(json.dumps({"distributions": dists, "environment": env_markers}))
""".strip()


@dataclass(slots=True)
class TreeNode:
    """A node in a forward or reverse dependency tree."""

    name: str
    display_name: str
    version: str | None = None
    constraint: str | None = None
    missing: bool = False
    circular: bool = False
    truncated: bool = False
    children: list[TreeNode] = field(default_factory=list)


@dataclass(slots=True)
class DependencyGraph:
    """Forward and reverse dependency graph built from a target venv."""

    versions: dict[str, str] = field(default_factory=dict)
    display_names: dict[str, str] = field(default_factory=dict)
    forward: dict[str, list[tuple[str, str | None]]] = field(default_factory=dict)
    reverse: dict[str, list[tuple[str, str | None]]] = field(default_factory=dict)
    error: str | None = None

    def get_reverse_tree(self, package_name: str, max_depth: int = 5) -> TreeNode:
        """Return a tree of packages that depend on `package_name`."""
        root_norm = canonicalize_name(package_name)
        return self._build_tree(
            pkg_norm=root_norm,
            adjacency=self.reverse,
            max_depth=max_depth,
            depth=0,
            ancestors=frozenset({root_norm}),
            constraint=None,
            is_forward=False,
        )

    def get_forward_tree(self, package_name: str, max_depth: int = 5) -> TreeNode:
        """Return a tree of dependencies required by `package_name`."""
        root_norm = canonicalize_name(package_name)
        return self._build_tree(
            pkg_norm=root_norm,
            adjacency=self.forward,
            max_depth=max_depth,
            depth=0,
            ancestors=frozenset({root_norm}),
            constraint=None,
            is_forward=True,
        )

    def _build_tree(
        self,
        pkg_norm: str,
        adjacency: dict[str, list[tuple[str, str | None]]],
        max_depth: int,
        depth: int,
        ancestors: frozenset[str],
        constraint: str | None,
        is_forward: bool,
    ) -> TreeNode:
        version = self.versions.get(pkg_norm)
        display_name = self.display_names.get(pkg_norm, pkg_norm)
        edges = adjacency.get(pkg_norm, [])

        node = TreeNode(
            name=pkg_norm,
            display_name=display_name,
            version=version,
            constraint=constraint,
            missing=(is_forward and version is None),
        )

        if not edges:
            return node

        if depth >= max_depth:
            node.truncated = True
            return node

        for child_norm, edge_spec in edges:
            child_display = self.display_names.get(child_norm, child_norm)
            child_version = self.versions.get(child_norm)
            if child_norm in ancestors:
                node.children.append(
                    TreeNode(
                        name=child_norm,
                        display_name=child_display,
                        version=child_version,
                        constraint=edge_spec,
                        missing=(is_forward and child_version is None),
                        circular=True,
                    )
                )
                continue

            node.children.append(
                self._build_tree(
                    pkg_norm=child_norm,
                    adjacency=adjacency,
                    max_depth=max_depth,
                    depth=depth + 1,
                    ancestors=ancestors | {child_norm},
                    constraint=edge_spec,
                    is_forward=is_forward,
                )
            )

        return node


def _should_include_requirement(
    req: Requirement,
    marker_env: dict[str, str],
) -> bool:
    if req.marker is None:
        return True
    try:
        return bool(req.marker.evaluate(environment={**marker_env, "extra": ""}))
    except Exception:
        return "extra" not in str(req.marker).lower()


def build_dependency_graph(
    distributions: dict[str, dict[str, Any]],
    environment: dict[str, str] | None = None,
) -> DependencyGraph:
    """Build a DependencyGraph from raw distribution metadata dictionaries."""
    marker_env = dict(environment) if environment is not None else {}
    versions: dict[str, str] = {}
    display_names: dict[str, str] = {}
    forward_sets: dict[str, dict[str, str | None]] = {}
    reverse_sets: dict[str, dict[str, str | None]] = {}

    for raw_key, meta in distributions.items():
        if not isinstance(meta, dict):
            continue
        raw_name = str(meta.get("name") or raw_key).strip()
        if not raw_name:
            continue
        pkg_norm = canonicalize_name(raw_name)
        display_names[pkg_norm] = raw_name
        versions[pkg_norm] = str(meta.get("version") or "")
        forward_sets.setdefault(pkg_norm, {})

    for raw_key, meta in distributions.items():
        if not isinstance(meta, dict):
            continue
        raw_name = str(meta.get("name") or raw_key).strip()
        if not raw_name:
            continue
        pkg_norm = canonicalize_name(raw_name)
        raw_requires = meta.get("requires") or []
        if not isinstance(raw_requires, list):
            continue

        for raw_req in raw_requires:
            if not isinstance(raw_req, str):
                continue
            try:
                req = Requirement(raw_req.strip())
            except InvalidRequirement:
                continue
            if not _should_include_requirement(req, marker_env):
                continue

            dep_norm = canonicalize_name(req.name)
            display_names.setdefault(dep_norm, req.name)
            spec = str(req.specifier) or None

            if dep_norm not in forward_sets[pkg_norm]:
                forward_sets[pkg_norm][dep_norm] = spec
            elif spec and not forward_sets[pkg_norm][dep_norm]:
                forward_sets[pkg_norm][dep_norm] = spec

            rev_map = reverse_sets.setdefault(dep_norm, {})
            if pkg_norm not in rev_map:
                rev_map[pkg_norm] = spec
            elif spec and not rev_map[pkg_norm]:
                rev_map[pkg_norm] = spec

    forward: dict[str, list[tuple[str, str | None]]] = {
        pkg: sorted(
            deps.items(),
            key=lambda item: display_names.get(item[0], item[0]).lower(),
        )
        for pkg, deps in forward_sets.items()
    }
    reverse: dict[str, list[tuple[str, str | None]]] = {
        pkg: sorted(
            deps.items(),
            key=lambda item: display_names.get(item[0], item[0]).lower(),
        )
        for pkg, deps in reverse_sets.items()
    }

    return DependencyGraph(
        versions=versions,
        display_names=display_names,
        forward=forward,
        reverse=reverse,
    )


def load_dependency_graph(python_exe: Path, timeout: float = 10.0) -> DependencyGraph:
    """Probe the target venv's Python interpreter and build its DependencyGraph."""
    if not python_exe.is_file():
        return DependencyGraph(error=f"Python interpreter not found: {python_exe}")

    try:
        proc = subprocess.run(
            [str(python_exe), "-c", _TREE_PROBE_SCRIPT],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            stderr = proc.stderr.strip()
            msg = stderr or f"Failed to probe environment (exit {proc.returncode})."
            return DependencyGraph(error=msg)
        payload = json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        return DependencyGraph(error=f"Failed to inspect dependencies: {exc}")

    distributions = payload.get("distributions", {})
    environment = payload.get("environment", {})
    if not isinstance(distributions, dict):
        return DependencyGraph(error="Invalid metadata payload from target environment.")
    if not isinstance(environment, dict):
        environment = {}

    return build_dependency_graph(distributions, environment=environment)
