"""Data models for pyvessy's inspection and management engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class EnvKind(str, Enum):
    """Classification of a discovered Python environment."""

    VENV = "venv"
    UV = "uv"
    CONDA = "conda"
    POETRY = "poetry"
    SYSTEM = "system"


class DependencyStatus(str, Enum):
    """Reconciliation status for a project dependency."""

    SYNCED = "SYNCED"
    MISSING = "MISSING"
    UNDECLARED = "UNDECLARED"
    UNUSED = "UNUSED"
    IGNORED = "IGNORED"


def _serialize_value(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, list):
        return [_serialize_value(item) for item in value]
    if isinstance(value, dict):
        return {k: _serialize_value(v) for k, v in value.items()}
    return value


@dataclass(slots=True)
class EnvInfo:
    """Represents a Python virtual or system environment."""

    name: str
    path: Path
    python_executable: Path
    python_version: str | None
    kind: EnvKind
    is_active: bool = False
    is_broken: bool = False
    size_bytes: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return _serialize_value(asdict(self))


@dataclass(slots=True)
class PythonVersionInfo:
    """Represents an installed or available Python interpreter version."""

    key: str
    version: str
    implementation: str
    path: Path | None
    installed: bool
    managed_by_uv: bool = False
    is_global_default: bool = False
    is_custom_dir: bool = False
    install_dir: Path | None = None

    def to_dict(self) -> dict[str, Any]:
        return _serialize_value(asdict(self))


@dataclass(slots=True)
class ScanError:
    """Represents a non-fatal AST/file read error during codebase scanning."""

    file_path: Path
    line: int | None
    message: str

    def to_dict(self) -> dict[str, Any]:
        return _serialize_value(asdict(self))


@dataclass(slots=True)
class VulnerabilityInfo:
    """Security advisory metadata retrieved from OSV.dev."""

    id: str
    aliases: list[str] = field(default_factory=list)
    summary: str = ""
    severity: str = "UNKNOWN"
    fixed_version: str | None = None
    reference_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return _serialize_value(asdict(self))


@dataclass(slots=True)
class ImportLocation:
    """Exact source file and line number where a package is imported."""

    file_path: str
    line_number: int
    module_name: str

    def to_dict(self) -> dict[str, Any]:
        return _serialize_value(asdict(self))


@dataclass(slots=True)
class DependencyConflict:
    """Broken or incompatible requirement reported by `uv pip check`."""

    package: str
    message: str
    severity: str = "ERROR"

    def to_dict(self) -> dict[str, Any]:
        return _serialize_value(asdict(self))


@dataclass(slots=True)
class LicenseInfo:
    """License metadata extracted from a package's `.dist-info/METADATA`."""

    package: str
    version: str
    license_name: str
    flag: str = ""

    def to_dict(self) -> dict[str, Any]:
        return _serialize_value(asdict(self))


@dataclass(slots=True)
class DependencyRecord:
    """Reconciled state of a single third-party dependency."""

    name: str
    display_name: str
    status: DependencyStatus
    declared_spec: str | None = None
    declared_source: str | None = None
    installed_version: str | None = None
    imported_as: list[str] = field(default_factory=list)
    imported_in: list[Path] = field(default_factory=list)
    note: str | None = None
    vulnerabilities: list[VulnerabilityInfo] = field(default_factory=list)
    latest_version: str | None = None
    import_locations: list[ImportLocation] = field(default_factory=list)
    size_bytes: int | None = None
    conflicts: list[DependencyConflict] = field(default_factory=list)
    license_name: str | None = None
    license_flag: str = ""

    def to_dict(self) -> dict[str, Any]:
        return _serialize_value(asdict(self))


@dataclass(slots=True)
class ProjectSnapshot:
    """Complete inspection snapshot of a Python project."""

    project_root: Path
    environments: list[EnvInfo] = field(default_factory=list)
    active_env: EnvInfo | None = None
    python_versions: list[PythonVersionInfo] = field(default_factory=list)
    dependencies: list[DependencyRecord] = field(default_factory=list)
    scan_errors: list[ScanError] = field(default_factory=list)
    uv_available: bool = False
    uv_version: str | None = None
    pinned_python_version: str | None = None
    check_outdated: bool = True
    config_warning: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_root": str(self.project_root),
            "environments": [env.to_dict() for env in self.environments],
            "active_env": self.active_env.to_dict() if self.active_env else None,
            "python_versions": [pv.to_dict() for pv in self.python_versions],
            "dependencies": [dep.to_dict() for dep in self.dependencies],
            "scan_errors": [err.to_dict() for err in self.scan_errors],
            "uv_available": self.uv_available,
            "uv_version": self.uv_version,
            "pinned_python_version": self.pinned_python_version,
            "check_outdated": self.check_outdated,
            "config_warning": self.config_warning,
        }
