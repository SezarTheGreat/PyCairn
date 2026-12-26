"""Tests for pyenvy.core.env_manager."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from pyenvy.core.env_manager import (
    CommandResult,
    build_activated_subshell_env,
    declare_package,
    delete_venv,
    get_activate_command,
    get_activated_subshell_command,
    pin_package_version,
    run_uv_command,
)
from pyenvy.core.python_versions import format_uv_version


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

    monkeypatch.setattr("pyenvy.core.env_manager.run_uv_command", fake_run_uv)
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

    monkeypatch.setattr("pyenvy.core.env_manager.run_uv_command", fake_run_uv)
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
