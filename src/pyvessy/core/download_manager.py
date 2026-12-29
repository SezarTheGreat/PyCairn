"""Background asyncio task queue for package installs, adds, and wheel downloads."""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import httpx

from pyvessy.core.pypi_index import fetch_package_detail, select_best_artifact

TaskCallback = Callable[["DownloadTask"], Awaitable[None] | None]
LogCallback = Callable[[str], Awaitable[None] | None]
CommandBuilder = Callable[["DownloadTask"], list[str]]


class TaskMode(str, Enum):
    """Supported background download/install operation modes."""

    ADD = "add"
    INSTALL = "install"
    DOWNLOAD_WHEEL = "wheel"
    INSTALL_PYTHON = "python"


class TaskStatus(str, Enum):
    """Lifecycle state of a DownloadTask."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


_TERMINAL_STATUSES = frozenset({TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.CANCELLED})


@dataclass(slots=True)
class DownloadTask:
    """Represents a single queued or completed package task."""

    id: str
    package: str
    version: str | None = None
    mode: TaskMode = TaskMode.INSTALL
    status: TaskStatus = TaskStatus.QUEUED
    bytes_downloaded: int = 0
    total_bytes: int = 0
    speed_bps: float = 0.0
    error: str | None = None
    output_path: Path | None = None
    target_dir: Path | None = None
    venv_python: Path | None = None
    python_install_dir: Path | None = None
    set_default_shim: bool = False

    @property
    def spec(self) -> str:
        return f"{self.package}=={self.version}" if self.version else self.package


async def _invoke(cb: Callable | None, arg: object) -> None:
    if cb is None:
        return
    res = cb(arg)
    if asyncio.iscoroutine(res):
        await res


def _default_build_command(task: DownloadTask) -> list[str]:
    uv_bin = shutil.which("uv")
    if not uv_bin:
        raise FileNotFoundError("`uv` executable not found on PATH.")
    if task.mode == TaskMode.ADD:
        return [uv_bin, "add", task.spec]
    if task.mode == TaskMode.INSTALL:
        if task.venv_python is None:
            raise ValueError("No virtual environment Python executable specified.")
        return [uv_bin, "pip", "install", "--python", str(task.venv_python), task.spec]
    if task.mode == TaskMode.INSTALL_PYTHON:
        cmd = [uv_bin, "python", "install", task.package]
        if task.set_default_shim:
            cmd.append("--default")
        return cmd
    raise NotImplementedError("Wheel download will be implemented in Phase 3.")


class DownloadManager:
    """Bounded-concurrency asyncio queue managing package mutations and downloads."""

    def __init__(
        self,
        max_concurrency: int = 2,
        on_update: TaskCallback | None = None,
        on_complete: TaskCallback | None = None,
        on_log: LogCallback | None = None,
        command_builder: CommandBuilder | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.max_concurrency = max(1, max_concurrency)
        self._on_update = on_update
        self._on_complete = on_complete
        self._on_log = on_log
        self._command_builder = command_builder or _default_build_command
        self._http_client = http_client

        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._tasks: dict[str, DownloadTask] = {}
        self._cancelled_ids: set[str] = set()
        self._active_procs: dict[str, asyncio.subprocess.Process] = {}
        self._active_runner_tasks: dict[str, asyncio.Task[None]] = {}
        self._workers: list[asyncio.Task[None]] = []
        self._started = False

    @property
    def running_count(self) -> int:
        return sum(1 for t in self._tasks.values() if t.status == TaskStatus.RUNNING)

    @property
    def queued_count(self) -> int:
        return sum(1 for t in self._tasks.values() if t.status == TaskStatus.QUEUED)

    def start(self) -> None:
        """Start the background worker pool (idempotent)."""
        if self._started:
            return
        self._started = True
        for idx in range(self.max_concurrency):
            worker = asyncio.create_task(self._worker_loop(), name=f"pyvessy-dl-{idx}")
            self._workers.append(worker)

    def list_tasks(self) -> list[DownloadTask]:
        """Return all tracked tasks in insertion order."""
        return list(self._tasks.values())

    def get_task(self, task_id: str) -> DownloadTask | None:
        return self._tasks.get(task_id)

    def enqueue(
        self,
        package: str,
        version: str | None = None,
        mode: TaskMode = TaskMode.INSTALL,
        target_dir: Path | None = None,
        venv_python: Path | None = None,
        python_install_dir: Path | None = None,
        set_default_shim: bool = False,
    ) -> DownloadTask:
        """Queue a new package task and return it immediately."""
        task = DownloadTask(
            id=uuid.uuid4().hex[:8],
            package=package,
            version=version,
            mode=mode,
            status=TaskStatus.QUEUED,
            target_dir=target_dir,
            venv_python=venv_python,
            python_install_dir=python_install_dir,
            set_default_shim=set_default_shim,
        )
        self._tasks[task.id] = task
        self._queue.put_nowait(task.id)
        self._schedule_callback(self._on_update, task)
        return task

    def cancel(self, task_id: str) -> bool:
        """Cancel a queued or running task cleanly."""
        task = self._tasks.get(task_id)
        if task is None or task.status in _TERMINAL_STATUSES:
            return False

        self._cancelled_ids.add(task_id)

        if task.status == TaskStatus.QUEUED:
            task.status = TaskStatus.CANCELLED
            task.error = None
            self._schedule_callback(self._on_update, task)
            self._schedule_callback(self._on_complete, task)
            return True

        proc = self._active_procs.get(task_id)
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        runner = self._active_runner_tasks.get(task_id)
        if runner is not None and not runner.done():
            runner.cancel()
        return True

    def retry(self, task_id: str) -> DownloadTask | None:
        """Re-queue a FAILED or CANCELLED task."""
        task = self._tasks.get(task_id)
        if task is None or task.status not in (TaskStatus.FAILED, TaskStatus.CANCELLED):
            return None
        self._cancelled_ids.discard(task_id)
        task.status = TaskStatus.QUEUED
        task.error = None
        task.bytes_downloaded = 0
        task.total_bytes = 0
        task.speed_bps = 0.0
        self._queue.put_nowait(task.id)
        self._schedule_callback(self._on_update, task)
        return task

    def clear_completed(self) -> int:
        """Remove all DONE, FAILED, and CANCELLED tasks from the tracker."""
        to_remove = [tid for tid, t in self._tasks.items() if t.status in _TERMINAL_STATUSES]
        for tid in to_remove:
            self._tasks.pop(tid, None)
            self._cancelled_ids.discard(tid)
        return len(to_remove)

    async def shutdown(self) -> None:
        """Terminate running subprocesses and cancel all worker tasks."""
        for proc in list(self._active_procs.values()):
            if proc.returncode is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

        runner_tasks = list(self._active_runner_tasks.values())
        for rtask in runner_tasks:
            if not rtask.done():
                rtask.cancel()
        if runner_tasks:
            await asyncio.gather(*runner_tasks, return_exceptions=True)

        for worker in self._workers:
            worker.cancel()

        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        self._active_procs.clear()
        self._active_runner_tasks.clear()
        self._started = False

    def _schedule_callback(self, cb: Callable | None, arg: object) -> None:
        if cb is None:
            return
        res = cb(arg)
        if asyncio.iscoroutine(res):
            asyncio.create_task(res)

    async def _worker_loop(self) -> None:
        while True:
            task_id = await self._queue.get()
            try:
                task = self._tasks.get(task_id)
                if task is None or task_id in self._cancelled_ids or task.status != TaskStatus.QUEUED:
                    continue
                await self._execute_task(task)
            finally:
                self._queue.task_done()

    async def _execute_task(self, task: DownloadTask) -> None:
        task.status = TaskStatus.RUNNING
        task.error = None
        await _invoke(self._on_update, task)

        runner_task = asyncio.create_task(self._run_task_body(task))
        self._active_runner_tasks[task.id] = runner_task
        try:
            await runner_task
        except asyncio.CancelledError:
            if not runner_task.done():
                runner_task.cancel()
                await asyncio.gather(runner_task, return_exceptions=True)
            task.status = TaskStatus.CANCELLED
            task.error = None
        except Exception as exc:
            if task.id in self._cancelled_ids:
                task.status = TaskStatus.CANCELLED
                task.error = None
            else:
                task.status = TaskStatus.FAILED
                task.error = str(exc)
        else:
            if task.id in self._cancelled_ids:
                task.status = TaskStatus.CANCELLED
                task.error = None
        finally:
            self._active_runner_tasks.pop(task.id, None)
            self._active_procs.pop(task.id, None)
            await _invoke(self._on_update, task)
            await _invoke(self._on_complete, task)

    async def _run_task_body(self, task: DownloadTask) -> None:
        if task.mode == TaskMode.DOWNLOAD_WHEEL:
            await self._execute_wheel_download(task)
            return

        cmd = self._command_builder(task)
        cwd = str(task.target_dir) if task.target_dir else None
        env: dict[str, str] | None = None
        if task.mode == TaskMode.INSTALL_PYTHON and task.python_install_dir is not None:
            task.python_install_dir.mkdir(parents=True, exist_ok=True)
            env = {**os.environ, "UV_PYTHON_INSTALL_DIR": str(task.python_install_dir)}
        await _invoke(self._on_log, f"$ {' '.join(cmd)}")

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        self._active_procs[task.id] = proc

        try:
            if proc.stdout is not None:
                while True:
                    raw_line = await proc.stdout.readline()
                    if not raw_line:
                        break
                    line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                    if line:
                        await _invoke(self._on_log, line)

            rc = await proc.wait()
        except asyncio.CancelledError:
            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except (asyncio.TimeoutError, ProcessLookupError):
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
            raise

        if task.id in self._cancelled_ids:
            task.status = TaskStatus.CANCELLED
            return

        if rc == 0:
            task.status = TaskStatus.DONE
            await _invoke(self._on_log, f"[done] {task.mode.value} {task.spec}")
        else:
            task.status = TaskStatus.FAILED
            task.error = f"Exited with code {rc}"
            await _invoke(self._on_log, f"[failed (exit {rc})] {task.mode.value} {task.spec}")

    async def _execute_wheel_download(self, task: DownloadTask) -> None:
        """Stream a wheel or sdist from PyPI with throttled progress and SHA-256 verification."""
        detail = await fetch_package_detail(
            task.package,
            version=task.version,
            client=self._http_client,
        )
        if detail.error:
            task.status = TaskStatus.FAILED
            task.error = detail.error
            await _invoke(self._on_log, f"[error] {detail.error}")
            return

        artifact = select_best_artifact(detail.urls)
        if artifact is None:
            task.status = TaskStatus.FAILED
            task.error = f"No downloadable wheel or sdist found for {task.spec}."
            await _invoke(self._on_log, f"[error] {task.error}")
            return

        url = str(artifact["url"])
        filename = str(artifact["filename"])
        expected_sha = (
            str(artifact.get("digests", {}).get("sha256") or "").strip().lower()
            if isinstance(artifact.get("digests"), dict)
            else ""
        )

        base_dir = task.target_dir or Path.cwd()
        wheels_dir = base_dir / "wheels"
        wheels_dir.mkdir(parents=True, exist_ok=True)
        final_path = wheels_dir / filename
        part_path = wheels_dir / f"{filename}.part"

        await _invoke(self._on_log, f"Downloading {filename}...")
        hasher = hashlib.sha256()
        owns_client = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=60.0, follow_redirects=True)
        start_time = time.monotonic()
        last_emit = start_time

        try:
            async with client.stream("GET", url, follow_redirects=True) as resp:
                resp.raise_for_status()
                content_len = resp.headers.get("content-length")
                if content_len and content_len.isdigit():
                    task.total_bytes = int(content_len)
                elif isinstance(artifact.get("size"), int):
                    task.total_bytes = artifact["size"]

                with part_path.open("wb") as fh:
                    async for chunk in resp.aiter_bytes(chunk_size=65536):
                        if task.id in self._cancelled_ids:
                            raise asyncio.CancelledError()
                        fh.write(chunk)
                        hasher.update(chunk)
                        task.bytes_downloaded += len(chunk)
                        now = time.monotonic()
                        elapsed = max(now - start_time, 0.001)
                        task.speed_bps = task.bytes_downloaded / elapsed
                        if (now - last_emit) >= 0.1:
                            last_emit = now
                            await _invoke(self._on_update, task)
        except asyncio.CancelledError:
            part_path.unlink(missing_ok=True)
            raise
        except Exception:
            part_path.unlink(missing_ok=True)
            raise
        finally:
            if owns_client:
                await client.aclose()

        actual_sha = hasher.hexdigest().lower()
        if expected_sha and actual_sha != expected_sha:
            part_path.unlink(missing_ok=True)
            task.status = TaskStatus.FAILED
            task.error = (
                f"SHA-256 mismatch (expected {expected_sha[:12]}..., got {actual_sha[:12]}...)"
            )
            await _invoke(self._on_log, f"[error] {filename}: {task.error}")
            return

        os.replace(part_path, final_path)
        task.output_path = final_path
        task.status = TaskStatus.DONE
        await _invoke(self._on_log, f"[done] Saved {final_path}")
