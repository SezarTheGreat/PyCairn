"""Tests for pyenvy.core.env_manager."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from pyenvy.core.env_manager import (
    build_activated_subshell_env,
    delete_venv,
    get_activate_command,
    get_activated_subshell_command,
    run_uv_command,
)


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
