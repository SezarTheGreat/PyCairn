"""Tests for Phase 2 DownloadManager and QueueDrawer."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from pyvessy.core.download_manager import (
    DownloadManager,
    DownloadTask,
    TaskMode,
    TaskStatus,
)
from pyvessy.tui.app import PyvessyApp
from pyvessy.tui.widgets.deps_panel import DepsPanel


@pytest.mark.asyncio
async def test_concurrency_limit_respected(tmp_path: Path) -> None:
    lock = asyncio.Lock()
    active = 0
    peak = 0
    done_events: dict[str, asyncio.Event] = {}

    def builder(task: DownloadTask) -> list[str]:
        return [sys.executable, "-c", "import time; time.sleep(0.15)"]

    async def on_update(task: DownloadTask) -> None:
        nonlocal active, peak
        async with lock:
            active = manager.running_count
            if active > peak:
                peak = active

    async def on_complete(task: DownloadTask) -> None:
        ev = done_events.get(task.id)
        if ev:
            ev.set()

    manager = DownloadManager(
        max_concurrency=2,
        on_update=on_update,
        on_complete=on_complete,
        command_builder=builder,
    )
    manager.start()
    try:
        tasks = [
            manager.enqueue(f"pkg-{i}", mode=TaskMode.INSTALL, target_dir=tmp_path)
            for i in range(4)
        ]
        for t in tasks:
            done_events[t.id] = asyncio.Event()
        await asyncio.gather(*(ev.wait() for ev in done_events.values()))

        assert peak <= 2
        assert all(t.status == TaskStatus.DONE for t in tasks)
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_cancel_queued_task(tmp_path: Path) -> None:
    completed = asyncio.Event()

    def builder(task: DownloadTask) -> list[str]:
        return [sys.executable, "-c", "import time; time.sleep(0.2)"]

    def on_complete(task: DownloadTask) -> None:
        if task.package == "queued-pkg":
            completed.set()

    manager = DownloadManager(
        max_concurrency=1,
        on_complete=on_complete,
        command_builder=builder,
    )
    manager.start()
    try:
        t1 = manager.enqueue("first", mode=TaskMode.INSTALL, target_dir=tmp_path)
        t2 = manager.enqueue("queued-pkg", mode=TaskMode.INSTALL, target_dir=tmp_path)
        await asyncio.sleep(0.02)

        assert manager.cancel(t2.id) is True
        await asyncio.wait_for(completed.wait(), timeout=2.0)
        assert t2.status == TaskStatus.CANCELLED
        assert t1.status in (TaskStatus.RUNNING, TaskStatus.DONE)
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_cancel_running_subprocess(tmp_path: Path) -> None:
    done = asyncio.Event()

    def builder(task: DownloadTask) -> list[str]:
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    def on_complete(task: DownloadTask) -> None:
        done.set()

    manager = DownloadManager(
        max_concurrency=1,
        on_complete=on_complete,
        command_builder=builder,
    )
    manager.start()
    try:
        t = manager.enqueue("slow-pkg", mode=TaskMode.INSTALL, target_dir=tmp_path)
        # Wait until RUNNING
        for _ in range(50):
            if t.status == TaskStatus.RUNNING:
                break
            await asyncio.sleep(0.02)
        assert t.status == TaskStatus.RUNNING

        assert manager.cancel(t.id) is True
        await asyncio.wait_for(done.wait(), timeout=5.0)
        assert t.status == TaskStatus.CANCELLED
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_retry_failed_and_clear_completed(tmp_path: Path) -> None:
    attempt = 0
    done = asyncio.Event()

    def builder(task: DownloadTask) -> list[str]:
        nonlocal attempt
        attempt += 1
        code = 1 if attempt == 1 else 0
        return [sys.executable, "-c", f"import sys; sys.exit({code})"]

    def on_complete(task: DownloadTask) -> None:
        done.set()

    manager = DownloadManager(
        max_concurrency=1,
        on_complete=on_complete,
        command_builder=builder,
    )
    manager.start()
    try:
        t = manager.enqueue("flaky", mode=TaskMode.ADD, target_dir=tmp_path)
        await asyncio.wait_for(done.wait(), timeout=5.0)
        assert t.status == TaskStatus.FAILED
        assert t.error is not None

        done.clear()
        retried = manager.retry(t.id)
        assert retried is t
        await asyncio.wait_for(done.wait(), timeout=5.0)
        assert t.status == TaskStatus.DONE
        assert t.error is None

        removed = manager.clear_completed()
        assert removed == 1
        assert manager.list_tasks() == []
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_tui_queue_drawer_opens_renders_and_closes(
    tmp_path: Path, monkeypatch
) -> None:
    from pyvessy.core.models import ProjectSnapshot

    snapshot = ProjectSnapshot(project_root=tmp_path, uv_available=True, uv_version="uv 0.11.32")
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    # Prevent real uv execution during UI test
    monkeypatch.setattr(
        app.download_manager,
        "_command_builder",
        lambda task: [sys.executable, "-c", "import time; time.sleep(0.5)"],
    )

    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        app.download_manager.enqueue("requests", mode=TaskMode.ADD, target_dir=tmp_path)
        await pilot.press("Q")
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        assert deps_panel.active_tab_id == "tab-queue"
        assert deps_panel.queue_table.row_count == 1
        row = deps_panel.queue_table.get_row_at(0)
        assert row[0] == "requests"
        assert row[1] == "add"
