"""Textual Pilot tests for PyenvyApp."""

from __future__ import annotations

from pathlib import Path

import pytest

from pyenvy.tui.app import PyenvyApp
from pyenvy.tui.widgets.command_log import CommandLogPanel


@pytest.mark.asyncio
async def test_tui_mounts_and_switches_panels(sample_project: Path) -> None:
    app = PyenvyApp(project_root=sample_project, enable_watcher=False)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.active_panel_id == "env-panel"
        assert app.title.startswith("PyEnvy - ")

        await pilot.press("tab")
        assert app.active_panel_id == "python-panel"

        await pilot.press("tab")
        assert app.active_panel_id == "deps-panel"

        await pilot.press("l")
        log_panel = app.query_one("#command-log-panel", CommandLogPanel)
        assert log_panel.has_class("visible")

        await pilot.press("l")
        assert not log_panel.has_class("visible")


@pytest.mark.asyncio
async def test_tui_sets_and_restores_terminal_title(sample_project: Path, monkeypatch) -> None:
    from conftest import create_fake_venv

    create_fake_venv(sample_project / ".venv", version="3.12.4", uv=True)
    recorded_titles: list[str] = []
    monkeypatch.setattr(
        "pyenvy.tui.app.get_terminal_title",
        lambda: "Windows PowerShell",
    )
    monkeypatch.setattr(
        "pyenvy.tui.app.set_terminal_title",
        lambda title, driver=None: recorded_titles.append(title),
    )

    app = PyenvyApp(project_root=sample_project, enable_watcher=False)
    async with app.run_test() as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "PyEnvy - .venv" in recorded_titles

    assert recorded_titles[-1] == "Windows PowerShell"


@pytest.mark.asyncio
async def test_help_modal_opens_and_closes(sample_project: Path) -> None:
    app = PyenvyApp(project_root=sample_project, enable_watcher=False)
    async with app.run_test(size=(100, 35)) as pilot:
        await pilot.pause()
        await pilot.press("question_mark")
        await pilot.pause()
        assert len(app.screen_stack) == 2
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1


