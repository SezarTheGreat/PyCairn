"""Tests for Global Python Version Manager & Custom-Directory Downloader."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from pyvessy.core.download_manager import DownloadManager, DownloadTask, TaskMode, TaskStatus
from pyvessy.core.env_manager import CommandResult
from pyvessy.core.models import ProjectSnapshot, PythonVersionInfo
from pyvessy.core.python_manager import (
    install_python,
    load_python_user_config,
    save_python_custom_dir,
    uninstall_python,
    validate_download_dir,
)
from pyvessy.tui.app import PyvessyApp
from pyvessy.tui.python_download_modal import PythonDownloadModal


def test_config_roundtrip_persistence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_file = tmp_path / ".config" / "pyvessy" / "config.toml"
    monkeypatch.setattr("pyvessy.core.python_manager.get_user_config_path", lambda: cfg_file)

    d1 = tmp_path / "py_custom_1"
    d2 = tmp_path / "py_custom_2"
    save_python_custom_dir(d1, set_as_default=False)
    save_python_custom_dir(d2, set_as_default=True)

    cfg = load_python_user_config()
    assert cfg.default_download_dir == d2
    assert d1 in cfg.custom_dirs
    assert d2 in cfg.custom_dirs


def test_validate_download_dir(tmp_path: Path) -> None:
    existing = tmp_path / "exists"
    existing.mkdir()
    missing = tmp_path / "new_dir"
    f = tmp_path / "file.txt"
    f.write_text("x", encoding="utf-8")

    p1, s1 = validate_download_dir(str(existing))
    assert p1 == existing and s1 == "Exists"

    p2, s2 = validate_download_dir(str(missing))
    assert p2 == missing and s2 == "Will create directory"

    p3, s3 = validate_download_dir(str(f))
    assert p3 is None and "file" in s3.lower()


@pytest.mark.asyncio
async def test_install_python_creates_dir_and_passes_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.toml"
    monkeypatch.setattr("pyvessy.core.python_manager.get_user_config_path", lambda: cfg_file)

    captured: dict = {}

    async def fake_run(args, cwd=None, extra_env=None, on_output=None):
        captured["args"] = args
        captured["extra_env"] = extra_env
        return CommandResult(command=["uv", *args], returncode=0), ""

    monkeypatch.setattr("pyvessy.core.python_manager._run_uv_env", fake_run)

    custom_dir = tmp_path / "my_pythons"
    assert not custom_dir.exists()

    res = await install_python("3.13", target_dir=custom_dir, set_default_shim=True)
    assert res.returncode == 0
    assert custom_dir.is_dir()
    assert captured["args"] == ["python", "install", "3.13", "--default"]
    assert captured["extra_env"] == {"UV_PYTHON_INSTALL_DIR": str(custom_dir)}

    cfg = load_python_user_config()
    assert custom_dir in cfg.custom_dirs


@pytest.mark.asyncio
async def test_uninstall_python_refuses_non_managed(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    async def fake_run(*args, **kwargs):
        nonlocal called
        called = True
        return CommandResult(command=[], returncode=0), ""

    monkeypatch.setattr("pyvessy.core.python_manager._run_uv_env", fake_run)

    logs: list[str] = []
    res = await uninstall_python("3.12.4", is_managed=False, on_output=logs.append)
    assert res.returncode == 1
    assert called is False
    assert any("refusing" in line.lower() for line in logs)


@pytest.mark.asyncio
async def test_download_manager_install_python_exec_and_cancel(tmp_path: Path) -> None:
    done = asyncio.Event()

    def builder(task: DownloadTask) -> list[str]:
        return [sys.executable, "-c", "import time; time.sleep(0.05)"]

    def on_complete(task: DownloadTask) -> None:
        done.set()

    manager = DownloadManager(max_concurrency=1, on_complete=on_complete, command_builder=builder)
    manager.start()
    try:
        custom_dir = tmp_path / "dl_py"
        t = manager.enqueue(
            "3.13",
            mode=TaskMode.INSTALL_PYTHON,
            target_dir=tmp_path,
            python_install_dir=custom_dir,
            set_default_shim=False,
        )
        await asyncio.wait_for(done.wait(), timeout=5.0)
        assert t.status == TaskStatus.DONE
        assert custom_dir.is_dir()
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_tui_python_download_modal_enqueue_and_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.toml"
    monkeypatch.setattr("pyvessy.core.python_manager.get_user_config_path", lambda: cfg_file)
    monkeypatch.setattr(
        "pyvessy.tui.app.get_default_python_dir",
        AsyncMock(return_value=tmp_path / "default_py"),
    )

    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        python_versions=[
            PythonVersionInfo(
                key="cpython-3.13",
                version="3.13",
                implementation="cpython",
                path=None,
                installed=False,
            )
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    monkeypatch.setattr(
        app.download_manager,
        "_command_builder",
        lambda task: [sys.executable, "-c", "import time; time.sleep(0.2)"],
    )

    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("2")
        await pilot.press("i")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert isinstance(app.screen, PythonDownloadModal)
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1

        # Re-open, submit, verify queued as INSTALL_PYTHON
        await pilot.press("i")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, PythonDownloadModal)
        await pilot.click("#ok-btn")
        await pilot.pause()
        assert len(app.screen_stack) == 1
        tasks = app.download_manager.list_tasks()
        assert len(tasks) == 1
        assert tasks[0].mode == TaskMode.INSTALL_PYTHON
        assert tasks[0].package == "3.13"
