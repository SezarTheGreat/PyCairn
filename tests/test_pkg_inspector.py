"""Tests for pyenvy.core.pkg_inspector."""

from __future__ import annotations

from pathlib import Path

from pyenvy.core.ast_scanner import scan_project_imports
from pyenvy.core.models import DependencyStatus
from pyenvy.core.pkg_inspector import (
    EnvPackageProbe,
    InstalledDist,
    parse_declared_dependencies,
    reconcile_dependencies,
)


def test_parse_declared_dependencies(sample_project: Path) -> None:
    (sample_project / "requirements-dev.txt").write_text(
        "# Dev tools\npytest>=8.0\n-r base.txt\n",
        encoding="utf-8",
    )
    declared = parse_declared_dependencies(sample_project)
    assert "pyyaml" in declared
    assert declared["pyyaml"].spec == ">=6.0"
    assert "requests" in declared
    assert "pytest" in declared


def test_reconcile_synced_missing_unused(sample_project: Path) -> None:
    declared = parse_declared_dependencies(sample_project)
    scan_result = scan_project_imports(sample_project)

    probe = EnvPackageProbe(
        python_version="3.12.4",
        distributions={
            "pyyaml": InstalledDist(name="PyYAML", version="6.0.2"),
            "requests": InstalledDist(name="requests", version="2.32.3"),
            "httpx": InstalledDist(name="httpx", version="0.27.0"),
            "urllib3": InstalledDist(name="urllib3", version="2.2.0"),
        },
        packages_distributions={
            "yaml": ["pyyaml"],
            "httpx": ["httpx"],
        },
        transitive_deps={"urllib3"},
    )

    records = reconcile_dependencies(declared, probe, scan_result)
    by_name = {r.name: r for r in records}

    # PyYAML: declared, installed, imported as yaml -> SYNCED
    assert by_name["pyyaml"].status == DependencyStatus.SYNCED
    assert by_name["pyyaml"].imported_as == ["yaml"]

    # opencv-python (from cv2 alias): imported, not installed -> MISSING
    assert by_name["opencv-python"].status == DependencyStatus.MISSING
    assert by_name["opencv-python"].note == "imported, not installed"

    # httpx: imported and installed, but not declared in pyproject.toml -> MISSING (undeclared)
    assert by_name["httpx"].status == DependencyStatus.MISSING
    assert by_name["httpx"].note == "undeclared import"

    # requests: declared and installed, but never imported -> UNUSED
    assert by_name["requests"].status == DependencyStatus.UNUSED

    # urllib3: transitive dep of requests, should not pollute UNUSED
    assert "urllib3" not in by_name
