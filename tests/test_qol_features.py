"""Tests for PyVessy's top 5 QoL and feature upgrades."""

from __future__ import annotations

from pathlib import Path

import pytest

from pyvessy.core.auditor import (
    classify_license_flag,
    parse_pip_check_output,
    scan_installed_licenses,
)
from pyvessy.core.env_manager import DryRunDiff, parse_uv_dry_run
from pyvessy.core.history import SessionHistory
from pyvessy.core.models import (
    DependencyRecord,
    DependencyStatus,
    EnvInfo,
    EnvKind,
    ProjectSnapshot,
    VulnerabilityInfo,
)
from pyvessy.core.size_calculator import compute_package_sizes, format_pkg_size
from pyvessy.tui.app import PyvessyApp
from pyvessy.tui.diff_preview_modal import DiffPreviewModal
from pyvessy.tui.widgets.deps_panel import DepsPanel


# ---------------------------------------------------------------------------
# 1. Per-Package Disk Size & S Sort Cycling
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_compute_package_sizes_record_and_fallback(tmp_path: Path) -> None:
    sp = tmp_path / "Lib" / "site-packages"
    sp.mkdir(parents=True)

    # Package with RECORD
    foo_pkg = sp / "foo"
    foo_pkg.mkdir()
    (foo_pkg / "__init__.py").write_bytes(b"a" * 100)
    (foo_pkg / "mod.py").write_bytes(b"b" * 250)
    foo_info = sp / "foo-1.0.0.dist-info"
    foo_info.mkdir()
    (foo_info / "RECORD").write_text("foo/__init__.py,,\nfoo/mod.py,,\n", encoding="utf-8")

    # Package without RECORD (fallback to folder size)
    bar_pkg = sp / "bar"
    bar_pkg.mkdir()
    (bar_pkg / "__init__.py").write_bytes(b"c" * 500)
    bar_info = sp / "bar-2.0.0.dist-info"
    bar_info.mkdir()

    sizes = await compute_package_sizes(tmp_path)
    assert sizes["foo"] == 350
    assert sizes["bar"] == 500
    assert format_pkg_size(None) == "-"
    assert format_pkg_size(512) == "512 B"
    assert format_pkg_size(2048) == "2 KB"
    assert format_pkg_size(2 * 1024 * 1024) == "2.0 MB"


@pytest.mark.asyncio
async def test_tui_sort_cycling_and_multiselect(tmp_path: Path, monkeypatch) -> None:
    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        dependencies=[
            DependencyRecord(
                name="alpha",
                display_name="alpha",
                status=DependencyStatus.SYNCED,
                installed_version="1.0.0",
                size_bytes=1000,
            ),
            DependencyRecord(
                name="beta",
                display_name="beta",
                status=DependencyStatus.MISSING,
                installed_version=None,
                size_bytes=None,
            ),
            DependencyRecord(
                name="gamma",
                display_name="gamma",
                status=DependencyStatus.SYNCED,
                installed_version="2.0.0",
                latest_version="2.5.0",
                size_bytes=50000,
            ),
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
        check_outdated=False,
    )
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        await pilot.press("3")
        assert "Sort: Status" in str(deps_panel.border_subtitle)

        # Cycle Status -> Name -> Size -> Outdated
        await pilot.press("S")
        assert "Sort: Name" in str(deps_panel.border_subtitle)
        assert deps_panel._visible_deps[0].name == "alpha"

        await pilot.press("S")
        assert "Sort: Size" in str(deps_panel.border_subtitle)
        assert deps_panel._visible_deps[0].name == "gamma"

        await pilot.press("S")
        assert "Sort: Outdated" in str(deps_panel.border_subtitle)
        assert deps_panel._visible_deps[0].name == "gamma"

        # Multi-select with Space advances cursor
        await pilot.press("space")
        assert "gamma" in deps_panel.selected_packages
        assert "1 selected" in str(deps_panel.border_subtitle)

        # Clear selection
        deps_panel.clear_selection()
        assert not deps_panel.selected_packages


# ---------------------------------------------------------------------------
# 2. Dry-Run Parsing & DiffPreviewModal
# ---------------------------------------------------------------------------


def test_parse_uv_dry_run() -> None:
    sample = (
        "Would uninstall 1 package\n"
        "Would install 2 packages\n"
        " - requests==2.31.0\n"
        " + requests==2.32.3\n"
        " + certifi==2025.1.0\n"
        " - oldpkg==0.1.0\n"
    )
    diff = parse_uv_dry_run(sample)
    assert diff.upgraded == [("requests", "2.31.0", "2.32.3")]
    assert diff.added == ["certifi==2025.1.0"]
    assert diff.removed == ["oldpkg==0.1.0"]


