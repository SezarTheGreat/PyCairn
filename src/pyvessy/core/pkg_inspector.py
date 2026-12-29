"""Target-environment package probing, manifest parsing, and dependency reconciliation."""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from pyvessy.core.ast_scanner import AstScanResult
from pyvessy.core.models import DependencyRecord, DependencyStatus, ImportLocation

# Fallback import-to-PyPI-package aliases when a package is NOT yet installed in the target env
KNOWN_IMPORT_ALIASES: dict[str, str] = {
    "bs4": "beautifulsoup4",
    "cv2": "opencv-python",
    "dateutil": "python-dateutil",
    "dotenv": "python-dotenv",
    "fitz": "pymupdf",
    "git": "gitpython",
    "jose": "python-jose",
    "jwt": "pyjwt",
    "magic": "python-magic",
    "pil": "pillow",
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "usb": "pyusb",
    "wx": "wxpython",
    "yaml": "pyyaml",
}

_PROBE_SCRIPT = """
import importlib.metadata as md
import json
import platform
import re
import sys

def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()

dists = {}
transitive = set()
for dist in md.distributions():
    raw_name = dist.metadata.get("Name") or dist.name
    if not raw_name:
        continue
    key = norm(raw_name)
    dists[key] = {"name": raw_name, "version": dist.version}
    for req in (dist.requires or []):
        # Skip optional/dev extras so packages like `seaborn` mentioned only in
        # another library's `extra == ...` marker are not hidden as transitive deps.
        if ";" in req:
            marker_part = req.split(";", 1)[1].lower()
            if "extra" in marker_part:
                continue
        # Extract requirement name before any version/marker/extras
        m = re.match(r"^[A-Za-z0-9._-]+", req.strip())
        if m:
            transitive.add(norm(m.group(0)))

pkg_dists = {}
try:
    for mod, names in md.packages_distributions().items():
        pkg_dists[mod] = [norm(n) for n in names]
except Exception:
    pass

print(json.dumps({
    "python_version": platform.python_version(),
    "distributions": dists,
    "packages_distributions": pkg_dists,
    "transitive_deps": sorted(transitive),
    "stdlib_names": sorted(sys.stdlib_module_names),
}))
""".strip()


@dataclass(slots=True)
class InstalledDist:
    """Installed distribution metadata from a target Python environment."""

    name: str
    version: str


@dataclass(slots=True)
class EnvPackageProbe:
    """Result of probing a target Python executable."""

    python_version: str | None = None
    distributions: dict[str, InstalledDist] = field(default_factory=dict)
    packages_distributions: dict[str, list[str]] = field(default_factory=dict)
    transitive_deps: set[str] = field(default_factory=set)
    stdlib_names: frozenset[str] = field(default_factory=lambda: sys.stdlib_module_names)


@dataclass(slots=True)
class DeclaredDep:
    """A dependency declared in pyproject.toml or requirements.txt."""

    name: str
    display_name: str
    spec: str | None
    source: str


def probe_environment_packages(python_exe: Path) -> EnvPackageProbe:
    """Probe the target Python executable for installed distributions and import mappings."""
    if not python_exe.is_file():
        return EnvPackageProbe()

    try:
        proc = subprocess.run(
            [str(python_exe), "-c", _PROBE_SCRIPT],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return EnvPackageProbe()
        payload = json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return EnvPackageProbe()

    dists = {
        k: InstalledDist(name=v["name"], version=v["version"])
        for k, v in payload.get("distributions", {}).items()
    }
    return EnvPackageProbe(
        python_version=payload.get("python_version"),
        distributions=dists,
        packages_distributions=payload.get("packages_distributions", {}),
        transitive_deps=set(payload.get("transitive_deps", [])),
        stdlib_names=frozenset(payload.get("stdlib_names", sys.stdlib_module_names)),
    )


def _parse_req_line(raw: str, source: str, out: dict[str, DeclaredDep]) -> None:
    line = raw.split("#", 1)[0].strip()
    if not line or line.startswith(("-", "--")):
        return
    try:
        req = Requirement(line)
    except InvalidRequirement:
        return
    norm = canonicalize_name(req.name)
    spec = str(req.specifier) if req.specifier else None
    if norm not in out:
        out[norm] = DeclaredDep(
            name=norm,
            display_name=req.name,
            spec=spec,
            source=source,
        )


def parse_declared_dependencies(project_root: Path) -> dict[str, DeclaredDep]:
    """Parse declared dependencies from pyproject.toml and requirements*.txt."""
    declared: dict[str, DeclaredDep] = {}

    pyproject = project_root / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            project_sec = data.get("project", {})
            for item in project_sec.get("dependencies", []):
                if isinstance(item, str):
                    _parse_req_line(item, "pyproject.toml", declared)

            for group, items in project_sec.get("optional-dependencies", {}).items():
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, str):
                            _parse_req_line(item, f"pyproject.toml[{group}]", declared)

            for group, items in data.get("dependency-groups", {}).items():
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, str):
                            _parse_req_line(item, f"pyproject.toml[group:{group}]", declared)
        except (OSError, tomllib.TOMLDecodeError):
            pass

    for req_name in ("requirements.txt", "requirements-dev.txt", "dev-requirements.txt"):
        req_file = project_root / req_name
        if req_file.is_file():
            try:
                for line in req_file.read_text(encoding="utf-8", errors="replace").splitlines():
                    _parse_req_line(line, req_name, declared)
            except OSError:
                pass

    return declared


