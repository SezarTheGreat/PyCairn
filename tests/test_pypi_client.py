"""Tests for pycairn.core.pypi_client."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest

from pycairn.core.pypi_client import (
    check_outdated_packages,
    clear_pypi_cache,
    fetch_package_versions,
    fetch_package_versions_sync,
    get_latest_stable_version,
)


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_fetch_versions_sorts_filters_yanked_and_caches(monkeypatch) -> None:
    clear_pypi_cache()
    calls = 0
    sample_payload = {
        "releases": {
            "2.0.0": [{"yanked": False}],
            "13.0.0": [{"yanked": False}],
            "12.1.0": [{"yanked": False}],
            "13.1.0rc1": [{"yanked": False}],
            "13.1.0.dev0": [{"yanked": False}],
            "12.9.9": [{"yanked": True}],  # Yanked-only release -> skip
            "not-a-version": [{"yanked": False}],  # InvalidVersion -> skip
        }
    }

    def fake_urlopen(req, timeout=5.0):
        nonlocal calls
        calls += 1
        return _FakeResponse(sample_payload)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    res = fetch_package_versions_sync("Pillow", include_prereleases=False)
    assert res.error is None
    assert res.from_cache is False
    assert res.versions == ["13.0.0", "12.1.0", "2.0.0"]
    assert calls == 1

    # Second call with prereleases=True uses cache (no extra network request)
    res_pre = fetch_package_versions_sync("pillow", include_prereleases=True)
    assert res_pre.from_cache is True
    assert res_pre.versions == ["13.1.0rc1", "13.1.0.dev0", "13.0.0", "12.1.0", "2.0.0"]
    assert calls == 1


@pytest.mark.asyncio
async def test_fetch_versions_handles_http_404_and_network_error(monkeypatch) -> None:
    clear_pypi_cache()

    def fake_404(req, timeout=5.0):
        raise urllib.error.HTTPError(
            req.full_url, 404, "Not Found", hdrs=None, fp=io.BytesIO(b"")
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_404)
    res_404 = await fetch_package_versions("nonexistent-pkg-xyz")
    assert res_404.versions == []
    assert res_404.error is not None
    assert "404" in res_404.error

    def fake_timeout(req, timeout=5.0):
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr("urllib.request.urlopen", fake_timeout)
    res_err = await fetch_package_versions("requests")
    assert res_err.versions == []
    assert res_err.error is not None
    assert "Network error" in res_err.error


def test_get_latest_stable_version_reuses_cache_and_excludes_prereleases(monkeypatch) -> None:
    clear_pypi_cache()
    calls = 0
    payload = {
        "releases": {
            "2.0.0rc1": [{"yanked": False}],
            "1.9.0": [{"yanked": True}],
            "1.6.2": [{"yanked": False}],
            "1.5.0": [{"yanked": False}],
        }
    }

    def fake_urlopen(req, timeout=5.0):
        nonlocal calls
        calls += 1
        return _FakeResponse(payload)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    assert get_latest_stable_version("demo-pkg") == "1.6.2"
    assert calls == 1
    # Second call reuses _RAW_VERSION_CACHE
    assert get_latest_stable_version("demo-pkg") == "1.6.2"
    assert calls == 1


def test_check_outdated_packages_filters_up_to_date_invalid_and_errors(monkeypatch) -> None:
    clear_pypi_cache()
    payloads = {
        "requests": {"releases": {"2.32.4": [{"yanked": False}], "2.31.0": [{"yanked": False}]}},
        "rich": {"releases": {"15.0.0": [{"yanked": False}]}},
        "prerelease-only": {"releases": {"2.0.0a1": [{"yanked": False}]}},
    }

    def fake_urlopen(req, timeout=5.0):
        for name, data in payloads.items():
            if f"/pypi/{name}/json" in req.full_url:
                return _FakeResponse(data)
        raise urllib.error.URLError("offline")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    outdated = check_outdated_packages(
        {
            "requests": "2.31.0",
            "rich": "15.0.0",
            "local-dev": "not-a-pep440-version!!!",
            "offline-pkg": "1.0.0",
            "prerelease-only": "1.0.0",
        },
        max_workers=2,
    )
    assert outdated == {"requests": "2.32.4"}
