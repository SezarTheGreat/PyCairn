"""Textual Pilot tests for PyvessyApp."""

from __future__ import annotations

from pathlib import Path

import pytest

from pyvessy.tui.app import PyvessyApp
from pyvessy.tui.widgets.command_log import CommandLogPanel


@pytest.mark.asyncio
async def test_tui_mounts_and_switches_panels(sample_project: Path) -> None:
    app = PyvessyApp(project_root=sample_project, enable_watcher=False)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.active_panel_id == "env-panel"
        assert app.title.startswith("PyVessy - ")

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
        "pyvessy.tui.app.get_terminal_title",
        lambda: "Windows PowerShell",
    )
    monkeypatch.setattr(
        "pyvessy.tui.app.set_terminal_title",
        lambda title, driver=None: recorded_titles.append(title),
    )

    app = PyvessyApp(project_root=sample_project, enable_watcher=False)
    async with app.run_test() as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "PyVessy - .venv" in recorded_titles

    assert recorded_titles[-1] == "Windows PowerShell"


@pytest.mark.asyncio
async def test_help_modal_opens_and_closes(sample_project: Path) -> None:
    app = PyvessyApp(project_root=sample_project, enable_watcher=False)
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
    from pyvessy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot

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
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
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
    from pyvessy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot
    from pyvessy.core.pypi_client import PyPIVersionsResult
    from pyvessy.tui.widgets.version_modal import PackageVersionModal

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
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    async def fake_fetch(pkg_name: str, include_prereleases: bool = False, timeout: float = 5.0):
        versions = ["13.1.0rc1", "13.1.0", "13.0.0", "12.1.0"] if include_prereleases else ["13.1.0", "13.0.0", "12.1.0"]
        return PyPIVersionsResult(package_name=pkg_name, versions=versions)

    monkeypatch.setattr("pyvessy.tui.widgets.version_modal.fetch_package_versions", fake_fetch)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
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
    from pyvessy.core.models import (
        DependencyRecord,
        DependencyStatus,
        ProjectSnapshot,
        VulnerabilityInfo,
    )
    from pyvessy.core.pypi_client import PyPIVersionsResult
    from pyvessy.core.vuln_auditor import AuditResult
    from pyvessy.tui.widgets.deps_panel import DepsPanel
    from pyvessy.tui.widgets.version_modal import PackageVersionModal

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

    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", fake_snapshot)
    monkeypatch.setattr("pyvessy.tui.app.audit_installed_packages", fake_audit)
    monkeypatch.setattr("pyvessy.tui.widgets.version_modal.fetch_package_versions", fake_fetch)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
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

        # Opening modal on vulnerable package in Dependencies tab shows #version-vulns
        deps_panel.show_deps_tab()
        await pilot.pause()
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
    from pyvessy.core.models import EnvInfo, EnvKind, ProjectSnapshot, PythonVersionInfo
    from pyvessy.tui.widgets.python_panel import PythonPanel, PythonVersionItem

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
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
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
    from pyvessy.core.dep_tree import build_dependency_graph
    from pyvessy.core.models import (
        DependencyRecord,
        DependencyStatus,
        EnvInfo,
        EnvKind,
        ProjectSnapshot,
    )
    from pyvessy.tui.widgets.tree_modal import DependencyTreeModal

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

    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)
    monkeypatch.setattr("pyvessy.tui.widgets.deps_panel.load_dependency_graph", lambda _: graph)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("3")
        await pilot.press("t")
        await app.workers.wait_for_complete()
        await pilot.pause()

        from pyvessy.tui.widgets.deps_panel import DepsPanel

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        assert deps_panel.is_tree_tab_active
        assert deps_panel._tree_mode == "reverse"
        rev_children = [str(c.label) for c in deps_panel.tree_widget.root.children]
        assert any("textual" in label for label in rev_children)

        # Toggle to Depends On via v
        await pilot.press("v")
        await pilot.pause()
        assert deps_panel._tree_mode == "forward"
        fwd_children = [str(c.label) for c in deps_panel.tree_widget.root.children]
        assert any("pygments" in label for label in fwd_children)

        # Return cleanly to Dependencies tab
        deps_panel.show_deps_tab()
        await pilot.pause()
        assert deps_panel.active_tab_id == "tab-deps"




