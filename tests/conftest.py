"""Shared pytest fixtures for pyvessy tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


def create_fake_venv(venv_dir: Path, version: str = "3.12.4", uv: bool = True) -> Path:
    """Create a minimal fake virtual environment directory with pyvenv.cfg and python exe."""
    venv_dir.mkdir(parents=True, exist_ok=True)
    cfg_lines = [f"version_info = {version}"]
    if uv:
        cfg_lines.append("uv = 0.11.32")
    (venv_dir / "pyvenv.cfg").write_text("\n".join(cfg_lines) + "\n", encoding="utf-8")

    if os.name == "nt":
        py_exe = venv_dir / "Scripts" / "python.exe"
    else:
        py_exe = venv_dir / "bin" / "python"
    py_exe.parent.mkdir(parents=True, exist_ok=True)
    py_exe.write_text("", encoding="utf-8")
    return py_exe


@pytest.fixture(autouse=True)
def _disable_live_outdated_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent TUI tests from making real PyPI requests or slow disk scans."""
    monkeypatch.setattr("pyvessy.tui.app.check_outdated_packages", lambda pkgs, **kw: {})
    monkeypatch.setattr("pyvessy.tui.app.get_directory_size", lambda path: 0)


@pytest.fixture
def sample_project(tmp_path: Path) -> Path:
    """Create a sample Python project with src layout, pyproject.toml, and requirements.txt."""
    src_pkg = tmp_path / "src" / "myapp"
    src_pkg.mkdir(parents=True)
    (src_pkg / "__init__.py").write_text("", encoding="utf-8")
    (src_pkg / "main.py").write_text(
        "import os\n"
        "import sys\n"
        "import yaml\n"
        "import cv2\n"
        "import httpx\n"
        "from myapp import helpers\n"
        "from . import utils\n",
        encoding="utf-8",
    )
    (src_pkg / "helpers.py").write_text("import json\n", encoding="utf-8")
    (src_pkg / "utils.py").write_text("import pathlib\n", encoding="utf-8")

    (tmp_path / "pyproject.toml").write_text(
        '[project]\n'
        'name = "myapp"\n'
        'version = "0.1.0"\n'
        'dependencies = ["PyYAML>=6.0", "requests>=2.31"]\n',
        encoding="utf-8",
    )
    return tmp_path