def _resolve_import_to_dists(
    import_name: str,
    probe: EnvPackageProbe,
    declared: dict[str, DeclaredDep],
) -> list[str]:
    # 1. Authoritative target-venv mapping
    if import_name in probe.packages_distributions:
        mapped = probe.packages_distributions[import_name]
        if mapped:
            return mapped

    # 2. Known PyPI alias fallback (for uninstalled imports)
    alias = KNOWN_IMPORT_ALIASES.get(import_name.lower())
    if alias:
        return [canonicalize_name(alias)]

    # 3. Direct canonical match against declared or installed
    norm = canonicalize_name(import_name)
    if norm in declared or norm in probe.distributions:
        return [norm]

    return [norm]


def has_dependency_manifest(project_root: Path) -> bool:
    """Return True if the project has a pyproject.toml or requirements*.txt manifest."""
    if (project_root / "pyproject.toml").is_file():
        return True
    return any(
        (project_root / req_name).is_file()
        for req_name in ("requirements.txt", "requirements-dev.txt", "dev-requirements.txt")
    )


def reconcile_dependencies(
    declared: dict[str, DeclaredDep],
    probe: EnvPackageProbe,
    scan_result: AstScanResult,
    self_pkg_name: str | None = None,
    has_manifest: bool | None = None,
    ignore_unused: set[str] | frozenset[str] | None = None,
) -> list[DependencyRecord]:
    """Reconcile declared, installed, and AST-imported dependencies."""
    manifest_present = bool(declared) if has_manifest is None else has_manifest
    self_norm = canonicalize_name(self_pkg_name) if self_pkg_name else None
    ignored_set = {canonicalize_name(name) for name in (ignore_unused or ())}

    # Map canonical package name -> imported module names, source files, and locations
    imported_by_pkg: dict[str, set[str]] = {}
    import_files_by_pkg: dict[str, set[Path]] = {}
    import_locs_by_pkg: dict[str, dict[tuple[str, int], ImportLocation]] = {}

    for mod_name, files in scan_result.imports.items():
        dist_names = _resolve_import_to_dists(mod_name, probe, declared)
        for dist_norm in dist_names:
            imported_by_pkg.setdefault(dist_norm, set()).add(mod_name)
            import_files_by_pkg.setdefault(dist_norm, set()).update(files)

    for mod_name, locs in scan_result.locations.items():
        dist_names = _resolve_import_to_dists(mod_name, probe, declared)
        for dist_norm in dist_names:
            bucket = import_locs_by_pkg.setdefault(dist_norm, {})
            for loc in locs:
                bucket.setdefault((loc.file_path, loc.line_number), loc)

    all_pkgs: set[str] = set(declared.keys()) | set(imported_by_pkg.keys())

    # Include top-level installed packages that are not merely transitive dependencies
    for inst_norm in probe.distributions:
        if inst_norm in all_pkgs:
            continue
        if inst_norm in ("pip", "setuptools", "wheel") or inst_norm == self_norm:
            continue
        if inst_norm not in probe.transitive_deps:
            all_pkgs.add(inst_norm)

    records: list[DependencyRecord] = []
    for pkg_norm in sorted(all_pkgs):
        decl = declared.get(pkg_norm)
        inst = probe.distributions.get(pkg_norm)
        imp_mods = sorted(imported_by_pkg.get(pkg_norm, set()))
        imp_files = sorted(import_files_by_pkg.get(pkg_norm, set()))
        imp_locs = sorted(
            import_locs_by_pkg.get(pkg_norm, {}).values(),
            key=lambda loc: (loc.file_path, loc.line_number),
        )

        is_declared = decl is not None
        is_installed = inst is not None
        is_imported = bool(imp_mods)

        display_name = (
            (inst.name if inst else None)
            or (decl.display_name if decl else None)
            or pkg_norm
        )

        if is_imported and not is_installed:
            status = DependencyStatus.MISSING
            note = "imported, not installed"
        elif is_declared and not is_installed:
            status = DependencyStatus.MISSING
            note = "declared, not installed"
        elif is_imported and is_installed and manifest_present and not is_declared:
            status = DependencyStatus.UNDECLARED
            note = "imported & installed, not in manifest"
        elif is_declared and is_installed and is_imported:
            status = DependencyStatus.SYNCED
            note = None
        elif is_imported and is_installed and not manifest_present:
            status = DependencyStatus.SYNCED
            note = "no manifest found"
        elif is_declared and is_installed and not is_imported:
            if pkg_norm in ignored_set:
                status = DependencyStatus.IGNORED
                note = "ignored via config"
            else:
                status = DependencyStatus.UNUSED
                note = "declared, not imported"
        else:
            if pkg_norm in ignored_set:
                status = DependencyStatus.IGNORED
                note = "ignored via config"
            else:
                status = DependencyStatus.UNUSED
                note = "installed, not imported/declared"

        records.append(
            DependencyRecord(
                name=pkg_norm,
                display_name=display_name,
                status=status,
                declared_spec=decl.spec if decl else None,
                declared_source=decl.source if decl else None,
                installed_version=inst.version if inst else None,
                imported_as=imp_mods,
                imported_in=imp_files,
                note=note,
                import_locations=imp_locs,
            )
        )

    # Order: MISSING first, then UNDECLARED, UNUSED, SYNCED, IGNORED
    priority = {
        DependencyStatus.MISSING: 0,
        DependencyStatus.UNDECLARED: 1,
        DependencyStatus.UNUSED: 2,
        DependencyStatus.SYNCED: 3,
        DependencyStatus.IGNORED: 4,
    }
    records.sort(key=lambda r: (priority[r.status], r.display_name.lower()))
    return records
