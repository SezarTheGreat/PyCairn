"""Tests for PyPI Package Browser Phase 1 (`pypi_index` and `PyPIBrowserModal`)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import httpx
import pytest

from pycairn.core.pypi_index import (
    SIMPLE_ACCEPT_HEADER,
    PackageDetail,
    clear_index_memory_cache,
    fetch_package_detail,
    search_packages,
    sync_index,
)
from pycairn.tui.app import PycairnApp
from pycairn.tui.pypi_browser_modal import PyPIBrowserModal


@pytest.mark.asyncio
async def test_sync_index_fetches_and_respects_24h_ttl(tmp_path: Path) -> None:
    clear_index_memory_cache()
    cache_file = tmp_path / "pypi_names.txt"
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.headers.get("accept") == SIMPLE_ACCEPT_HEADER
        return httpx.Response(
            200,
            json={"projects": [{"name": "httpx"}, {"name": "rich"}, {"name": "textual"}]},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        path = await sync_index(force=False, cache_path=cache_file, client=client)
        assert path == cache_file
        assert calls == 1
        assert cache_file.read_text(encoding="utf-8").splitlines() == ["httpx", "rich", "textual"]

        # Fresh cache (< 24h) skips network fetch
        await sync_index(force=False, cache_path=cache_file, client=client)
        assert calls == 1

        # force=True triggers refresh
        await sync_index(force=True, cache_path=cache_file, client=client)
        assert calls == 2

        # Expired cache (> 24h) triggers refresh
        old_mtime = time.time() - (25 * 60 * 60)
        os.utime(cache_file, (old_mtime, old_mtime))
        await sync_index(force=False, cache_path=cache_file, client=client)
        assert calls == 3


def test_search_packages_ranking(tmp_path: Path) -> None:
    clear_index_memory_cache()
    cache_file = tmp_path / "pypi_names.txt"
    cache_file.write_text(
        "\n".join(
            [
                "my-http-tool",
                "httpx",
                "http",
                "httpcore",
                "aiohttp",
                "httpx-ws",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    assert search_packages("", cache_path=cache_file) == []
    assert search_packages("   ", cache_path=cache_file) == []

    results = search_packages("http", limit=10, cache_path=cache_file)
    assert results[0] == "http"  # exact
    assert results[1:4] == ["httpx", "httpcore", "httpx-ws"]  # prefix (by length/alpha)
    assert set(results[4:]) == {"aiohttp", "my-http-tool"}  # substring

    assert len(search_packages("http", limit=2, cache_path=cache_file)) == 2


@pytest.mark.asyncio
async def test_fetch_package_detail_success_and_404() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/pypi/httpx/json":
            return httpx.Response(
                200,
                json={
                    "info": {
                        "name": "httpx",
                        "version": "0.28.1",
                        "summary": "The next generation HTTP client.",
                        "license": "BSD-3-Clause",
                        "home_page": "https://www.python-httpx.org/",
                        "requires_python": ">=3.8",
                    },
                    "releases": {
                        "0.27.0": [{"yanked": False}],
                        "0.28.1": [{"yanked": False}],
                        "0.28.0": [{"yanked": True}],
                    },
                    "urls": [{"filename": "httpx-0.28.1-py3-none-any.whl"}],
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        detail = await fetch_package_detail("httpx", client=client)
        assert detail.error is None
        assert detail.name == "httpx"
        assert detail.latest_version == "0.28.1"
        assert detail.summary == "The next generation HTTP client."
        assert detail.license == "BSD-3-Clause"
        assert detail.home_page == "https://www.python-httpx.org/"
        assert detail.requires_python == ">=3.8"
        assert detail.versions == ["0.28.1", "0.27.0"]
        assert len(detail.urls) == 1

        missing = await fetch_package_detail("nonexistent-pkg-xyz", client=client)
        assert missing.error is not None
        assert "404" in missing.error


@pytest.mark.asyncio
async def test_tui_pypi_browser_opens_filters_and_closes(tmp_path: Path, monkeypatch) -> None:
    from pycairn.core.models import ProjectSnapshot

    snapshot = ProjectSnapshot(project_root=tmp_path, uv_available=True, uv_version="uv 0.11.32")
    monkeypatch.setattr("pycairn.tui.app.build_snapshot", lambda **kwargs: snapshot)

    async def fake_sync(force: bool = False, cache_path=None, client=None):
        return tmp_path / "pypi_names.txt"

    def fake_search(query: str, limit: int = 30, cache_path=None):
        items = ["httpx", "httpcore", "rich"]
        return [i for i in items if query.strip().lower() in i.lower()] if query.strip() else []

    async def fake_detail(name: str, client=None):
        return PackageDetail(
            name=name,
            latest_version="0.28.1",
            summary="Async HTTP client",
            license="BSD-3-Clause",
            requires_python=">=3.8",
            versions=["0.28.1"],
        )

    monkeypatch.setattr("pycairn.tui.widgets.deps_panel.sync_index", fake_sync)
    monkeypatch.setattr("pycairn.tui.widgets.deps_panel.search_packages", fake_search)
    monkeypatch.setattr("pycairn.tui.widgets.deps_panel.fetch_package_detail", fake_detail)

    app = PycairnApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        from pycairn.tui.widgets.deps_panel import DepsPanel

        await app.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("3")
        await pilot.press("s")
        await app.workers.wait_for_complete()
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        assert deps_panel.is_pypi_tab_active is True
        deps_panel._run_pypi_search("http")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert deps_panel._pypi_results == ["httpx", "httpcore"]
        assert "Async HTTP client" in str(deps_panel.pypi_preview_label.render())

        await pilot.press("escape")
        await pilot.pause()
        assert deps_panel.is_pypi_tab_active is False