@pytest.mark.asyncio
async def test_tui_dep_tree_missing_pkg_shows_warning(tmp_path: Path, monkeypatch) -> None:
    from pyvessy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot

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
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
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
    from pyvessy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot
    from pyvessy.tui.widgets.deps_panel import DepsPanel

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

    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", fake_snapshot)
    monkeypatch.setattr("pyvessy.tui.app.check_outdated_packages", fake_check_outdated)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        # Wait for snapshot worker + follow-up outdated worker
        await app.workers.wait_for_complete()
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        assert "1 outdated" in str(deps_panel.border_title)
        row_0_installed = str(deps_panel.table.get_row_at(0)[4])
        row_1_installed = str(deps_panel.table.get_row_at(1)[4])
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
    from pyvessy.core.models import (
        DependencyRecord,
        DependencyStatus,
        ImportLocation,
        ProjectSnapshot,
    )
    from pyvessy.core.pypi_client import PyPIVersionsResult
    from pyvessy.tui.widgets.version_modal import PackageVersionModal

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

    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)
    monkeypatch.setattr("pyvessy.tui.widgets.version_modal.fetch_package_versions", fake_fetch)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        from pyvessy.tui.widgets.deps_panel import DepsPanel

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        pillow_idx = next(
            idx for idx, d in enumerate(deps_panel._visible_deps) if d.name == "pillow"
        )
        pytest_idx = next(
            idx for idx, d in enumerate(deps_panel._visible_deps) if d.name == "pytest-asyncio"
        )

        # pillow has import locations
        await pilot.press("3")
        deps_panel.table.move_cursor(row=pillow_idx)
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

        # pytest-asyncio has no import locations
        deps_panel.table.move_cursor(row=pytest_idx)
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        empty_modal = app.screen
        assert isinstance(empty_modal, PackageVersionModal)
        assert not empty_modal.query("#version-locations")
        assert empty_modal.query("#version-locations-empty")
        await pilot.press("escape")
        await pilot.pause()


@pytest.mark.asyncio
async def test_tui_python_pin_badge_mismatch_and_shift_p(
    tmp_path: Path, monkeypatch
) -> None:
    from pyvessy.core.env_manager import CommandResult
    from pyvessy.core.models import EnvInfo, EnvKind, ProjectSnapshot, PythonVersionInfo
    from pyvessy.tui.widgets.header_bar import HeaderBar
    from pyvessy.tui.widgets.python_panel import PythonPanel, PythonVersionItem

    pinned = {"ver": "3.14"}
    pin_calls: list[str] = []

    active_env = EnvInfo(
        name=".venv",
        path=tmp_path / ".venv",
        python_executable=tmp_path / ".venv" / "Scripts" / "python.exe",
        python_version="3.15.3",
        kind=EnvKind.UV,
        is_active=True,
    )

    def fake_snapshot(**kwargs) -> ProjectSnapshot:
        return ProjectSnapshot(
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
            ],
            uv_available=True,
            uv_version="uv 0.11.32",
            pinned_python_version=pinned["ver"],
        )

    async def fake_pin(project_root: Path, version: str, on_output=None) -> CommandResult:
        pin_calls.append(version)
        pinned["ver"] = version
        return CommandResult(command=["uv", "python", "pin", version], returncode=0)

    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", fake_snapshot)
    monkeypatch.setattr("pyvessy.tui.app.pin_python_version", fake_pin)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        header = app.query_one("#header-bar", HeaderBar)
        assert "PIN: 3.14 (mismatch)" in str(header.render())

        py_panel = app.query_one("#python-panel", PythonPanel)
        items = list(py_panel.list_view.children)
        assert isinstance(items[1], PythonVersionItem)
        assert items[1].is_pinned is True
        assert "[pinned]" in str(items[1].query_one("Label").render())

        # Focus Panel [2] and press Shift+P on 3.15.3 to pin it
        await pilot.press("2")
        await pilot.press("P")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert pin_calls == ["3.15.3"]
        header_after = str(header.render())
        assert "PIN: 3.15.3" in header_after
        assert "mismatch" not in header_after


@pytest.mark.asyncio
async def test_tui_sync_modal_opens_detects_manifests_and_confirms_overwrite(
    tmp_path: Path, monkeypatch
) -> None:
    from conftest import create_fake_venv
    from pyvessy.core.env_manager import CommandResult
    from pyvessy.core.models import EnvInfo, EnvKind, ProjectSnapshot
    from pyvessy.tui.screens.modals import ConfirmModal, InputModal
    from pyvessy.tui.widgets.sync_modal import ManifestSyncModal

    (tmp_path / "requirements.txt").write_text("rich==15.0.0\n", encoding="utf-8")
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
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    exported: list[Path] = []

    async def fake_export(project_root: Path, venv_python, output_file: Path, on_output=None):
        exported.append(output_file)
        return CommandResult(command=["uv", "pip", "freeze"], returncode=0)

    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)
    monkeypatch.setattr("pyvessy.tui.app.export_requirements", fake_export)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("3")
        await pilot.press("e")
        await pilot.pause()
        assert isinstance(app.screen, ManifestSyncModal)
        assert app.screen.has_pyproject is False
        assert app.screen.has_requirements is True
        assert app.screen._actions["lock"].enabled is False
        assert app.screen._actions["sync"].enabled is True

        # Trigger export -> opens InputModal (pre-filled with requirements.txt)
        await pilot.press("2")
        await pilot.pause()
        assert isinstance(app.screen, InputModal)

        # Submitting existing filename opens ConfirmModal
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmModal)

        # Confirm overwrite
        await pilot.click("#ok-btn")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert exported == [tmp_path / "requirements.txt"]

        # Re-open and close cleanly on Esc
        await pilot.press("e")
        await pilot.pause()
        assert isinstance(app.screen, ManifestSyncModal)
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1



