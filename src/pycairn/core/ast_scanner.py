"""AST-based codebase scanner for third-party imports."""

from __future__ import annotations

import ast
import fnmatch
import os
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from pycairn.core.models import ImportLocation, ScanError

SKIP_DIRS = frozenset(
    {
        ".git",
        "__pycache__",
        ".venv",
        "venv",
        ".env",
        "env",
        "node_modules",
        "build",
        "dist",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        "site-packages",
    }
)


@dataclass(slots=True)
class AstScanResult:
    """Result of scanning all Python source files in a project."""

    imports: dict[str, list[Path]] = field(default_factory=dict)
    locations: dict[str, list[ImportLocation]] = field(default_factory=dict)
    errors: list[ScanError] = field(default_factory=list)
    files_scanned: int = 0


def discover_local_modules(project_root: Path) -> set[str]:
    """Discover local top-level module and package names in the project."""
    local_names: set[str] = set()
    search_roots = [project_root]
    for subdir in ("src", "tests"):
        candidate = project_root / subdir
        if candidate.is_dir():
            search_roots.append(candidate)

    for base in search_roots:
        try:
            for entry in base.iterdir():
                if entry.name.startswith(".") or entry.name in SKIP_DIRS:
                    continue
                if entry.is_file() and entry.suffix == ".py":
                    local_names.add(entry.stem)
                elif entry.is_dir() and (entry / "__init__.py").is_file():
                    local_names.add(entry.name)
        except OSError:
            continue

    # Also check pyproject.toml [project.name] as a likely local package
    pyproject = project_root / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            proj_name = data.get("project", {}).get("name")
            if isinstance(proj_name, str) and proj_name:
                local_names.add(proj_name.replace("-", "_"))
        except (OSError, tomllib.TOMLDecodeError):
            pass

    return local_names


def _is_ignored_dir(
    dir_name: str,
    rel_posix: str,
    extra_patterns: tuple[str, ...],
) -> bool:
    if dir_name in SKIP_DIRS or dir_name.startswith("."):
        return True
    return any(
        fnmatch.fnmatch(dir_name, pat) or fnmatch.fnmatch(rel_posix, pat)
        for pat in extra_patterns
    )


def _iter_python_files(
    project_root: Path,
    extra_ignore_dirs: Iterable[str] | None = None,
) -> list[Path]:
    patterns = tuple(p.replace("\\", "/") for p in (extra_ignore_dirs or ()))
    py_files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(project_root):
        current = Path(dirpath)
        # Prune skipped directories, user-configured ignores, and virtual environments
        kept: list[str] = []
        for d in dirnames:
            child = current / d
            rel_posix = child.relative_to(project_root).as_posix()
            if _is_ignored_dir(d, rel_posix, patterns):
                continue
            if (child / "pyvenv.cfg").is_file():
                continue
            kept.append(d)
        dirnames[:] = kept
        for fname in filenames:
            if fname.endswith(".py"):
                py_files.append(current / fname)
    return sorted(py_files)


def scan_project_imports(
    project_root: Path,
    stdlib_names: frozenset[str] | set[str] | None = None,
    extra_ignore_dirs: Iterable[str] | None = None,
) -> AstScanResult:
    """Scan all .py files in project_root and return third-party top-level imports."""
    root = project_root.resolve()
    stdlib = stdlib_names if stdlib_names is not None else sys.stdlib_module_names
    local_modules = discover_local_modules(root)

    imports: dict[str, list[Path]] = {}
    locations: dict[str, list[ImportLocation]] = {}
    errors: list[ScanError] = []
    files_scanned = 0

    for py_file in _iter_python_files(root, extra_ignore_dirs=extra_ignore_dirs):
        rel_path = py_file.relative_to(root)
        rel_posix = rel_path.as_posix()
        try:
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
        except SyntaxError as exc:
            errors.append(
                ScanError(
                    file_path=rel_path,
                    line=exc.lineno,
                    message=f"SyntaxError: {exc.msg}",
                )
            )
            continue
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(
                ScanError(
                    file_path=rel_path,
                    line=None,
                    message=str(exc),
                )
            )
            continue

        files_scanned += 1
        file_imports: set[str] = set()
        seen_file_locs: set[tuple[str, int]] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if not top:
                        continue
                    file_imports.add(top)
                    if top == "__future__" or top in stdlib or top in local_modules:
                        continue
                    loc_key = (top, node.lineno)
                    if loc_key not in seen_file_locs:
                        seen_file_locs.add(loc_key)
                        locations.setdefault(top, []).append(
                            ImportLocation(
                                file_path=rel_posix,
                                line_number=node.lineno,
                                module_name=alias.name,
                            )
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top = node.module.split(".", 1)[0]
                    if not top:
                        continue
                    file_imports.add(top)
                    if top == "__future__" or top in stdlib or top in local_modules:
                        continue
                    loc_key = (top, node.lineno)
                    if loc_key not in seen_file_locs:
                        seen_file_locs.add(loc_key)
                        if len(node.names) == 1 and node.names[0].name != "*":
                            mod_expr = f"{node.module}.{node.names[0].name}"
                        elif len(node.names) > 1:
                            names = [a.name for a in node.names]
                            preview = ", ".join(names[:3])
                            suffix = ", ..." if len(names) > 3 else ""
                            mod_expr = f"{node.module} ({preview}{suffix})"
                        else:
                            mod_expr = node.module
                        locations.setdefault(top, []).append(
                            ImportLocation(
                                file_path=rel_posix,
                                line_number=node.lineno,
                                module_name=mod_expr,
                            )
                        )

        for mod in file_imports:
            if mod == "__future__" or mod in stdlib or mod in local_modules:
                continue
            imports.setdefault(mod, []).append(rel_path)

    for loc_list in locations.values():
        loc_list.sort(key=lambda loc: (loc.file_path, loc.line_number))

    return AstScanResult(
        imports=imports,
        locations=locations,
        errors=errors,
        files_scanned=files_scanned,
    )
