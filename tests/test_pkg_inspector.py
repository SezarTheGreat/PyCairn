"""Tests for pyvessy.core.pkg_inspector."""

from __future__ import annotations

from pathlib import Path

from pyvessy.core.ast_scanner import scan_project_imports
from pyvessy.core.models import DependencyStatus
from pyvessy.core.pkg_inspector import (
    EnvPackageProbe,
    InstalledDist,
    has_dependency_manifest,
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

    records = reconcile_dependencies(
        declared,
        probe,
        scan_result,
        has_manifest=has_dependency_manifest(sample_project),
    )
    by_name = {r.name: r for r in records}

    # PyYAML: declared, installed, imported as yaml -> SYNCED
    assert by_name["pyyaml"].status == DependencyStatus.SYNCED
    assert by_name["pyyaml"].imported_as == ["yaml"]

    # opencv-python (from cv2 alias): imported, not installed -> MISSING
    assert by_name["opencv-python"].status == DependencyStatus.MISSING
    assert by_name["opencv-python"].note == "imported, not installed"

    # httpx: imported and installed, but not declared in pyproject.toml -> UNDECLARED
    assert by_name["httpx"].status == DependencyStatus.UNDECLARED
    assert by_name["httpx"].note == "imported & installed, not in manifest"

    # requests: declared and installed, but never imported -> UNUSED
    assert by_name["requests"].status == DependencyStatus.UNUSED

    # urllib3: transitive dep of requests, should not pollute UNUSED
    assert "urllib3" not in by_name


def test_reconcile_pil_pillow_undeclared(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("import PIL\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.1.0"\ndependencies = []\n',
        encoding="utf-8",
    )
    declared = parse_declared_dependencies(tmp_path)
    scan_result = scan_project_imports(tmp_path)
    probe = EnvPackageProbe(
        python_version="3.13.0",
        distributions={"pillow": InstalledDist(name="pillow", version="13.0.0")},
        packages_distributions={"PIL": ["pillow"]},
    )

    records = reconcile_dependencies(
        declared,
        probe,
        scan_result,
        has_manifest=has_dependency_manifest(tmp_path),
    )
    by_name = {r.name: r for r in records}
    assert by_name["pillow"].status == DependencyStatus.UNDECLARED
    assert by_name["pillow"].installed_version == "13.0.0"
    assert by_name["pillow"].imported_as == ["PIL"]
    assert len(by_name["pillow"].import_locations) == 1
    loc = by_name["pillow"].import_locations[0]
    assert loc.file_path == "app.py"
    assert loc.line_number == 1
    assert loc.module_name == "PIL"
    assert by_name["pillow"].to_dict()["import_locations"] == [
        {"file_path": "app.py", "line_number": 1, "module_name": "PIL"}
    ]


def test_reconcile_ignore_unused_marks_ignored(sample_project: Path) -> None:
    declared = parse_declared_dependencies(sample_project)
    scan_result = scan_project_imports(sample_project)
    probe = EnvPackageProbe(
        python_version="3.12.4",
        distributions={
            "pyyaml": InstalledDist(name="PyYAML", version="6.0.2"),
            "requests": InstalledDist(name="requests", version="2.32.3"),
        },
        packages_distributions={"yaml": ["pyyaml"]},
    )

    records = reconcile_dependencies(
        declared,
        probe,
        scan_result,
        has_manifest=True,
        ignore_unused={"Requests"},
    )
    by_name = {r.name: r for r in records}
    assert by_name["requests"].status == DependencyStatus.IGNORED
    assert by_name["requests"].note == "ignored via config"
    # IGNORED sorts after SYNCED
    assert records[-1].name == "requests"


def test_probe_script_ignores_optional_extras_for_transitive_deps(monkeypatch) -> None:
    import io
    import json
    from contextlib import redirect_stdout
    from types import SimpleNamespace

    from pyvessy.core.pkg_inspector import _PROBE_SCRIPT

    fake_dists = [
        SimpleNamespace(
            metadata={"Name": "matplotlib"},
            name="matplotlib",
            version="3.10.0",
            requires=[
                "numpy>=1.23",
                'seaborn>=0.13; extra == "docs"',
                'pytest>=8.0; python_version >= "3.11" and extra == "test"',
            ],
        ),
        SimpleNamespace(
            metadata={"Name": "seaborn"},
            name="seaborn",
            version="0.13.2",
            requires=["numpy>=1.20", "pandas>=1.2"],
        ),
    ]

    buf = io.StringIO()
    with redirect_stdout(buf):
        ns = {}
        exec(
            _PROBE_SCRIPT.replace("md.distributions()", "fake_dists"),
            {"fake_dists": fake_dists},
            ns,
        )
    payload = json.loads(buf.getvalue())
    assert "numpy" in payload["transitive_deps"]
    assert "pandas" in payload["transitive_deps"]
    assert "seaborn" not in payload["transitive_deps"]
    assert "pytest" not in payload["transitive_deps"]
