"""Tests for Phase 3 wheel/sdist selection, streaming download, and SHA-256 verification."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import httpx
import pytest

from pyvessy.core.download_manager import DownloadManager, TaskMode, TaskStatus
from pyvessy.core.pypi_index import select_best_artifact


def test_select_best_artifact_priority() -> None:
    sdist = {
        "filename": "demo-1.0.0.tar.gz",
        "packagetype": "sdist",
        "url": "https://files.example/demo-1.0.0.tar.gz",
    }
    linux_whl = {
        "filename": "demo-1.0.0-cp312-cp312-manylinux_2_17_x86_64.whl",
        "packagetype": "bdist_wheel",
        "url": "https://files.example/demo-linux.whl",
    }
    win_whl = {
        "filename": "demo-1.0.0-cp312-cp312-win_amd64.whl",
        "packagetype": "bdist_wheel",
        "url": "https://files.example/demo-win.whl",
    }
    any_whl = {
        "filename": "demo-1.0.0-py3-none-any.whl",
        "packagetype": "bdist_wheel",
        "url": "https://files.example/demo-any.whl",
    }
    yanked_any = {
        "filename": "demo-1.0.1-py3-none-any.whl",
        "packagetype": "bdist_wheel",
        "url": "https://files.example/demo-yanked.whl",
        "yanked": True,
    }

    # Universal wheel beats platform wheel and sdist (yanked skipped)
    picked = select_best_artifact(
        [yanked_any, sdist, linux_whl, win_whl, any_whl],
        platform_system="Windows",
        machine="AMD64",
    )
    assert picked is any_whl

    # Platform wheel beats wrong-OS wheel and sdist
    picked_win = select_best_artifact(
        [sdist, linux_whl, win_whl],
        platform_system="Windows",
        machine="AMD64",
    )
    assert picked_win is win_whl

    # Fallback to sdist when no matching wheel exists
    picked_sdist = select_best_artifact(
        [sdist, linux_whl],
        platform_system="Windows",
        machine="AMD64",
    )
    assert picked_sdist is sdist


@pytest.mark.asyncio
async def test_wheel_download_success_and_sha256(tmp_path: Path) -> None:
    payload_bytes = b"wheel-binary-chunk-" * 5000
    sha256 = hashlib.sha256(payload_bytes).hexdigest()
    filename = "demo-1.0.0-py3-none-any.whl"
    done = asyncio.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/pypi/demo/json":
            return httpx.Response(
                200,
                json={
                    "info": {"name": "demo", "version": "1.0.0"},
                    "releases": {"1.0.0": [{"yanked": False}]},
                    "urls": [
                        {
                            "filename": filename,
                            "packagetype": "bdist_wheel",
                            "url": f"https://files.example/{filename}",
                            "size": len(payload_bytes),
                            "digests": {"sha256": sha256},
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            headers={"Content-Length": str(len(payload_bytes))},
            content=payload_bytes,
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        manager = DownloadManager(
            max_concurrency=1,
            on_complete=lambda t: done.set(),
            http_client=client,
        )
        manager.start()
        try:
            task = manager.enqueue("demo", mode=TaskMode.DOWNLOAD_WHEEL, target_dir=tmp_path)
            await asyncio.wait_for(done.wait(), timeout=5.0)

            assert task.status == TaskStatus.DONE
            assert task.bytes_downloaded == len(payload_bytes)
            assert task.total_bytes == len(payload_bytes)
            assert task.output_path == tmp_path / "wheels" / filename
            assert task.output_path.read_bytes() == payload_bytes
            assert not (tmp_path / "wheels" / f"{filename}.part").exists()
        finally:
            await manager.shutdown()


@pytest.mark.asyncio
async def test_wheel_download_sha256_mismatch_deletes_part(tmp_path: Path) -> None:
    payload_bytes = b"corrupted-wheel-bytes"
    filename = "bad-1.0.0-py3-none-any.whl"
    done = asyncio.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/pypi/bad/json":
            return httpx.Response(
                200,
                json={
                    "info": {"name": "bad", "version": "1.0.0"},
                    "releases": {"1.0.0": [{"yanked": False}]},
                    "urls": [
                        {
                            "filename": filename,
                            "packagetype": "bdist_wheel",
                            "url": f"https://files.example/{filename}",
                            "digests": {"sha256": "0" * 64},
                        }
                    ],
                },
            )
        return httpx.Response(200, content=payload_bytes)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        manager = DownloadManager(
            max_concurrency=1,
            on_complete=lambda t: done.set(),
            http_client=client,
        )
        manager.start()
        try:
            task = manager.enqueue("bad", mode=TaskMode.DOWNLOAD_WHEEL, target_dir=tmp_path)
            await asyncio.wait_for(done.wait(), timeout=5.0)

            assert task.status == TaskStatus.FAILED
            assert task.error is not None and "SHA-256" in task.error
            assert not (tmp_path / "wheels" / filename).exists()
            assert not (tmp_path / "wheels" / f"{filename}.part").exists()
        finally:
            await manager.shutdown()


@pytest.mark.asyncio
async def test_wheel_download_cancel_cleans_up_part(tmp_path: Path) -> None:
    filename = "slow-1.0.0-py3-none-any.whl"
    chunk_written = asyncio.Event()
    done = asyncio.Event()

    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"a" * 65536
            chunk_written.set()
            await asyncio.sleep(30)
            yield b"b" * 65536

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/pypi/slow/json":
            return httpx.Response(
                200,
                json={
                    "info": {"name": "slow", "version": "1.0.0"},
                    "releases": {"1.0.0": [{"yanked": False}]},
                    "urls": [
                        {
                            "filename": filename,
                            "packagetype": "bdist_wheel",
                            "url": f"https://files.example/{filename}",
                            "size": 131072,
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            headers={"Content-Length": "131072"},
            stream=SlowStream(),
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        manager = DownloadManager(
            max_concurrency=1,
            on_complete=lambda t: done.set(),
            http_client=client,
        )
        manager.start()
        try:
            task = manager.enqueue("slow", mode=TaskMode.DOWNLOAD_WHEEL, target_dir=tmp_path)
            await asyncio.wait_for(chunk_written.wait(), timeout=5.0)
            await asyncio.sleep(0.05)

            assert manager.cancel(task.id) is True
            await asyncio.wait_for(done.wait(), timeout=5.0)

            assert task.status == TaskStatus.CANCELLED
            assert not (tmp_path / "wheels" / filename).exists()
            assert not (tmp_path / "wheels" / f"{filename}.part").exists()
        finally:
            await manager.shutdown()
