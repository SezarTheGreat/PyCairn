"""Tests for pycairn.core.env_detector."""

from __future__ import annotations

from pathlib import Path

from conftest import create_fake_venv
from pycairn.core.env_detector import (
    detect_environments,
    format_size,
    get_directory_size,
    is_external_env,
    python_version_matches,
    read_pinned_python_version,
    resolve_venv_python,
)
from pycairn.core.models import EnvKind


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


def test_read_pinned_python_version(tmp_path: Path) -> None:
    assert read_pinned_python_version(tmp_path) is None

    pin = tmp_path / ".python-version"
    pin.write_text("# comment only\n   \n", encoding="utf-8")
    assert read_pinned_python_version(tmp_path) is None

    pin.write_text("\n# project pin\n  3.12.8  # pinned version\n", encoding="utf-8")
    assert read_pinned_python_version(tmp_path) == "3.12.8"


def test_python_version_matches() -> None:
    assert python_version_matches("3.12.8", "3.12") is True
    assert python_version_matches("3.12.8", "3.12.8") is True
    assert python_version_matches("3.12.8", "3.1") is False
    assert python_version_matches("3.15.3", "3.12") is False
    assert python_version_matches("3.12", "3.12.8") is False
    assert python_version_matches(None, "3.12") is False
    assert python_version_matches("3.12.8", None) is False


def test_format_size() -> None:
    assert format_size(None) == ""
    assert format_size(512) == "512 B"
    assert format_size(2048) == "2 KB"
    assert format_size(148 * 1024 * 1024) == "148 MB"
    assert format_size(int(1.2 * 1024**3)) == "1.2 GB"


def test_get_directory_size_nested_symlinks_and_missing(tmp_path: Path) -> None:
    assert get_directory_size(tmp_path / "does-not-exist") == 0

    root = tmp_path / "venv"
    nested = root / "lib" / "pkg"
    nested.mkdir(parents=True)
    (root / "a.bin").write_bytes(b"x" * 100)
    (nested / "b.bin").write_bytes(b"y" * 250)

    # Symlink should be skipped (not double-counted or looped)
    link_path = root / "loop"
    try:
        link_path.symlink_to(nested, target_is_directory=True)
    except OSError:
        # Windows without Developer Mode/admin may reject symlinks
        pass

    assert get_directory_size(root) == 350


def test_resolve_conda_python_windows_root(tmp_path: Path, monkeypatch) -> None:
    conda_dir = tmp_path / ".conda"
    (conda_dir / "conda-meta").mkdir(parents=True)
    root_py = conda_dir / "python.exe"
    root_py.write_text("", encoding="utf-8")

    monkeypatch.setattr("pycairn.core.env_detector.os.name", "nt")
    assert resolve_venv_python(conda_dir, is_conda=True) == root_py


def test_detect_local_conda_and_active_conda_prefix(tmp_path: Path, monkeypatch) -> None:
    import os

    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    proj = tmp_path / "proj"
    proj.mkdir()

    # Local .conda/ environment
    local_conda = proj / ".conda"
    (local_conda / "conda-meta").mkdir(parents=True)
    py_name = "python.exe" if os.name == "nt" else "bin/python"
    local_py = local_conda / py_name
    local_py.parent.mkdir(parents=True, exist_ok=True)
    local_py.write_text("", encoding="utf-8")

    # External active CONDA_PREFIX environment
    ext_conda = tmp_path / "conda_envs" / "ml-env"
    (ext_conda / "conda-meta").mkdir(parents=True)
    ext_py = ext_conda / py_name
    ext_py.parent.mkdir(parents=True, exist_ok=True)
    ext_py.write_text("", encoding="utf-8")

    monkeypatch.setenv("CONDA_PREFIX", str(ext_conda))
    monkeypatch.setenv("CONDA_DEFAULT_ENV", "ml-env")
    monkeypatch.setattr("pycairn.core.env_detector.probe_python_version", lambda p: "3.11.9")

    envs = detect_environments(proj)
    assert len(envs) == 2
    by_name = {e.name: e for e in envs}
    assert by_name["ml-env"].kind == EnvKind.CONDA
    assert by_name["ml-env"].is_active is True
    assert by_name[".conda"].kind == EnvKind.CONDA
    assert by_name[".conda"].is_active is False


def test_detect_poetry_envs_and_deduplication(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    proj = tmp_path / "myproj"
    proj.mkdir()
    (proj / "poetry.lock").write_text("", encoding="utf-8")

    poetry_env = tmp_path / "poetry-cache" / "myproj-py3.12"
    create_fake_venv(poetry_env, version="3.12.4", uv=False)
    in_proj_venv = proj / ".venv"
    create_fake_venv(in_proj_venv, version="3.12.4", uv=False)

    monkeypatch.setenv("VIRTUAL_ENV", str(poetry_env))
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.setattr("pycairn.core.env_detector.shutil.which", lambda name: "poetry" if name == "poetry" else None)

    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout=f"{poetry_env} (Activated)\n",
            stderr="",
        )

    monkeypatch.setattr("pycairn.core.env_detector.subprocess.run", fake_run)

    envs = detect_environments(proj)
    assert len(envs) == 2
    by_path = {e.path: e for e in envs}
    # Upgraded from generic VENV to POETRY and deduplicated
    assert by_path[poetry_env.resolve()].kind == EnvKind.POETRY
    assert by_path[poetry_env.resolve()].is_active is True
    # In-project .venv without uv in pyvenv.cfg inside a poetry project -> POETRY
    assert by_path[in_proj_venv.resolve()].kind == EnvKind.POETRY


def test_is_external_env(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    assert is_external_env(proj / ".venv", proj) is False
    assert is_external_env(tmp_path / "other" / "env", proj) is True