@pytest.mark.asyncio
async def test_tui_declare_undeclared_dependency(tmp_path: Path, monkeypatch) -> None:
    from pyenvy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot

    (tmp_path / "requirements.txt").write_text("", encoding="utf-8")
    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        dependencies=[
            DependencyRecord(
                name="pillow",
                display_name="pillow",
                status=DependencyStatus.UNDECLARED,
                installed_version="13.0.0",
                imported_as=["PIL"],
            )
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    monkeypatch.setattr("pyenvy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyenvyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test() as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.press("3")
        await pilot.press("d")
        await app.workers.wait_for_complete()
        await pilot.pause()

    assert (tmp_path / "requirements.txt").read_text(encoding="utf-8").strip() == "pillow==13.0.0"


@pytest.mark.asyncio
async def test_tui_version_picker_modal_opens_highlights_installed_and_closes(
    tmp_path: Path, monkeypatch
) -> None:
    from pyenvy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot
    from pyenvy.core.pypi_client import PyPIVersionsResult
    from pyenvy.tui.widgets.version_modal import PackageVersionModal

    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        dependencies=[
            DependencyRecord(
                name="pillow",
                display_name="pillow",
                status=DependencyStatus.SYNCED,
                declared_spec=">=12.0",
                installed_version="13.0.0",
                imported_as=["PIL"],
            )
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    monkeypatch.setattr("pyenvy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    async def fake_fetch(pkg_name: str, include_prereleases: bool = False, timeout: float = 5.0):
        versions = ["13.1.0rc1", "13.1.0", "13.0.0", "12.1.0"] if include_prereleases else ["13.1.0", "13.0.0", "12.1.0"]
        return PyPIVersionsResult(package_name=pkg_name, versions=versions)

    monkeypatch.setattr("pyenvy.tui.widgets.version_modal.fetch_package_versions", fake_fetch)

    app = PyenvyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(100, 35)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("3")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert len(app.screen_stack) == 2
        modal = app.screen
        assert isinstance(modal, PackageVersionModal)
        # Installed version "13.0.0" is at index 1 in ["13.1.0", "13.0.0", "12.1.0"]
        assert modal.list_view.index == 1
        assert modal._get_selected_version() == "13.0.0"

        # Toggle pre-releases
        await pilot.press("p")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "13.1.0rc1" in modal._visible_versions

        # Escape closes modal cleanly
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1


@pytest.mark.asyncio
async def test_tui_vuln_audit_badge_persistence_and_modal(
    tmp_path: Path, monkeypatch
) -> None:
    from pyenvy.core.models import (
        DependencyRecord,
        DependencyStatus,
        ProjectSnapshot,
        VulnerabilityInfo,
    )
    from pyenvy.core.pypi_client import PyPIVersionsResult
    from pyenvy.core.vuln_auditor import AuditResult
    from pyenvy.tui.widgets.deps_panel import DepsPanel
    from pyenvy.tui.widgets.version_modal import PackageVersionModal

    current_version = {"requests": "2.31.0"}

    def fake_snapshot(**kwargs) -> ProjectSnapshot:
        return ProjectSnapshot(
            project_root=tmp_path,
            dependencies=[
                DependencyRecord(
                    name="requests",
                    display_name="requests",
                    status=DependencyStatus.SYNCED,
                    declared_spec=">=2.31.0",
                    installed_version=current_version["requests"],
                    imported_as=["requests"],
                ),
                DependencyRecord(
                    name="pillow",
                    display_name="pillow",
                    status=DependencyStatus.SYNCED,
                    declared_spec=">=12.0",
                    installed_version="13.0.0",
                    imported_as=["PIL"],
                ),
            ],
            uv_available=True,
            uv_version="uv 0.11.32",
        )

    vuln = VulnerabilityInfo(
        id="GHSA-test-0001",
        aliases=["CVE-2024-12345"],
        summary="Sample redirect vulnerability",
        severity="HIGH",
        fixed_version="2.32.0",
    )

    def fake_audit(targets):
        return AuditResult(
            vulnerabilities_by_pkg={
                ("requests", "2.31.0"): [vuln],
                ("pillow", "13.0.0"): [],
            },
            audited_count=2,
        )

    async def fake_fetch(pkg_name: str, include_prereleases: bool = False, timeout: float = 5.0):
        return PyPIVersionsResult(package_name=pkg_name, versions=["2.32.0", "2.31.0"])

    monkeypatch.setattr("pyenvy.tui.app.build_snapshot", fake_snapshot)
    monkeypatch.setattr("pyenvy.tui.app.audit_installed_packages", fake_audit)
    monkeypatch.setattr("pyenvy.tui.widgets.version_modal.fetch_package_versions", fake_fetch)

    app = PyenvyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        # Trigger Shift+A vulnerability audit
        await pilot.press("3")
        await pilot.press("A")
        await app.workers.wait_for_complete()
        await pilot.pause()

        log_panel = app.query_one("#command-log-panel", CommandLogPanel)
        assert log_panel.has_class("visible")

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        assert "1 vuln" in str(deps_panel.border_title)
        row_0_status = deps_panel.table.get_row_at(0)[1]
        assert "SYNCED" in str(row_0_status)
        assert "VULN (1)" in str(row_0_status)

        # Opening modal on vulnerable package shows #version-vulns
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, PackageVersionModal)
        assert modal.query("#version-vulns")
        await pilot.press("escape")
        await pilot.pause()

        # Opening modal on clean package omits #version-vulns
        await pilot.press("j")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        clean_modal = app.screen
        assert isinstance(clean_modal, PackageVersionModal)
        assert not clean_modal.query("#version-vulns")
        await pilot.press("escape")
        await pilot.pause()

        # Snapshot refresh with SAME version preserves VULN badge
        app.refresh_snapshot()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "1 vuln" in str(deps_panel.border_title)

        # Snapshot refresh with UPGRADED version clears stale VULN badge
        current_version["requests"] = "2.32.0"
        app.refresh_snapshot()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "vuln" not in str(deps_panel.border_title)
        assert "VULN" not in str(deps_panel.table.get_row_at(0)[1])


@pytest.mark.asyncio
async def test_tui_python_panel_marks_current_env_version(
    tmp_path: Path, monkeypatch
) -> None:
    from pyenvy.core.models import EnvInfo, EnvKind, ProjectSnapshot, PythonVersionInfo
    from pyenvy.tui.widgets.python_panel import PythonPanel, PythonVersionItem

    active_env = EnvInfo(
        name=".venv",
        path=tmp_path / ".venv",
        python_executable=tmp_path / ".venv" / "Scripts" / "python.exe",
        python_version="3.15.3",
        kind=EnvKind.UV,
        is_active=True,
    )
    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        environments=[active_env],
        active_env=active_env,
        python_versions=[
            PythonVersionInfo(
                key="cpython-3.15.3",
                version="3.15.3",
                implementation="cpython",
                path=tmp_path / "py315",
                installed=True,
            ),
            PythonVersionInfo(
                key="cpython-3.14.7",
                version="3.14.7",
                implementation="cpython",
                path=tmp_path / "py314",
                installed=True,
            ),
            PythonVersionInfo(
                key="pypy-3.10.14",
                version="3.10.14",
                implementation="pypy",
                path=tmp_path / "pypy310",
                installed=True,
            ),
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    monkeypatch.setattr("pyenvy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyenvyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        py_panel = app.query_one("#python-panel", PythonPanel)
        items = list(py_panel.list_view.children)
        assert isinstance(items[0], PythonVersionItem)
        assert isinstance(items[1], PythonVersionItem)
        assert isinstance(items[2], PythonVersionItem)
        assert items[0].in_current_env is True
        assert items[1].in_current_env is False
        rendered_0 = str(items[0].query_one("Label").render())
        rendered_1 = str(items[1].query_one("Label").render())
        rendered_2 = str(items[2].query_one("Label").render())
        assert "[using in current env]" in rendered_0
        assert "[using in current env]" not in rendered_1
        assert "(cpython)" not in rendered_0
        assert "(cpython)" not in rendered_1
        assert "(pypy)" in rendered_2


@pytest.mark.asyncio
async def test_tui_dep_tree_modal_toggle_and_close(tmp_path: Path, monkeypatch) -> None:
    from conftest import create_fake_venv
    from pyenvy.core.dep_tree import build_dependency_graph
    from pyenvy.core.models import (
        DependencyRecord,
        DependencyStatus,
        EnvInfo,
        EnvKind,
        ProjectSnapshot,
    )
    from pyenvy.tui.widgets.tree_modal import DependencyTreeModal

    py_exe = create_fake_venv(tmp_path / ".venv", version="3.12.4", uv=True)
    active_env = EnvInfo(
        name=".venv",
        path=tmp_path / ".venv",
        python_executable=py_exe,
        python_version="3.12.4",
        kind=EnvKind.UV,
        is_active=True,
    )
    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        environments=[active_env],
        active_env=active_env,
        dependencies=[
            DependencyRecord(
                name="rich",
                display_name="rich",
                status=DependencyStatus.SYNCED,
                declared_spec=">=13.0",
                installed_version="15.0.0",
                imported_as=["rich"],
            )
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    graph = build_dependency_graph(
        {
            "textual": {"name": "textual", "version": "8.2.8", "requires": ["rich>=13.0"]},
            "rich": {"name": "rich", "version": "15.0.0", "requires": ["pygments>=2.14"]},
            "pygments": {"name": "pygments", "version": "2.21.1", "requires": []},
        }
    )

    monkeypatch.setattr("pyenvy.tui.app.build_snapshot", lambda **kwargs: snapshot)
    monkeypatch.setattr("pyenvy.tui.widgets.tree_modal.load_dependency_graph", lambda _: graph)

    app = PyenvyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("3")
        await pilot.press("t")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert len(app.screen_stack) == 2
        modal = app.screen
        assert isinstance(modal, DependencyTreeModal)
        assert modal.mode == "reverse"
        rev_children = [str(c.label) for c in modal.tree_widget.root.children]
        assert any("textual" in label for label in rev_children)

        # Toggle to Depends On via Tab
        await pilot.press("tab")
        await pilot.pause()
        assert modal.mode == "forward"
        fwd_children = [str(c.label) for c in modal.tree_widget.root.children]
        assert any("pygments" in label for label in fwd_children)

        # Close cleanly on Esc
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1


@pytest.mark.asyncio
async def test_tui_dep_tree_missing_pkg_shows_warning(tmp_path: Path, monkeypatch) -> None:
    from pyenvy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot

    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        dependencies=[
            DependencyRecord(
                name="opencv-python",
                display_name="opencv-python",
                status=DependencyStatus.MISSING,
                installed_version=None,
                imported_as=["cv2"],
            )
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    monkeypatch.setattr("pyenvy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyenvyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("3")
        await pilot.press("t")
        await pilot.pause()
        assert len(app.screen_stack) == 1


@pytest.mark.asyncio
async def test_tui_outdated_indicator_appears_and_clears_on_upgrade(
    tmp_path: Path, monkeypatch
) -> None:
    from pyenvy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot
    from pyenvy.tui.widgets.deps_panel import DepsPanel

    current_version = {"requests": "2.31.0"}
    check_calls: list[dict[str, str]] = []

    def fake_snapshot(**kwargs) -> ProjectSnapshot:
        return ProjectSnapshot(
            project_root=tmp_path,
            dependencies=[
                DependencyRecord(
                    name="requests",
                    display_name="requests",
                    status=DependencyStatus.SYNCED,
                    declared_spec=">=2.31.0",
                    installed_version=current_version["requests"],
                    imported_as=["requests"],
                ),
                DependencyRecord(
                    name="rich",
                    display_name="rich",
                    status=DependencyStatus.SYNCED,
                    declared_spec=">=13.0",
                    installed_version="15.0.0",
                    imported_as=["rich"],
                ),
            ],
            uv_available=True,
            uv_version="uv 0.11.32",
        )

    def fake_check_outdated(pkgs: dict[str, str], max_workers: int = 4) -> dict[str, str]:
        check_calls.append(dict(pkgs))
        return {k: "2.32.4" for k, v in pkgs.items() if k == "requests" and v == "2.31.0"}

    monkeypatch.setattr("pyenvy.tui.app.build_snapshot", fake_snapshot)
    monkeypatch.setattr("pyenvy.tui.app.check_outdated_packages", fake_check_outdated)

    app = PyenvyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        # Wait for snapshot worker + follow-up outdated worker
        await app.workers.wait_for_complete()
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        assert "1 outdated" in str(deps_panel.border_title)
        row_0_installed = str(deps_panel.table.get_row_at(0)[3])
        row_1_installed = str(deps_panel.table.get_row_at(1)[3])
        assert "2.31.0 ↑ 2.32.4" in row_0_installed
        assert "↑" not in row_1_installed
        assert len(check_calls) == 1

        # Same-version snapshot refresh preserves badge without re-querying PyPI
        app.refresh_snapshot()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "1 outdated" in str(deps_panel.border_title)
        assert len(check_calls) == 1

        # Upgrading package invalidates old badge and checks new version
        current_version["requests"] = "2.32.4"
        app.refresh_snapshot()
        await app.workers.wait_for_complete()
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "outdated" not in str(deps_panel.border_title)
        assert "↑" not in str(deps_panel.table.get_row_at(0)[3])
        assert len(check_calls) == 2
        assert check_calls[1] == {"requests": "2.32.4"}


@pytest.mark.asyncio
async def test_tui_version_modal_shows_import_locations_and_empty_state(
    tmp_path: Path, monkeypatch
) -> None:
    from pyenvy.core.models import (
        DependencyRecord,
        DependencyStatus,
        ImportLocation,
        ProjectSnapshot,
    )
    from pyenvy.core.pypi_client import PyPIVersionsResult
    from pyenvy.tui.widgets.version_modal import PackageVersionModal

    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        dependencies=[
            DependencyRecord(
                name="pillow",
                display_name="pillow",
                status=DependencyStatus.SYNCED,
                declared_spec=">=12.0",
                installed_version="13.0.0",
                imported_as=["PIL"],
                import_locations=[
                    ImportLocation(
                        file_path="src/app.py",
                        line_number=42,
                        module_name="PIL.Image",
                    )
                ],
            ),
            DependencyRecord(
                name="pytest-asyncio",
                display_name="pytest-asyncio",
                status=DependencyStatus.UNUSED,
                declared_spec=">=0.24",
                installed_version="1.5.0",
            ),
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
    )

    async def fake_fetch(pkg_name: str, include_prereleases: bool = False, timeout: float = 5.0):
        return PyPIVersionsResult(package_name=pkg_name, versions=["13.0.0", "1.5.0"])

    monkeypatch.setattr("pyenvy.tui.app.build_snapshot", lambda **kwargs: snapshot)
    monkeypatch.setattr("pyenvy.tui.widgets.version_modal.fetch_package_versions", fake_fetch)

    app = PyenvyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        # First row (pillow) has import locations
        await pilot.press("3")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, PackageVersionModal)
        assert modal.query("#version-locations")
        loc_line = modal.query_one(".loc-line")
        assert "src/app.py:42" in str(loc_line.render())
        assert "PIL.Image" in str(loc_line.render())
        await pilot.press("escape")
        await pilot.pause()

        # Second row (pytest-asyncio) has no import locations
        await pilot.press("j")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        empty_modal = app.screen
        assert isinstance(empty_modal, PackageVersionModal)
        assert not empty_modal.query("#version-locations")
        assert empty_modal.query("#version-locations-empty")
        await pilot.press("escape")
        await pilot.pause()
