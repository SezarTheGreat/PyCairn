"""Tests for pycairn.core.config."""

from __future__ import annotations

from pathlib import Path

import pytest

from pycairn.core.config import (
    add_ignored_unused_package,
    load_config,
    remove_ignored_unused_package,
)


def test_config_precedence_pycairn_toml_over_pyproject(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pycairn]\n'
        'ignore_unused = ["Ruff"]\n'
        'ignore_dirs = ["migrations"]\n'
        'check_outdated = false\n',
        encoding="utf-8",
    )
    cfg_py = load_config(tmp_path)
    assert cfg_py.source == "pyproject.toml"
    assert cfg_py.ignore_unused == ["ruff"]
    assert cfg_py.ignore_dirs == ["migrations"]
    assert cfg_py.check_outdated is False

    (tmp_path / ".pycairn.toml").write_text(
        'ignore_unused = ["PyTest_Asyncio", "pytest-asyncio", "MyPy"]\n'
        'check_outdated = true\n',
        encoding="utf-8",
    )
    cfg_local = load_config(tmp_path)
    assert cfg_local.source == ".pycairn.toml"
    assert cfg_local.ignore_unused == ["pytest-asyncio", "mypy"]
    assert cfg_local.check_outdated is True


def test_config_malformed_toml_falls_back_with_warning(tmp_path: Path) -> None:
    (tmp_path / ".pycairn.toml").write_text("ignore_unused = [broken\n", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.ignore_unused == []
    assert cfg.check_outdated is True
    assert cfg.warning is not None
    assert "Invalid TOML" in cfg.warning


def test_add_ignored_unused_package_preserves_and_seeds(tmp_path: Path) -> None:
    # Seeds from [tool.pycairn] without modifying pyproject.toml
    pyproject = tmp_path / "pyproject.toml"
    original_pyproject = (
        '[project]\nname = "demo"\n\n'
        '[tool.pycairn]\nignore_dirs = ["vendor"]\ncheck_outdated = false\n'
    )
    pyproject.write_text(original_pyproject, encoding="utf-8")

    cfg_path = add_ignored_unused_package(tmp_path, "PyTest_Asyncio")
    assert cfg_path == tmp_path / ".pycairn.toml"
    assert pyproject.read_text(encoding="utf-8") == original_pyproject

    cfg = load_config(tmp_path)
    assert cfg.ignore_unused == ["pytest-asyncio"]
    assert cfg.ignore_dirs == ["vendor"]
    assert cfg.check_outdated is False

    # Appending another package preserves existing keys and deduplicates
    add_ignored_unused_package(tmp_path, "Ruff")
    add_ignored_unused_package(tmp_path, "pytest-asyncio")
    cfg2 = load_config(tmp_path)
    assert cfg2.ignore_unused == ["pytest-asyncio", "ruff"]
    assert cfg2.ignore_dirs == ["vendor"]
    assert cfg2.check_outdated is False


def test_add_ignored_unused_package_refuses_malformed_file(tmp_path: Path) -> None:
    (tmp_path / ".pycairn.toml").write_text("ignore_unused = [oops\n", encoding="utf-8")
    with pytest.raises(ValueError, match="malformed"):
        add_ignored_unused_package(tmp_path, "ruff")


def test_remove_ignored_unused_package(tmp_path: Path) -> None:
    add_ignored_unused_package(tmp_path, "pytest-asyncio")
    add_ignored_unused_package(tmp_path, "ruff")
    remove_ignored_unused_package(tmp_path, "Ruff")
    cfg = load_config(tmp_path)
    assert cfg.ignore_unused == ["pytest-asyncio"]
