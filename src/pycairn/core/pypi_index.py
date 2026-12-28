"""Local PEP 691 PyPI package index cache, ranked search, and async metadata client."""

from __future__ import annotations

import json
import os
import platform
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

SIMPLE_INDEX_URL = "https://pypi.org/simple/"
SIMPLE_ACCEPT_HEADER = "application/vnd.pypi.simple.v1+json"
INDEX_TTL_SECONDS = 24 * 60 * 60

_NAMES_CACHE: dict[tuple[Path, float], list[str]] = {}


@dataclass(slots=True)
class PackageDetail:
    """Metadata fetched from https://pypi.org/pypi/{name}/json."""

    name: str
    latest_version: str | None = None
    summary: str = ""
    license: str | None = None
    home_page: str | None = None
    requires_python: str | None = None
    versions: list[str] = field(default_factory=list)
    urls: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


def get_index_cache_path() -> Path:
    """Return the default path for the local PyPI package name cache."""
    return Path.home() / ".cache" / "pycairn" / "pypi_names.txt"


def clear_index_memory_cache() -> None:
    """Clear the in-memory parsed package-name cache."""
    _NAMES_CACHE.clear()


def _load_cached_names(cache_path: Path) -> list[str]:
    if not cache_path.is_file():
        return []
    try:
        mtime = cache_path.stat().st_mtime
    except OSError:
        return []

    cache_key = (cache_path.resolve(), mtime)
    if cache_key in _NAMES_CACHE:
        return _NAMES_CACHE[cache_key]

    try:
        names = [
            line.strip()
            for line in cache_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        ]
    except OSError:
        return []

    _NAMES_CACHE.clear()
    _NAMES_CACHE[cache_key] = names
    return names


async def sync_index(
    force: bool = False,
    cache_path: Path | None = None,
    client: httpx.AsyncClient | None = None,
) -> Path:
    """Fetch PEP 691 JSON simple index and cache package names for 24 hours."""
    target = cache_path or get_index_cache_path()
    if not force and target.is_file():
        try:
            age = time.time() - target.stat().st_mtime
            if age < INDEX_TTL_SECONDS:
                return target
        except OSError:
            pass

    headers = {
        "Accept": SIMPLE_ACCEPT_HEADER,
        "User-Agent": "PyCairn/0.1.0",
    }

    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=30.0, follow_redirects=True)
    try:
        resp = await http_client.get(SIMPLE_INDEX_URL, headers=headers)
        resp.raise_for_status()
        payload = resp.json()
    finally:
        if owns_client:
            await http_client.aclose()

    projects = payload.get("projects", [])
    names: list[str] = []
    if isinstance(projects, list):
        for entry in projects:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                name = entry["name"].strip()
                if name:
                    names.append(name)

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".pypi_names_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            if names:
                fh.write("\n".join(names) + "\n")
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    clear_index_memory_cache()
    return target


def search_packages(
    query: str,
    limit: int = 30,
    cache_path: Path | None = None,
) -> list[str]:
    """Search cached package names ranking exact > prefix > substring matches."""
    q = query.strip().lower()
    if not q or limit <= 0:
        return []

    target = cache_path or get_index_cache_path()
    names = _load_cached_names(target)
    if not names:
        return []

    exact: list[str] = []
    prefix: list[str] = []
    substring: list[str] = []

    for name in names:
        low = name.lower()
        if low == q:
            exact.append(name)
        elif low.startswith(q):
            prefix.append(name)
        elif q in low:
            substring.append(name)

    prefix.sort(key=lambda n: (len(n), n.lower()))
    substring.sort(key=lambda n: (len(n), n.lower()))
    return (exact + prefix + substring)[:limit]


def _is_yanked_only(files: object) -> bool:
    if not isinstance(files, list) or not files:
        return False
    file_dicts = [f for f in files if isinstance(f, dict)]
    if not file_dicts:
        return False
    return all(f.get("yanked") is True for f in file_dicts)


def _extract_license(info: dict[str, Any]) -> str | None:
    lic = info.get("license")
    if isinstance(lic, str) and lic.strip():
        return lic.strip().splitlines()[0][:80]
    lic_expr = info.get("license_expression")
    if isinstance(lic_expr, str) and lic_expr.strip():
        return lic_expr.strip()
    classifiers = info.get("classifiers")
    if isinstance(classifiers, list):
        for clf in classifiers:
            if isinstance(clf, str) and clf.startswith("License :: "):
                return clf.split("::")[-1].strip()
    return None


