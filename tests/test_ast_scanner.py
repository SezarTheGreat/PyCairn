"""Tests for pyenvy.core.ast_scanner."""

from __future__ import annotations

from pathlib import Path

from pyenvy.core.ast_scanner import discover_local_modules, scan_project_imports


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
