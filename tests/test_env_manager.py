"""Tests for pyvessy.core.env_manager."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from pyvessy.core.env_manager import (
    CommandResult,
    build_activated_subshell_env,
    clean_uv_cache,
    declare_package,
    delete_venv,
    export_requirements,
    get_activate_command,
    get_activated_subshell_command,
    lock_project,
    pin_package_version,
    pin_python_version,
    prune_uv_cache,
    run_uv_command,
    sync_environment,
)
from pyvessy.core.models import EnvKind
from pyvessy.core.python_versions import format_uv_version


def test_activate_command_and_subshell_env(tmp_path: Path) -> None:
    venv_dir = tmp_path / "path with spaces" / ".venv"
    cmd = get_activate_command(venv_dir)
    if os.name == "nt":
        assert cmd.startswith('& "')
        assert "Activate.ps1" in cmd
    else:
        assert cmd.startswith('source "')

    sub_cmd = get_activated_subshell_command(venv_dir)
    if os.name == "nt" and ("pwsh" in sub_cmd[0].lower() or "powershell" in sub_cmd[0].lower()):
        assert "-NoExit" in sub_cmd
        assert "Activate.ps1" in sub_cmd[-1]

    sub_env = build_activated_subshell_env(venv_dir)
    assert sub_env["VIRTUAL_ENV"] == str(venv_dir)
    assert "PYTHONHOME" not in sub_env


@pytest.mark.asyncio
async def test_delete_venv_refuses_non_venv(tmp_path: Path) -> None:
    non_venv = tmp_path / "not_a_venv"
    non_venv.mkdir()
    lines: list[str] = []
    res = await delete_venv(non_venv, on_output=lines.append)
    assert res.returncode == 1
    assert non_venv.exists()
    assert any("pyvenv.cfg not found" in line for line in lines)


@pytest.mark.asyncio
async def test_delete_venv_removes_valid_venv(tmp_path: Path) -> None:
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    (venv_dir / "pyvenv.cfg").write_text("version = 3.12\n", encoding="utf-8")
    res = await delete_venv(venv_dir)
    assert res.returncode == 0
    assert not venv_dir.exists()


@pytest.mark.asyncio
async def test_run_uv_command_missing_uv(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("shutil.which", lambda _: None)
    lines: list[str] = []
    res = await run_uv_command(["--version"], cwd=tmp_path, on_output=lines.append)
    assert res.returncode == 127
    assert any("not found" in line for line in lines)


def test_format_uv_version() -> None:
    assert format_uv_version("uv 0.11.32 (3010295ae 2026-07-23 x86_64-pc-windows-msvc)") == "uv 0.11.32"
    assert format_uv_version("uv 0.5.1") == "uv 0.5.1"


@pytest.mark.asyncio
async def test_declare_package_pyproject(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    calls: list[list[str]] = []

    async def fake_run_uv(args: list[str], cwd: Path, on_output=None) -> CommandResult:
        calls.append(args)
        return CommandResult(command=["uv", *args], returncode=0)

    monkeypatch.setattr("pyvessy.core.env_manager.run_uv_command", fake_run_uv)
    res = await declare_package(tmp_path, "pillow", installed_version="13.0.0")
    assert res.returncode == 0
    assert calls == [["add", "pillow"]]


@pytest.mark.asyncio
async def test_declare_package_requirements_txt(tmp_path: Path) -> None:
    req = tmp_path / "requirements.txt"
    req.write_text("requests>=2.31\n", encoding="utf-8")
    res = await declare_package(tmp_path, "pillow", installed_version="13.0.0")
    assert res.returncode == 0
    assert req.read_text(encoding="utf-8") == "requests>=2.31\npillow==13.0.0\n"


@pytest.mark.asyncio
async def test_declare_package_no_manifest(tmp_path: Path) -> None:
    lines: list[str] = []
    res = await declare_package(tmp_path, "pillow", on_output=lines.append)
    assert res.returncode == 1
    assert any("No pyproject.toml or requirements.txt" in line for line in lines)


@pytest.mark.asyncio
async def test_pin_package_version_pyproject_and_requirements(tmp_path: Path, monkeypatch) -> None:
    # 1. pyproject.toml path -> uv add pkg==ver
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "demo"\n', encoding="utf-8")
    calls: list[list[str]] = []

    async def fake_run_uv(args: list[str], cwd: Path, on_output=None) -> CommandResult:
        calls.append(args)
        return CommandResult(command=["uv", *args], returncode=0)

    monkeypatch.setattr("pyvessy.core.env_manager.run_uv_command", fake_run_uv)
    res = await pin_package_version(tmp_path, None, "pillow", "13.0.0")
    assert res.returncode == 0
    assert calls == [["add", "pillow==13.0.0"]]

    # 2. requirements.txt path -> updates existing matching requirement in-place
    pyproject.unlink()
    req = tmp_path / "requirements.txt"
    req.write_text("requests>=2.31\nPillow>=10.0\n", encoding="utf-8")
    res_req = await pin_package_version(tmp_path, None, "pillow", "13.0.0")
    assert res_req.returncode == 0
    assert req.read_text(encoding="utf-8") == "requests>=2.31\npillow==13.0.0\n"


@pytest.mark.asyncio
async def test_pin_python_version(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    async def fake_run_uv(args: list[str], cwd: Path, on_output=None) -> CommandResult:
        calls.append(args)
        return CommandResult(command=["uv", *args], returncode=0)

    monkeypatch.setattr("pyvessy.core.env_manager.run_uv_command", fake_run_uv)
    res = await pin_python_version(tmp_path, "3.13.15")
    assert res.returncode == 0
    assert calls == [["python", "pin", "3.13.15"]]


@pytest.mark.asyncio
async def test_sync_environment_pyproject_requirements_and_none(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    async def fake_run_uv(args: list[str], cwd: Path, on_output=None) -> CommandResult:
        calls.append(args)
        return CommandResult(command=["uv", *args], returncode=0)

    monkeypatch.setattr("pyvessy.core.env_manager.run_uv_command", fake_run_uv)
    py_exe = tmp_path / ".venv" / "Scripts" / "python.exe"

    # No manifest -> error
    res_none = await sync_environment(tmp_path, py_exe)
    assert res_none.returncode == 1
    assert calls == []

    # requirements.txt only -> uv pip install -r requirements.txt
    req = tmp_path / "requirements.txt"
    req.write_text("requests>=2.31\n", encoding="utf-8")
    res_req = await sync_environment(tmp_path, py_exe)
    assert res_req.returncode == 0
    assert calls[-1] == ["pip", "install", "--python", str(py_exe), "-r", "requirements.txt"]

    # pyproject.toml -> uv sync
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    res_py = await sync_environment(tmp_path, py_exe)
    assert res_py.returncode == 0
    assert calls[-1] == ["sync"]


@pytest.mark.asyncio
async def test_export_requirements_uv_export_and_freeze_lf(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    async def fake_run_uv(args: list[str], cwd: Path, on_output=None) -> CommandResult:
        calls.append(args)
        if args[0] == "pip" and args[1] == "freeze" and on_output is not None:
            await on_output("$ uv pip freeze")
            await on_output("packaging==26.4")
            await on_output("rich==15.0.0")
            await on_output("[done]")
        return CommandResult(command=["uv", *args], returncode=0)

    monkeypatch.setattr("pyvessy.core.env_manager.run_uv_command", fake_run_uv)
    py_exe = tmp_path / "python.exe"
    out = tmp_path / "requirements.txt"

    # Without uv.lock -> pip freeze written as UTF-8 LF
    res_freeze = await export_requirements(tmp_path, py_exe, out)
    assert res_freeze.returncode == 0
    assert calls[-1] == ["pip", "freeze", "--python", str(py_exe)]
    raw = out.read_bytes()
    assert b"\r\n" not in raw
    assert raw.decode("utf-8") == "packaging==26.4\nrich==15.0.0\n"

    # With pyproject.toml + uv.lock -> uv export --no-hashes -o <file>
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    (tmp_path / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    res_exp = await export_requirements(tmp_path, py_exe, out)
    assert res_exp.returncode == 0
    assert calls[-1] == ["export", "--no-hashes", "-o", str(out)]


@pytest.mark.asyncio
async def test_lock_project_with_and_without_pyproject(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    async def fake_run_uv(args: list[str], cwd: Path, on_output=None) -> CommandResult:
        calls.append(args)
        return CommandResult(command=["uv", *args], returncode=0)

    monkeypatch.setattr("pyvessy.core.env_manager.run_uv_command", fake_run_uv)

    res_missing = await lock_project(tmp_path)
    assert res_missing.returncode == 1
    assert calls == []

    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    res_ok = await lock_project(tmp_path)
    assert res_ok.returncode == 0
    assert calls == [["lock"]]


@pytest.mark.asyncio
async def test_prune_and_clean_uv_cache(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    async def fake_run_uv(args: list[str], cwd: Path, on_output=None) -> CommandResult:
        calls.append(args)
        return CommandResult(command=["uv", *args], returncode=0)

    monkeypatch.setattr("pyvessy.core.env_manager.run_uv_command", fake_run_uv)
    assert (await prune_uv_cache(tmp_path)).returncode == 0
    assert (await clean_uv_cache(tmp_path)).returncode == 0
    assert calls == [["cache", "prune"], ["cache", "clean"]]


@pytest.mark.asyncio
async def test_delete_venv_refuses_external_conda_and_poetry(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()

    ext_conda = tmp_path / "conda_envs" / "shared"
    (ext_conda / "conda-meta").mkdir(parents=True)
    lines: list[str] = []
    res_conda = await delete_venv(ext_conda, on_output=lines.append, project_root=proj)
    assert res_conda.returncode == 1
    assert ext_conda.exists()
    assert any("external" in line.lower() for line in lines)

    ext_poetry = tmp_path / "poetry_cache" / "proj-py312"
    ext_poetry.mkdir(parents=True)
    (ext_poetry / "pyvenv.cfg").write_text("version = 3.12\n", encoding="utf-8")
    res_poetry = await delete_venv(ext_poetry, project_root=proj)
    assert res_poetry.returncode == 1
    assert ext_poetry.exists()


def test_get_activate_command_conda_and_poetry(tmp_path: Path) -> None:
    conda_dir = tmp_path / "ml-env"
    assert get_activate_command(conda_dir, kind=EnvKind.CONDA, name="ml-env") == "conda activate ml-env"
    local_conda = tmp_path / ".conda"
    assert "conda activate" in get_activate_command(local_conda, kind=EnvKind.CONDA, name=".conda")

    poetry_dir = tmp_path / "proj-py312"
    poetry_cmd = get_activate_command(poetry_dir, kind=EnvKind.POETRY, name="proj-py312")
    assert "Activate.ps1" in poetry_cmd or "activate" in poetry_cmd