def _extract_home_page(info: dict[str, Any]) -> str | None:
    hp = info.get("home_page")
    if isinstance(hp, str) and hp.strip():
        return hp.strip()
    proj_urls = info.get("project_urls")
    if isinstance(proj_urls, dict):
        for key in ("Homepage", "homepage", "Home", "Source", "Repository"):
            val = proj_urls.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def select_best_artifact(
    urls: list[dict[str, Any]],
    platform_system: str | None = None,
    machine: str | None = None,
) -> dict[str, Any] | None:
    """Pick the best downloadable PyPI artifact: universal wheel > platform wheel > sdist."""
    valid = [
        u
        for u in urls
        if isinstance(u, dict)
        and u.get("yanked") is not True
        and isinstance(u.get("url"), str)
        and u["url"].strip()
        and isinstance(u.get("filename"), str)
        and u["filename"].strip()
    ]
    if not valid:
        return None

    # 1. Universal wheel
    for u in valid:
        fn = u["filename"].lower()
        if fn.endswith(("py3-none-any.whl", "py2.py3-none-any.whl")):
            return u

    # 2. Platform-matching wheel
    sys_name = (platform_system or platform.system()).lower()
    arch = (machine or platform.machine()).lower()
    if sys_name == "windows":
        os_tokens = ("win_amd64", "win_arm64", "win32")
        if arch in {"amd64", "x86_64"}:
            pref_tokens = ("win_amd64",)
        elif arch in {"arm64", "aarch64"}:
            pref_tokens = ("win_arm64",)
        else:
            pref_tokens = ("win32",)
    elif sys_name == "darwin":
        os_tokens = ("macosx",)
        pref_tokens = ("arm64", "universal2") if arch in {"arm64", "aarch64"} else ("x86_64", "universal2")
    else:
        os_tokens = ("manylinux", "musllinux", "linux")
        pref_tokens = ("aarch64", "arm64") if arch in {"arm64", "aarch64"} else ("x86_64",)

    plat_matches: list[dict[str, Any]] = []
    for u in valid:
        fn = u["filename"].lower()
        if not fn.endswith(".whl"):
            continue
        if any(tok in fn for tok in os_tokens) and any(tok in fn for tok in pref_tokens):
            plat_matches.append(u)
    if plat_matches:
        return plat_matches[0]

    # 3. Fallback to sdist (.tar.gz)
    for u in valid:
        fn = u["filename"].lower()
        if u.get("packagetype") == "sdist" or fn.endswith(".tar.gz"):
            return u

    return None


async def fetch_package_detail(
    name: str,
    version: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> PackageDetail:
    """Fetch package metadata, sorted release versions, and file URLs from PyPI."""
    norm = canonicalize_name(name)
    if version:
        url = f"https://pypi.org/pypi/{norm}/{version}/json"
    else:
        url = f"https://pypi.org/pypi/{norm}/json"
    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=10.0, follow_redirects=True)
    try:
        resp = await http_client.get(url, headers={"Accept": "application/json", "User-Agent": "PyCairn/0.1.0"})
        if resp.status_code == 404:
            return PackageDetail(name=name, error=f"Package '{name}' not found on PyPI (404).")
        resp.raise_for_status()
        payload = resp.json()
    except httpx.HTTPStatusError as exc:
        return PackageDetail(
            name=name,
            error=f"PyPI HTTP error {exc.response.status_code}.",
        )
    except (httpx.HTTPError, json.JSONDecodeError, ValueError) as exc:
        return PackageDetail(
            name=name,
            error=f"Failed to fetch package metadata: {exc}",
        )
    finally:
        if owns_client:
            await http_client.aclose()

    info = payload.get("info", {})
    if not isinstance(info, dict):
        info = {}

    releases = payload.get("releases", {})
    parsed_versions: list[Version] = []
    if isinstance(releases, dict):
        for ver_str, files in releases.items():
            if _is_yanked_only(files):
                continue
            try:
                parsed_versions.append(Version(str(ver_str)))
            except InvalidVersion:
                continue
    parsed_versions.sort(reverse=True)

    raw_urls = payload.get("urls", [])
    urls = [u for u in raw_urls if isinstance(u, dict)] if isinstance(raw_urls, list) else []

    return PackageDetail(
        name=str(info.get("name") or name),
        latest_version=str(info.get("version")) if info.get("version") else None,
        summary=str(info.get("summary") or "").strip(),
        license=_extract_license(info),
        home_page=_extract_home_page(info),
        requires_python=str(info.get("requires_python")) if info.get("requires_python") else None,
        versions=[str(v) for v in parsed_versions],
        urls=urls,
    )
