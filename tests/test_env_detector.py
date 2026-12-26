"""Tests for pyenvy.core.env_detector."""

from __future__ import annotations

from pathlib import Path

from conftest import create_fake_venv
from pyenvy.core.env_detector import detect_environments, resolve_venv_python
from pyenvy.core.models import EnvKind


def test_detect_local_venv(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    monkeypatch.delenv("CONDA_PREFIX", raising=False)

    venv_dir = tmp_path / ".venv"
    py_exe = create_fake_venv(venv_dir, version="3.12.4", uv=True)

    envs = detect_environments(tmp_path)
    assert len(envs) == 1
    assert envs[0].name == ".venv"
    assert envs[0].path == venv_dir.resolve()
    assert envs[0].python_executable == py_exe.resolve()
    assert envs[0].python_version == "3.12.4"
    assert envs[0].kind == EnvKind.UV
    assert envs[0].is_broken is False


def test_detect_active_virtual_env(tmp_path: Path, monkeypatch) -> None:
    venv_dir = tmp_path / "custom_env"
    create_fake_venv(venv_dir, version="3.11.9", uv=False)
    monkeypatch.setenv("VIRTUAL_ENV", str(venv_dir))

    envs = detect_environments(tmp_path)
    assert len(envs) == 1
    assert envs[0].is_active is True
    assert envs[0].kind == EnvKind.VENV


def test_detect_broken_venv(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    broken_dir = tmp_path / "venv"
    broken_dir.mkdir()
    (broken_dir / "pyvenv.cfg").write_text("version_info = 3.12.0\n", encoding="utf-8")

    assert resolve_venv_python(broken_dir) is None
    envs = detect_environments(tmp_path)
    assert len(envs) == 1
    assert envs[0].is_broken is True
