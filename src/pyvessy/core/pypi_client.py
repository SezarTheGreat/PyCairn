"""PyPI JSON client for fetching and caching available package release versions."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

_RAW_VERSION_CACHE: dict[str, list[Version]] = {}


@dataclass(slots=True)
class PyPIVersionsResult:
    """Result of querying available package versions from PyPI."""

    package_name: str
    versions: list[str] = field(default_factory=list)
    error: str | None = None
    from_cache: bool = False


def clear_pypi_cache() -> None:
    """Clear the in-memory PyPI release cache."""
    _RAW_VERSION_CACHE.clear()


def _filter_versions(versions: list[Version], include_prereleases: bool) -> list[str]:
    if include_prereleases:
        return [str(v) for v in versions]
    return [str(v) for v in versions if not v.is_prerelease and not v.is_devrelease]


def _is_yanked_only(files: object) -> bool:
    if not isinstance(files, list) or not files:
        return False
    file_dicts = [f for f in files if isinstance(f, dict)]
    if not file_dicts:
        return False
    return all(f.get("yanked") is True for f in file_dicts)


def fetch_package_versions_sync(
    package_name: str,
    include_prereleases: bool = False,
    timeout: float = 5.0,
) -> PyPIVersionsResult:
    """Fetch, validate, and sort package versions from PyPI (with in-memory session cache)."""
    norm = canonicalize_name(package_name)
    cached = _RAW_VERSION_CACHE.get(norm)
    if cached is not None:
        return PyPIVersionsResult(
            package_name=package_name,
            versions=_filter_versions(cached, include_prereleases),
            from_cache=True,
        )

    url = f"https://pypi.org/pypi/{norm}/json"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "pyvessy/0.1.0",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        msg = (
            f"Package '{package_name}' not found on PyPI (HTTP {exc.code})."
            if exc.code == 404
            else f"PyPI HTTP error {exc.code}: {exc.reason}"
        )
        return PyPIVersionsResult(package_name=package_name, error=msg)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return PyPIVersionsResult(
            package_name=package_name,
            error=f"Network error contacting PyPI: {exc}",
        )
    except json.JSONDecodeError as exc:
        return PyPIVersionsResult(
            package_name=package_name,
            error=f"Invalid JSON from PyPI: {exc}",
        )

    releases = payload.get("releases", {})
    parsed: list[Version] = []
    if isinstance(releases, dict):
        for ver_str, files in releases.items():
            if _is_yanked_only(files):
                continue
            try:
                parsed.append(Version(str(ver_str)))
            except InvalidVersion:
                continue

    parsed.sort(reverse=True)
    _RAW_VERSION_CACHE[norm] = parsed

    return PyPIVersionsResult(
        package_name=package_name,
        versions=_filter_versions(parsed, include_prereleases),
        from_cache=False,
    )


async def fetch_package_versions(
    package_name: str,
    include_prereleases: bool = False,
    timeout: float = 5.0,
) -> PyPIVersionsResult:
    """Asynchronously fetch package versions from PyPI without blocking the event loop."""
    return await asyncio.to_thread(
        fetch_package_versions_sync,
        package_name,
        include_prereleases,
        timeout,
    )


def get_latest_stable_version(
    package_name: str,
    timeout: float = 5.0,
) -> str | None:
    """Return the newest non-prerelease, non-yanked PyPI version, or None on error."""
    result = fetch_package_versions_sync(
        package_name,
        include_prereleases=False,
        timeout=timeout,
    )
    if result.error or not result.versions:
        return None
    return result.versions[0]


def check_outdated_packages(
    packages: dict[str, str],
    max_workers: int = 4,
    timeout: float = 5.0,
) -> dict[str, str]:
    """Check installed {package_name: version} pairs against PyPI concurrently.

    Returns {package_name: latest_stable_version} for outdated packages only.
    Invalid versions and network/HTTP errors are skipped silently.
    """
    candidates: list[tuple[str, Version]] = []
    for name, installed_raw in packages.items():
        if not name or not installed_raw:
            continue
        try:
            installed_ver = Version(installed_raw.strip())
        except InvalidVersion:
            continue
        candidates.append((name, installed_ver))

    if not candidates:
        return {}

    outdated: dict[str, str] = {}
    worker_count = min(max_workers, len(candidates))
    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        future_map = {
            pool.submit(get_latest_stable_version, name, timeout): (name, installed_ver)
            for name, installed_ver in candidates
        }
        for future in as_completed(future_map):
            name, installed_ver = future_map[future]
            try:
                latest_raw = future.result()
                if not latest_raw:
                    continue
                if Version(latest_raw) > installed_ver:
                    outdated[name] = latest_raw
            except Exception:
                continue

    return outdated
