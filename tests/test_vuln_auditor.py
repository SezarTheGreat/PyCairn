"""Tests for pyvessy.core.vuln_auditor."""

from __future__ import annotations

import io
import json
import urllib.error

from pyvessy.core.vuln_auditor import (
    OSV_QUERYBATCH_URL,
    audit_installed_packages,
    clear_vuln_cache,
)


class _FakeHTTPResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_audit_batch_and_detail_extraction_and_cache(monkeypatch) -> None:
    clear_vuln_cache()
    captured_batch: dict = {}
    calls: list[str] = []

    detail_payload = {
        "id": "GHSA-xxxx-yyyy-zzzz",
        "aliases": ["CVE-2024-99999"],
        "summary": "Sensitive header leak on redirect",
        "database_specific": {"severity": "HIGH"},
        "affected": [
            {
                "package": {"ecosystem": "PyPI", "name": "requests"},
                "ranges": [
                    {
                        "type": "ECOSYSTEM",
                        "events": [
                            {"introduced": "1.0.0"},
                            {"fixed": "1.9.1"},
                            {"introduced": "2.0.0"},
                            {"fixed": "2.32.4"},
                            {"fixed": "2.32.0"},
                        ],
                    }
                ],
            }
        ],
        "references": [
            {"type": "WEB", "url": "https://example.com/web"},
            {"type": "ADVISORY", "url": "https://example.com/advisory"},
        ],
    }

    def fake_urlopen(req, timeout=8.0):
        calls.append(req.full_url)
        if req.full_url == OSV_QUERYBATCH_URL:
            captured_batch.update(json.loads(req.data.decode("utf-8")))
            return _FakeHTTPResponse(
                {
                    "results": [
                        {"vulns": [{"id": "GHSA-xxxx-yyyy-zzzz", "modified": "2024-05-01T00:00:00Z"}]},
                        {"vulns": []},
                    ]
                }
            )
        assert req.full_url.endswith("/GHSA-xxxx-yyyy-zzzz")
        return _FakeHTTPResponse(detail_payload)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    result = audit_installed_packages([("Requests", "2.31.0"), ("packaging", "24.0")])
    assert result.error is None
    assert result.warnings == []
    assert result.cached_count == 0
    assert result.audited_count == 2
    assert captured_batch == {
        "queries": [
            {"package": {"name": "requests", "ecosystem": "PyPI"}, "version": "2.31.0"},
            {"package": {"name": "packaging", "ecosystem": "PyPI"}, "version": "24.0"},
        ]
    }

    vulns = result.vulnerabilities_by_pkg[("requests", "2.31.0")]
    assert len(vulns) == 1
    info = vulns[0]
    assert info.id == "GHSA-xxxx-yyyy-zzzz"
    assert info.aliases == ["CVE-2024-99999"]
    assert info.summary == "Sensitive header leak on redirect"
    assert info.severity == "HIGH"
    # Should pick lowest fixed version > 2.31.0 (2.32.0, not 1.9.1 or 2.32.4)
    assert info.fixed_version == "2.32.0"
    assert info.reference_url == "https://example.com/advisory"
    assert result.vulnerabilities_by_pkg[("packaging", "24.0")] == []

    # Repeat call must use cache with zero HTTP calls
    calls.clear()
    cached_res = audit_installed_packages([("requests", "2.31.0"), ("packaging", "24.0")])
    assert calls == []
    assert cached_res.cached_count == 2
    assert len(cached_res.vulnerabilities_by_pkg[("requests", "2.31.0")]) == 1


def test_audit_partial_detail_failure_degrades_with_warning(monkeypatch) -> None:
    clear_vuln_cache()

    def fake_urlopen(req, timeout=8.0):
        if req.full_url == OSV_QUERYBATCH_URL:
            return _FakeHTTPResponse(
                {"results": [{"vulns": [{"id": "PYSEC-2024-1"}]}]}
            )
        raise urllib.error.HTTPError(
            req.full_url, 429, "Too Many Requests", hdrs=None, fp=io.BytesIO(b"")
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    result = audit_installed_packages([("requests", "2.30.0")])
    assert result.error is None
    assert len(result.warnings) == 1
    assert "429" in result.warnings[0]
    vulns = result.vulnerabilities_by_pkg[("requests", "2.30.0")]
    assert len(vulns) == 1
    assert vulns[0].id == "PYSEC-2024-1"
    assert vulns[0].severity == "UNKNOWN"
    assert "unavailable" in vulns[0].summary.lower()


def test_audit_querybatch_network_error_and_rate_limit(monkeypatch) -> None:
    clear_vuln_cache()

    def fake_429(req, timeout=8.0):
        raise urllib.error.HTTPError(
            req.full_url, 429, "Too Many Requests", hdrs=None, fp=io.BytesIO(b"")
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_429)
    res_429 = audit_installed_packages([("requests", "2.31.0")])
    assert res_429.error is not None
    assert "429" in res_429.error

    def fake_offline(req, timeout=8.0):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr("urllib.request.urlopen", fake_offline)
    res_err = audit_installed_packages([("requests", "2.31.0")])
    assert res_err.error is not None
    assert "Network error" in res_err.error