@pytest.mark.asyncio
async def test_tui_env_sizes_populate_and_cache_tab_opens(
    tmp_path: Path, monkeypatch
) -> None:
    from conftest import create_fake_venv
    from pyvessy.core.models import EnvInfo, EnvKind, ProjectSnapshot
    from pyvessy.tui.widgets.env_panel import EnvItem, EnvPanel

    py_exe = create_fake_venv(tmp_path / ".venv", version="3.15.3", uv=True)
    active_env = EnvInfo(
        name=".venv",
        path=tmp_path / ".venv",
        python_executable=py_exe,
        python_version="3.15.3",
        kind=EnvKind.UV,
        is_active=True,
    )
    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        environments=[active_env],
        active_env=active_env,
        uv_available=True,
        uv_version="uv 0.11.32",
    )

    async def fake_cache_info():
        return tmp_path / "uv-cache", 256 * 1024 * 1024

    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)
    monkeypatch.setattr("pyvessy.tui.app.get_directory_size", lambda p: 148 * 1024 * 1024)
    monkeypatch.setattr("pyvessy.tui.widgets.env_panel.get_uv_cache_info", fake_cache_info)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

        env_panel = app.query_one("#env-panel", EnvPanel)
        item = list(env_panel.list_view.children)[0]
        assert isinstance(item, EnvItem)
        assert "148 MB" in str(item.query_one("Label").render())

        # Press Shift+C in Panel [1] to switch to Cache tab
        await pilot.press("1")
        await pilot.press("C")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert env_panel.active_tab_id == "tab-cache"
        info_txt = str(env_panel.query_one("#cache-tab-info").render())
        assert "256 MB" in info_txt