@pytest.mark.asyncio
async def test_diff_preview_modal_confirm_and_cancel(tmp_path: Path, monkeypatch) -> None:
    snapshot = ProjectSnapshot(project_root=tmp_path, uv_available=True, uv_version="uv 0.11.32")
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)
    diff = DryRunDiff(added=["httpx==0.28.0"], upgraded=[], removed=[])
    results: list[bool | None] = []

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        app.push_screen(DiffPreviewModal("Test", "Install httpx", diff), results.append)
        await pilot.pause()
        assert isinstance(app.screen, DiffPreviewModal)
        await pilot.press("y")
        await pilot.pause()
        assert results == [True]

        app.push_screen(DiffPreviewModal("Test", "Install httpx", diff), results.append)
        await pilot.pause()
        await pilot.press("n")
        await pilot.pause()
        assert results == [True, False]


# ---------------------------------------------------------------------------
# 3. Conflict Parsing & License Audit
# ---------------------------------------------------------------------------


def test_parse_pip_check_and_classify_license() -> None:
    output = (
        "tensorflow 2.15.0 requires numpy<2.0, which is incompatible.\n"
        "foo 1.0 has requirement bar>=2.0, which is not installed.\n"
    )
    conflicts = parse_pip_check_output(output)
    assert len(conflicts) == 2
    assert conflicts[0].package == "tensorflow"
    assert conflicts[1].package == "foo"

    assert classify_license_flag("GPL-3.0") == "COPYLEFT"
    assert classify_license_flag("AGPL-3.0-only") == "COPYLEFT"
    assert classify_license_flag("Unknown") == "UNKNOWN"
    assert classify_license_flag("MIT") == ""


@pytest.mark.asyncio
async def test_scan_installed_licenses(tmp_path: Path) -> None:
    sp = tmp_path / "Lib" / "site-packages"
    info_mit = sp / "demo-1.0.0.dist-info"
    info_mit.mkdir(parents=True)
    (info_mit / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: demo\nVersion: 1.0.0\nLicense-Expression: MIT\n",
        encoding="utf-8",
    )
    info_gpl = sp / "copyleft-2.0.0.dist-info"
    info_gpl.mkdir(parents=True)
    (info_gpl / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: copyleft\nVersion: 2.0.0\nLicense: GPL-3.0\n",
        encoding="utf-8",
    )

    licenses = await scan_installed_licenses(tmp_path)
    by_pkg = {lic.package: lic for lic in licenses}
    assert by_pkg["demo"].license_name == "MIT"
    assert by_pkg["demo"].flag == ""
    assert by_pkg["copyleft"].flag == "COPYLEFT"


# ---------------------------------------------------------------------------
# 4. Session Undo History & Context-Aware Yank
# ---------------------------------------------------------------------------


def test_session_history_bounds_and_lifo(tmp_path: Path) -> None:
    hist = SessionHistory(max_size=2)
    py = tmp_path / "python.exe"
    hist.push("first", py, "a==1.0")
    hist.push("second", py, "a==2.0")
    hist.push("third", py, "a==3.0")
    assert len(hist) == 2
    assert hist.pop().label == "third"
    assert hist.pop().label == "second"
    assert hist.pop() is None


@pytest.mark.asyncio
async def test_tui_context_aware_yank(tmp_path: Path, monkeypatch) -> None:
    copied: list[str] = []
    monkeypatch.setattr("pyvessy.tui.app.copy_text", lambda app, text: copied.append(text) or True)

    env = EnvInfo(
        name=".venv",
        path=tmp_path / ".venv",
        python_executable=tmp_path / ".venv" / "Scripts" / "python.exe",
        python_version="3.12.4",
        kind=EnvKind.UV,
        is_active=True,
    )
    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        environments=[env],
        active_env=env,
        dependencies=[
            DependencyRecord(
                name="requests",
                display_name="requests",
                status=DependencyStatus.SYNCED,
                installed_version="2.32.0",
                vulnerabilities=[
                    VulnerabilityInfo(
                        id="GHSA-1234",
                        reference_url="https://osv.dev/vulnerability/GHSA-1234",
                    )
                ],
            )
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
        check_outdated=False,
    )
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        # [1] Environments -> activation command
        await pilot.press("1")
        await pilot.press("y")
        assert ".venv" in copied[-1]

        # [3] Dependencies -> uv add pkg==ver
        await pilot.press("3")
        await pilot.press("y")
        assert copied[-1] == "uv add requests==2.32.0"

        # [3] Audit -> CVE URL
        deps_panel = app.query_one("#deps-panel", DepsPanel)
        deps_panel.show_audit_tab()
        await pilot.press("y")
        assert copied[-1] == "https://osv.dev/vulnerability/GHSA-1234"
