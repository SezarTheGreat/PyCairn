"""Tests for pycairn.core.ast_scanner."""

from __future__ import annotations

from pathlib import Path

from pycairn.core.ast_scanner import discover_local_modules, scan_project_imports


def test_scan_filters_stdlib_and_local_modules(sample_project: Path) -> None:
    local = discover_local_modules(sample_project)
    assert "myapp" in local

    result = scan_project_imports(sample_project)
    assert result.errors == []
    assert set(result.imports.keys()) == {"yaml", "cv2", "httpx"}
    assert "os" not in result.imports
    assert "myapp" not in result.imports


def test_scan_handles_syntax_errors_gracefully(sample_project: Path) -> None:
    broken = sample_project / "src" / "myapp" / "broken.py"
    broken.write_text("def oops(:\n    pass\n", encoding="utf-8")

    result = scan_project_imports(sample_project)
    assert len(result.errors) == 1
    assert result.errors[0].file_path == Path("src/myapp/broken.py")
    assert "SyntaxError" in result.errors[0].message
    # Valid files still scanned
    assert "yaml" in result.imports


def test_scan_records_import_locations_and_deduplicates(tmp_path: Path) -> None:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "mod.py").write_text(
        "import os\n"
        "import yaml, yaml.loader\n"
        "from PIL import Image\n"
        "from textual.widgets import Label, ListView, Static, Button\n",
        encoding="utf-8",
    )

    result = scan_project_imports(tmp_path)
    assert result.errors == []

    # Same-line duplicate top-level imports deduplicated
    assert len(result.locations["yaml"]) == 1
    assert result.locations["yaml"][0].file_path == "src/pkg/mod.py"
    assert result.locations["yaml"][0].line_number == 2
    assert result.locations["yaml"][0].module_name == "yaml"

    assert len(result.locations["PIL"]) == 1
    assert result.locations["PIL"][0].line_number == 3
    assert result.locations["PIL"][0].module_name == "PIL.Image"

    assert len(result.locations["textual"]) == 1
    assert result.locations["textual"][0].line_number == 4
    assert result.locations["textual"][0].module_name == "textual.widgets (Label, ListView, Static, ...)"


def test_scan_respects_extra_ignore_dirs(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("import requests\n", encoding="utf-8")
    mig = tmp_path / "migrations"
    mig.mkdir()
    (mig / "001.py").write_text("import alembic\n", encoding="utf-8")
    vendor = tmp_path / "vendor" / "sub"
    vendor.mkdir(parents=True)
    (vendor / "x.py").write_text("import vendored_pkg\n", encoding="utf-8")

    result = scan_project_imports(tmp_path, extra_ignore_dirs=["migrations", "vendor/*"])
    assert "requests" in result.imports
    assert "alembic" not in result.imports
    assert "vendored_pkg" not in result.imports