@pytest.mark.asyncio
async def test_tui_conda_and_poetry_badges_and_delete_guard(
    tmp_path: Path, monkeypatch
) -> None:
    from pyvessy.core.models import EnvInfo, EnvKind, ProjectSnapshot
    from pyvessy.tui.widgets.env_panel import EnvItem, EnvPanel

    proj = tmp_path / "proj"
    proj.mkdir()
    ext_conda = tmp_path / "conda_envs" / "ml-env"
    (ext_conda / "conda-meta").mkdir(parents=True)
    ext_poetry = tmp_path / "poetry" / "proj-py312"
    ext_poetry.mkdir(parents=True)

    conda_env = EnvInfo(
        name="ml-env",
        path=ext_conda,
        python_executable=ext_conda / "python.exe",
        python_version="3.11.9",
        kind=EnvKind.CONDA,
        is_active=True,
    )
    poetry_env = EnvInfo(
        name="proj-py312",
        path=ext_poetry,
        python_executable=ext_poetry / "Scripts" / "python.exe",
        python_version="3.12.4",
        kind=EnvKind.POETRY,
        is_active=False,
    )
    snapshot = ProjectSnapshot(
        project_root=proj,
        environments=[conda_env, poetry_env],
        active_env=conda_env,
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=proj, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        env_panel = app.query_one("#env-panel", EnvPanel)
        items = list(env_panel.list_view.children)
        assert isinstance(items[0], EnvItem)
        assert isinstance(items[1], EnvItem)
        assert "[conda]" in str(items[0].query_one("Label").render())
        assert "[poetry]" in str(items[1].query_one("Label").render())

        # Pressing d on external Conda env must NOT open ConfirmModal
        await pilot.press("1")
        await pilot.press("d")
        await pilot.pause()
        assert len(app.screen_stack) == 1
        assert app.query_one("#command-log-panel", CommandLogPanel).has_class("visible")


@pytest.mark.asyncio
async def test_tui_shift_i_ignores_unused_and_respects_check_outdated_false(
    tmp_path: Path, monkeypatch
) -> None:
    from pyvessy.core.config import load_config
    from pyvessy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot
    from pyvessy.tui.widgets.deps_panel import DepsPanel

    outdated_called = False

    def fake_check_outdated(pkgs, **kw):
        nonlocal outdated_called
        outdated_called = True
        return {}

    def fake_snapshot(**kwargs) -> ProjectSnapshot:
        cfg = load_config(tmp_path)
        status = (
            DependencyStatus.IGNORED
            if "pytest-asyncio" in cfg.ignore_unused
            else DependencyStatus.UNUSED
        )
        return ProjectSnapshot(
            project_root=tmp_path,
            dependencies=[
                DependencyRecord(
                    name="pytest-asyncio",
                    display_name="pytest-asyncio",
                    status=status,
                    declared_spec=">=0.24",
                    installed_version="1.5.0",
                )
            ],
            uv_available=True,
            uv_version="uv 0.11.32",
            check_outdated=False,
        )

    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", fake_snapshot)
    monkeypatch.setattr("pyvessy.tui.app.check_outdated_packages", fake_check_outdated)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert outdated_called is False
        deps_panel = app.query_one("#deps-panel", DepsPanel)
        assert "1 unused" in str(deps_panel.border_title)

        await pilot.press("3")
        await pilot.press("I")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert (tmp_path / ".pyvessy.toml").is_file()
        assert "0 unused" in str(deps_panel.border_title)
        assert "1 ignored" in str(deps_panel.border_title)
        assert "IGNORED" in str(deps_panel.table.get_row_at(0)[1])


@pytest.mark.asyncio
async def test_tui_tabbed_workspace_and_global_tab_cycling(
    tmp_path: Path, monkeypatch
) -> None:
    from pyvessy.core.models import DependencyRecord, DependencyStatus, ProjectSnapshot
    from pyvessy.tui.widgets.deps_panel import DepsPanel
    from pyvessy.tui.widgets.env_panel import EnvPanel
    from pyvessy.tui.widgets.python_panel import PythonPanel

    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        dependencies=[
            DependencyRecord(
                name="requests",
                display_name="requests",
                status=DependencyStatus.SYNCED,
                installed_version="2.32.0",
            ),
            DependencyRecord(
                name="rich",
                display_name="rich",
                status=DependencyStatus.SYNCED,
                installed_version="13.9.0",
            ),
        ],
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        env_panel = app.query_one("#env-panel", EnvPanel)
        py_panel = app.query_one("#python-panel", PythonPanel)
        deps_panel = app.query_one("#deps-panel", DepsPanel)

        assert "[1] Context" in str(env_panel.border_title)
        assert "[2] Runtime" in str(py_panel.border_title)
        assert "[3] Packages" in str(deps_panel.border_title)
        assert "1 of 2" in str(deps_panel.border_subtitle)

        # Panel [1] cycling with ] / [
        await pilot.press("1")
        assert env_panel.active_tab_id == "tab-envs"
        await pilot.press("]")
        assert env_panel.active_tab_id == "tab-manifests"
        await pilot.press("]")
        assert env_panel.active_tab_id == "tab-cache"
        await pilot.press("[")
        assert env_panel.active_tab_id == "tab-manifests"

        # Panel [2] cycling via number key `2` from Panel [1]
        await pilot.press("2")
        assert app.active_panel_id == "python-panel"
        assert py_panel.active_tab_id == "tab-py-versions"
        await pilot.press("]")
        assert py_panel.active_tab_id == "tab-project"

        # Panel [3] direct shortcuts
        await pilot.press("s")
        assert deps_panel.active_tab_id == "tab-pypi"
        await pilot.press("escape")
        await pilot.press("Q")
        assert deps_panel.active_tab_id == "tab-queue"
        await pilot.press("[")
        assert deps_panel.active_tab_id == "tab-tree"


@pytest.mark.asyncio
async def test_tui_intro_panel_state_machine(tmp_path: Path, monkeypatch) -> None:
    from pyvessy.core.models import ProjectSnapshot
    from pyvessy.tui.intro_panel import IntroPanel

    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        intro = app.query_one("#intro-panel", IntroPanel)
        log_panel = app.query_one("#command-log-panel", CommandLogPanel)

        assert not intro.has_class("visible")
        assert not log_panel.has_class("visible")

        # Start in panel 2, open intro with 0
        await pilot.press("2")
        assert app.active_panel_id == "python-panel"
        await pilot.press("0")
        await pilot.pause()
        assert intro.has_class("visible")
        assert not log_panel.has_class("visible")

        # Pressing Esc while intro is open closes it and restores previous focus
        await pilot.press("escape")
        await pilot.pause()
        assert not intro.has_class("visible")
        assert app.active_panel_id == "python-panel"

        # Pressing 0 then l swaps intro for Command Log
        await pilot.press("0")
        await pilot.pause()
        assert intro.has_class("visible")
        await pilot.press("l")
        await pilot.pause()
        assert not intro.has_class("visible")
        assert log_panel.has_class("visible")

        # Pressing 0 while Command Log is open hides Command Log and shows intro
        await pilot.press("0")
        await pilot.pause()
        assert intro.has_class("visible")
        assert not log_panel.has_class("visible")

        # Pressing 3 focuses panel 3 while keeping intro open
        await pilot.press("3")
        await pilot.pause()
        assert intro.has_class("visible")
        assert app.active_panel_id == "deps-panel"
