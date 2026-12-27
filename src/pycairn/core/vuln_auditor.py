"""OSV.dev security vulnerability auditor using only Python stdlib + packaging."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from pycairn.core.models import VulnerabilityInfo

OSV_QUERYBATCH_URL = "https://api.osv.dev/v1/querybatch"
OSV_VULN_URL = "https://api.osv.dev/v1/vulns/"
_USER_AGENT = "PyCairn/0.1.0"

_VULN_CACHE: dict[tuple[str, str], list[VulnerabilityInfo]] = {}
_ADVISORY_CACHE: dict[str, dict[str, Any]] = {}


@dataclass(slots=True)
class AuditResult:
    """Result of an OSV.dev vulnerability audit across installed packages."""

    vulnerabilities_by_pkg: dict[tuple[str, str], list[VulnerabilityInfo]] = field(
        default_factory=dict
    )
    audited_count: int = 0
    cached_count: int = 0
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


def clear_vuln_cache() -> None:
    """Clear in-memory OSV audit and advisory caches."""
    _VULN_CACHE.clear()
    _ADVISORY_CACHE.clear()


def _extract_summary(payload: dict[str, Any]) -> str:
    summary = str(payload.get("summary") or "").strip()
    if summary:
        return summary
    details = str(payload.get("details") or "").strip()
    if details:
        first_line = next((ln.strip() for ln in details.splitlines() if ln.strip()), "")
        return first_line[:117] + "..." if len(first_line) > 120 else first_line
    return ""


def _extract_severity(payload: dict[str, Any]) -> str:
    db_specific = payload.get("database_specific")
    if isinstance(db_specific, dict):
        sev = db_specific.get("severity")
        if isinstance(sev, str) and sev.strip():
            return sev.strip().upper()

    severities = payload.get("severity")
    if isinstance(severities, list):
        for entry in severities:
            if not isinstance(entry, dict):
                continue
            sev_type = str(entry.get("type") or "").strip()
            score = str(entry.get("score") or "").strip()
            if sev_type and score:
                return sev_type if len(score) > 20 else f"{sev_type}: {score}"
            if sev_type:
                return sev_type

    return "UNKNOWN"


def _extract_reference_url(payload: dict[str, Any], vuln_id: str) -> str:
    refs = payload.get("references")
    if isinstance(refs, list):
        for preferred in ("ADVISORY", "WEB"):
            for ref in refs:
                if (
                    isinstance(ref, dict)
                    and str(ref.get("type") or "").upper() == preferred
                    and isinstance(ref.get("url"), str)
                    and ref["url"].strip()
                ):
                    return ref["url"].strip()
        for ref in refs:
            if isinstance(ref, dict) and isinstance(ref.get("url"), str) and ref["url"].strip():
                return ref["url"].strip()
    return f"https://osv.dev/vulnerability/{urllib.parse.quote(vuln_id)}"


def _collect_fixed_versions(
    payload: dict[str, Any],
    pkg_norm: str,
    installed_version: str,
) -> str | None:
    affected = payload.get("affected")
    if not isinstance(affected, list):
        return None

    matched_raw: list[str] = []
    fallback_raw: list[str] = []

    for entry in affected:
        if not isinstance(entry, dict):
            continue
        pkg = entry.get("package")
        if not isinstance(pkg, dict) or str(pkg.get("ecosystem") or "") != "PyPI":
            continue
        entry_name = pkg.get("name")
        is_exact = isinstance(entry_name, str) and canonicalize_name(entry_name) == pkg_norm
        target = matched_raw if is_exact else fallback_raw

        ranges = entry.get("ranges")
        if not isinstance(ranges, list):
            continue
        for rng in ranges:
            if not isinstance(rng, dict):
                continue
            events = rng.get("events")
            if not isinstance(events, list):
                continue
            for evt in events:
                if isinstance(evt, dict) and isinstance(evt.get("fixed"), str):
                    fixed = evt["fixed"].strip()
                    if fixed:
                        target.append(fixed)

    candidates = matched_raw or fallback_raw
    if not candidates:
        return None

    parsed_candidates: list[Version] = []
    for raw in candidates:
        try:
            parsed_candidates.append(Version(raw))
        except InvalidVersion:
            continue

    if not parsed_candidates:
        return candidates[0]

    parsed_candidates.sort()
    try:
        installed = Version(installed_version)
        newer = [v for v in parsed_candidates if v > installed]
        if newer:
            return str(newer[0])
    except InvalidVersion:
        pass

    return str(parsed_candidates[-1])


def _build_vuln_info(
    payload: dict[str, Any],
    vuln_id: str,
    pkg_norm: str,
    installed_version: str,
) -> VulnerabilityInfo:
    raw_aliases = payload.get("aliases")
    aliases = (
        [str(a).strip() for a in raw_aliases if isinstance(a, str) and a.strip()]
        if isinstance(raw_aliases, list)
        else []
    )
    resolved_id = str(payload.get("id") or vuln_id).strip()
    return VulnerabilityInfo(
        id=resolved_id,
        aliases=aliases,
        summary=_extract_summary(payload),
        severity=_extract_severity(payload),
        fixed_version=_collect_fixed_versions(payload, pkg_norm, installed_version),
        reference_url=_extract_reference_url(payload, resolved_id),
    )


def _fetch_advisory_detail(vuln_id: str, timeout: float) -> tuple[dict[str, Any] | None, str | None]:
    cached = _ADVISORY_CACHE.get(vuln_id)
    if cached is not None:
        return cached, None

    url = f"{OSV_VULN_URL}{urllib.parse.quote(vuln_id, safe='')}"
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": _USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if isinstance(payload, dict):
            _ADVISORY_CACHE[vuln_id] = payload
            return payload, None
        return None, f"Unexpected advisory payload for {vuln_id}."
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            return None, f"OSV.dev rate limited detail lookup for {vuln_id} (HTTP 429)."
        return None, f"OSV.dev HTTP {exc.code} fetching {vuln_id}."
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return None, f"Could not fetch details for {vuln_id}: {exc}"


def audit_installed_packages(
    packages: list[tuple[str, str]],
    timeout: float = 8.0,
    max_workers: int = 6,
) -> AuditResult:
    """Audit installed (package_name, installed_version) pairs against OSV.dev."""
    # Deduplicate preserving order while normalizing package names
    normalized_pairs: list[tuple[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for pkg_name, ver in packages:
        if not pkg_name or not ver:
            continue
        pair = (canonicalize_name(pkg_name), ver.strip())
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            normalized_pairs.append(pair)

    if not normalized_pairs:
        return AuditResult()

    results: dict[tuple[str, str], list[VulnerabilityInfo]] = {}
    uncached: list[tuple[str, str]] = []
    for pair in normalized_pairs:
        cached = _VULN_CACHE.get(pair)
        if cached is not None:
            results[pair] = list(cached)
        else:
            uncached.append(pair)

    if not uncached:
        return AuditResult(
            vulnerabilities_by_pkg=results,
            audited_count=len(normalized_pairs),
            cached_count=len(normalized_pairs),
        )

    batch_payload = json.dumps(
        {
            "queries": [
                {"package": {"name": name, "ecosystem": "PyPI"}, "version": ver}
                for name, ver in uncached
            ]
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        OSV_QUERYBATCH_URL,
        data=batch_payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": _USER_AGENT,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            batch_response = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        msg = (
            "OSV.dev rate limit exceeded (HTTP 429). Try again shortly."
            if exc.code == 429
            else f"OSV.dev HTTP error {exc.code}: {exc.reason}"
        )
        return AuditResult(
            vulnerabilities_by_pkg=results,
            audited_count=len(normalized_pairs),
            cached_count=len(results),
            error=msg,
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return AuditResult(
            vulnerabilities_by_pkg=results,
            audited_count=len(normalized_pairs),
            cached_count=len(results),
            error=f"Network error contacting OSV.dev: {exc}",
        )
    except json.JSONDecodeError as exc:
        return AuditResult(
            vulnerabilities_by_pkg=results,
            audited_count=len(normalized_pairs),
            cached_count=len(results),
            error=f"Invalid JSON from OSV.dev: {exc}",
        )

    raw_results = batch_response.get("results", [])
    matched_ids_by_pair: dict[tuple[str, str], list[str]] = {}
    unique_vuln_ids: set[str] = set()

    for idx, pair in enumerate(uncached):
        entry = raw_results[idx] if idx < len(raw_results) and isinstance(raw_results[idx], dict) else {}
        vulns = entry.get("vulns", [])
        ids: list[str] = []
        if isinstance(vulns, list):
            for v in vulns:
                if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"].strip():
                    vid = v["id"].strip()
                    if vid not in ids:
                        ids.append(vid)
                        unique_vuln_ids.add(vid)
        matched_ids_by_pair[pair] = ids

    detail_payloads: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    if unique_vuln_ids:
        worker_count = min(max_workers, len(unique_vuln_ids))
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            future_map = {
                pool.submit(_fetch_advisory_detail, vid, timeout): vid
                for vid in sorted(unique_vuln_ids)
            }
            for future in as_completed(future_map):
                vid = future_map[future]
                try:
                    payload, warn = future.result()
                except Exception as exc:
                    payload, warn = None, f"Could not fetch details for {vid}: {exc}"
                if payload is not None:
                    detail_payloads[vid] = payload
                elif warn:
                    warnings.append(warn)

    for pair in uncached:
        pkg_norm, installed_ver = pair
        vuln_infos: list[VulnerabilityInfo] = []
        for vid in matched_ids_by_pair.get(pair, []):
            payload = detail_payloads.get(vid)
            if payload is not None:
                vuln_infos.append(_build_vuln_info(payload, vid, pkg_norm, installed_ver))
            else:
                vuln_infos.append(
                    VulnerabilityInfo(
                        id=vid,
                        summary="Advisory details unavailable",
                        severity="UNKNOWN",
                        reference_url=f"https://osv.dev/vulnerability/{urllib.parse.quote(vid)}",
                    )
                )
        # Only cache clean or fully-fetched entries so transient detail failures can retry
        if all(vid in detail_payloads for vid in matched_ids_by_pair.get(pair, [])):
            _VULN_CACHE[pair] = list(vuln_infos)
        results[pair] = vuln_infos

    return AuditResult(
        vulnerabilities_by_pkg=results,
        audited_count=len(normalized_pairs),
        cached_count=len(normalized_pairs) - len(uncached),
        warnings=warnings,
    )
