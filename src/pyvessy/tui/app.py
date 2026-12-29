"""Main Textual application for pyvessy."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import DataTable

from pyvessy.core.auditor import run_pip_check, scan_installed_licenses
from pyvessy.core.config import add_ignored_unused_package, remove_ignored_unused_package
from pyvessy.core.download_manager import DownloadManager, DownloadTask, TaskMode, TaskStatus
from pyvessy.core.env_detector import format_size, get_directory_size, is_external_env
from pyvessy.core.env_manager import (
    DryRunDiff,
    build_activated_subshell_env,
    capture_freeze,
    clean_uv_cache,
    create_venv,
    declare_package,
    delete_venv,
    dry_run_install,
    dry_run_uninstall,
    export_requirements,
    get_activate_command,
    get_activated_subshell_command,
    get_uv_cache_info,
    install_packages,
    install_python_version,
    lock_project,
    pin_package_version,
    pin_python_version,
    prune_uv_cache,
    restore_from_freeze,
    sync_environment,
    uninstall_packages,
)
from pyvessy.core.history import SessionHistory
from pyvessy.core.models import (
    DependencyConflict,
    DependencyRecord,
    DependencyStatus,
    EnvInfo,
    EnvKind,
    LicenseInfo,
    ProjectSnapshot,
    VulnerabilityInfo,
)
from pyvessy.core.pypi_client import check_outdated_packages
from pyvessy.core.python_manager import (
    get_default_python_dir,
    load_python_user_config,
    save_python_custom_dir,
    set_global_python,
    uninstall_python,
    upgrade_python,
)
from pyvessy.core.size_calculator import compute_package_sizes
from pyvessy.core.snapshot import build_snapshot
from pyvessy.core.vuln_auditor import audit_installed_packages
from pyvessy.core.watcher import watch_project
from pyvessy.tui.clipboard import copy_text
from pyvessy.tui.diff_preview_modal import DiffPreviewModal
from pyvessy.tui.intro_panel import IntroPanel, IntroStatusBox
from pyvessy.tui.pypi_browser_modal import PyPIBrowserModal
from pyvessy.tui.python_download_modal import PythonDownloadModal
from pyvessy.tui.queue_drawer import QueueDrawer, TaskFinished, TaskUpdated
from pyvessy.tui.screens.modals import ConfirmModal, CreateVenvModal, HelpModal, InputModal
from pyvessy.tui.terminal_title import get_terminal_title, set_terminal_title
from pyvessy.tui.widgets.cache_modal import CacheCleanupModal
from pyvessy.tui.widgets.command_log import CommandLogPanel
from pyvessy.tui.widgets.deps_panel import DepsPanel
from pyvessy.tui.widgets.env_panel import EnvPanel
from pyvessy.tui.widgets.footer_bar import FooterBar
from pyvessy.tui.widgets.header_bar import HeaderBar
from pyvessy.tui.widgets.python_panel import PythonPanel
from pyvessy.tui.widgets.sync_modal import ManifestSyncModal
from pyvessy.tui.widgets.tree_modal import DependencyTreeModal
from pyvessy.tui.widgets.version_modal import PackageVersionModal


class PyvessyApp(App[None]):
    """lazygit-style interactive TUI for Python environments and dependencies."""

    CSS_PATH = "styles.tcss"
    TITLE = "PyVessy"

    BINDINGS = [
        Binding("q", "quit", "Quit", show=False),
        Binding("Q", "toggle_queue_drawer", "Queue", show=False),
        Binding("r", "refresh", "Refresh", show=False),
        Binding("0", "toggle_intro", "Intro", show=False),
        Binding("1", "focus_panel('env-panel')", "Context", show=False),
        Binding("2", "focus_panel('python-panel')", "Runtime", show=False),
        Binding("3", "focus_panel('deps-panel')", "Packages", show=False),
        Binding("tab", "next_panel", "Next Panel", show=False, priority=True),
        Binding("shift+tab", "prev_panel", "Prev Panel", show=False, priority=True),
        Binding("left_square_bracket", "prev_tab", "Previous Tab", show=False),
        Binding("right_square_bracket", "next_tab", "Next Tab", show=False),
        Binding("slash", "toggle_filter", "Filter", show=False),
        Binding("escape", "handle_escape", "Escape", show=False),
        Binding("l", "toggle_log", "Toggle Log", show=False),
        Binding("question_mark", "show_help", "Help", show=False),
        Binding("p", "toggle_all_pythons", "All Pythons", show=False),
        Binding("P", "pin_selected_python", "Pin Python", show=False),
        Binding("n", "new_venv", "New Venv", show=False),
        Binding("d", "context_d", "Delete / Declare", show=False),
        Binding("a", "activate_subshell", "Activate", show=False),
        Binding("A", "audit_vulnerabilities", "Audit", show=False),
        Binding("c", "copy_activate_cmd", "Copy Activate", show=False),
        Binding("C", "open_cache_modal", "uv Cache", show=False),
        Binding("i", "context_install", "Install", show=False),
        Binding("I", "ignore_selected_pkg", "Ignore Unused", show=False),
        Binding("u", "upgrade_selected_pkg", "Upgrade", show=False),
        Binding("x", "uninstall_selected_pkg", "Uninstall", show=False),
        Binding("s", "open_pypi_browser", "Search PyPI", show=False),
        Binding("y", "yank_context", "Yank", show=False),
        Binding("z", "undo_last", "Undo", show=False),
        Binding("t", "open_dep_tree", "Dependency Tree", show=False),
        Binding("e", "open_sync_modal", "Manifest & Sync", show=False),
    ]

    _PANEL_ORDER = ("env-panel", "python-panel", "deps-panel")

    def __init__(self, project_root: Path | None = None, enable_watcher: bool = True) -> None:
        super().__init__()
        self.project_root = (project_root or Path.cwd()).resolve()
        self.title = f"PyVessy - {self.project_root.name}"
        self.enable_watcher = enable_watcher
        self.snapshot: ProjectSnapshot | None = None
        self.selected_env_path: Path | None = None
        self.include_downloadable_pythons: bool = False
        self._active_panel_idx: int = 0
        self._watching: bool = False
        self._watch_stop: asyncio.Event | None = None
        self._original_terminal_title: str | None = None
        self._audit_cache: dict[tuple[str, str], list[VulnerabilityInfo]] = {}
        self._outdated_cache: dict[tuple[str, str], str | None] = {}
        self._env_size_cache: dict[Path, int] = {}
        self._pkg_sizes_cache: dict[Path, dict[str, int]] = {}
        self._conflicts_cache: dict[Path, list[DependencyConflict]] = {}
        self._licenses_cache: dict[Path, list[LicenseInfo]] = {}
        self._history = SessionHistory(max_size=10)
        self._last_config_warning: str | None = None
        self._previous_focus: Widget | None = None
        self.download_manager = DownloadManager(
            max_concurrency=2,
            on_update=lambda task: self.post_message(TaskUpdated(task)),
            on_complete=lambda task: self.post_message(TaskFinished(task)),
            on_log=self._log,
        )

    def compose(self) -> ComposeResult:
        yield HeaderBar(id="header-bar")
        with Horizontal(id="main-container"):
            with Vertical(id="left-column"):
                yield IntroStatusBox(
                    target_name=self.project_root.name,
                    id="intro-status-box",
                )
                yield EnvPanel(id="env-panel", classes="panel-box")
                yield PythonPanel(id="python-panel", classes="panel-box")
            with Vertical(id="right-column"):
                yield DepsPanel(id="deps-panel", classes="panel-box")
        yield IntroPanel(id="intro-panel")
        yield CommandLogPanel(id="command-log-panel")
        yield FooterBar(id="footer-bar")

    def on_mount(self) -> None:
        self._original_terminal_title = get_terminal_title()
        set_terminal_title(self.title, getattr(self, "_driver", None))
        self.download_manager.start()
        self.query_one("#deps-panel", DepsPanel).set_download_manager(self.download_manager)
        self.action_focus_panel("env-panel")
        self.refresh_snapshot()
        if self.enable_watcher:
            self._start_watcher()

    async def on_unmount(self) -> None:
        if self._watch_stop is not None:
            self._watch_stop.set()
        await self.download_manager.shutdown()
        set_terminal_title(
            self._original_terminal_title or "",
            getattr(self, "_driver", None),
        )

    @property
    def active_panel_id(self) -> str:
        return self._PANEL_ORDER[self._active_panel_idx]

    @property
    def intro_panel(self) -> IntroPanel:
        return self.query_one("#intro-panel", IntroPanel)

    @property
    def command_log(self) -> CommandLogPanel:
        return self.query_one("#command-log-panel", CommandLogPanel)

    def _log(self, line: str) -> None:
        self.command_log.write_line(line)

    @work(thread=True, exclusive=True, group="snapshot")
    def refresh_snapshot(self) -> None:
        """Run full project inspection in a background worker thread."""
        self.call_from_thread(self._set_busy, True)
        snapshot = build_snapshot(
            project_root=self.project_root,
            selected_env_path=self.selected_env_path,
            include_downloadable_pythons=self.include_downloadable_pythons,
        )
        self.call_from_thread(self._apply_snapshot, snapshot)

    @work(exclusive=True, group="watcher")
    async def _start_watcher(self) -> None:
        self._watch_stop = asyncio.Event()
        self._watching = True
        try:
            async for _batch in watch_project(
                self.project_root,
                active_env_path=self.selected_env_path,
                stop_event=self._watch_stop,
            ):
                self.refresh_snapshot()
        except Exception:
            self._watching = False

    def _set_busy(self, busy: bool) -> None:
        if self.snapshot is not None:
            self.query_one("#header-bar", HeaderBar).update_from_snapshot(
                self.snapshot, watching=self._watching, busy=busy
            )

    def _overlay_audit_results(self, deps: list[DependencyRecord]) -> None:
        for dep in deps:
            if dep.installed_version:
                key = (dep.name, dep.installed_version)
                if key in self._audit_cache:
                    dep.vulnerabilities = list(self._audit_cache[key])
            else:
                dep.vulnerabilities = []

    def _overlay_outdated_results(self, deps: list[DependencyRecord]) -> None:
        for dep in deps:
            if dep.installed_version:
                key = (dep.name, dep.installed_version)
                if key in self._outdated_cache:
                    dep.latest_version = self._outdated_cache[key]
            else:
                dep.latest_version = None

    def _overlay_env_sizes(self, envs: list[EnvInfo]) -> None:
        for env in envs:
            env.size_bytes = self._env_size_cache.get(env.path)

    def _invalidate_env_size(self, env_path: Path | None) -> None:
        if env_path is not None:
            self._env_size_cache.pop(env_path.resolve(), None)

    def _apply_snapshot(self, snapshot: ProjectSnapshot) -> None:
        self.snapshot = snapshot
        if snapshot.active_env:
            self.selected_env_path = snapshot.active_env.path
            self.title = f"PyVessy - {snapshot.active_env.name}"
            self.query_one("#intro-status-box", IntroStatusBox).update_target(
                snapshot.active_env.name
            )
        else:
            self.title = f"PyVessy - {snapshot.project_root.name}"
            self.query_one("#intro-status-box", IntroStatusBox).update_target(
                snapshot.project_root.name
            )
        set_terminal_title(self.title, getattr(self, "_driver", None))
        self._overlay_audit_results(snapshot.dependencies)
        self._overlay_outdated_results(snapshot.dependencies)
        self._overlay_env_sizes(snapshot.environments)
        if snapshot.active_env is not None:
            env_path = snapshot.active_env.path
            pkg_sizes = self._pkg_sizes_cache.get(env_path, {})
            conflicts = self._conflicts_cache.get(env_path, [])
            conflicts_by_pkg: dict[str, list[DependencyConflict]] = {}
            for c in conflicts:
                conflicts_by_pkg.setdefault(c.package, []).append(c)
            for dep in snapshot.dependencies:
                dep.size_bytes = pkg_sizes.get(dep.name)
                dep.conflicts = conflicts_by_pkg.get(dep.name, [])
            licenses = self._licenses_cache.get(env_path, [])
            self.query_one("#deps-panel", DepsPanel).update_audit_health(conflicts, licenses)

        self.query_one("#header-bar", HeaderBar).update_from_snapshot(
            snapshot, watching=self._watching, busy=False
        )
        env_panel = self.query_one("#env-panel", EnvPanel)
        env_panel.update_envs(snapshot.environments, snapshot.active_env)
        env_panel.update_manifests(snapshot)
        py_panel = self.query_one("#python-panel", PythonPanel)
        py_panel.update_versions(
            snapshot.python_versions,
            active_python_version=(
                snapshot.active_env.python_version if snapshot.active_env else None
            ),
            pinned_python_version=snapshot.pinned_python_version,
        )
        py_panel.update_project_summary(snapshot)
        self.query_one("#deps-panel", DepsPanel).update_dependencies(
            snapshot.dependencies
        )

        if snapshot.config_warning and snapshot.config_warning != self._last_config_warning:
            self._last_config_warning = snapshot.config_warning
            self._log(f"[warning] {snapshot.config_warning}")
            self.notify(snapshot.config_warning, severity="warning")
        elif not snapshot.config_warning:
            self._last_config_warning = None

        unchecked = {
            dep.name: dep.installed_version
            for dep in snapshot.dependencies
            if dep.installed_version
            and (dep.name, dep.installed_version) not in self._outdated_cache
        }
        if snapshot.check_outdated and unchecked:
            self._run_outdated_check(unchecked)

        unsized_envs = [
            env.path
            for env in snapshot.environments
            if not env.is_broken and env.path not in self._env_size_cache
        ]
        if unsized_envs:
            self._run_env_size_scan(unsized_envs)

        if snapshot.active_env is not None and not snapshot.active_env.is_broken:
            env_path = snapshot.active_env.path
            py_exe = snapshot.active_env.python_executable
            if env_path not in self._pkg_sizes_cache:
                self._run_pkg_size_scan(env_path)
            if env_path not in self._conflicts_cache:
                self._run_env_health_audit(env_path, py_exe)

    @work(exclusive=True, group="pkg_sizes")
    async def _run_pkg_size_scan(self, env_path: Path) -> None:
        sizes = await compute_package_sizes(env_path)
        self._pkg_sizes_cache[env_path] = sizes
        if self.snapshot is not None and self.snapshot.active_env and self.snapshot.active_env.path == env_path:
            for dep in self.snapshot.dependencies:
                dep.size_bytes = sizes.get(dep.name)
            self.query_one("#deps-panel", DepsPanel).update_dependencies(
                self.snapshot.dependencies
            )

    @work(exclusive=True, group="env_health")
    async def _run_env_health_audit(self, env_path: Path, py_exe: Path) -> None:
        conflicts = await run_pip_check(py_exe, cwd=self.project_root)
        licenses = await scan_installed_licenses(env_path)
        self._conflicts_cache[env_path] = conflicts
        self._licenses_cache[env_path] = licenses
        if self.snapshot is not None and self.snapshot.active_env and self.snapshot.active_env.path == env_path:
            conflicts_by_pkg: dict[str, list[DependencyConflict]] = {}
            for c in conflicts:
                conflicts_by_pkg.setdefault(c.package, []).append(c)
            for dep in self.snapshot.dependencies:
                dep.conflicts = conflicts_by_pkg.get(dep.name, [])
            deps_panel = self.query_one("#deps-panel", DepsPanel)
            deps_panel.update_audit_health(conflicts, licenses)
            deps_panel.update_dependencies(self.snapshot.dependencies)

    @work(thread=True, exclusive=True, group="env_sizes")
    def _run_env_size_scan(self, paths: list[Path]) -> None:
        sizes: dict[Path, int] = {}
        for p in paths:
            sizes[p] = get_directory_size(p)
        self.call_from_thread(self._apply_env_sizes, sizes)

    def _apply_env_sizes(self, sizes: dict[Path, int]) -> None:
        self._env_size_cache.update(sizes)
        if self.snapshot is not None:
            self._overlay_env_sizes(self.snapshot.environments)
            self.query_one("#env-panel", EnvPanel).update_envs(
                self.snapshot.environments, self.snapshot.active_env
            )

    @work(thread=True, exclusive=True, group="outdated")
    def _run_outdated_check(self, unchecked: dict[str, str]) -> None:
        outdated = check_outdated_packages(unchecked, max_workers=4)
        self.call_from_thread(self._apply_outdated_results, unchecked, outdated)

    def _apply_outdated_results(
        self,
        checked: dict[str, str],
        outdated: dict[str, str],
    ) -> None:
        for name, installed_ver in checked.items():
            self._outdated_cache[(name, installed_ver)] = outdated.get(name)
        if self.snapshot is not None:
            self._overlay_outdated_results(self.snapshot.dependencies)
            self.query_one("#deps-panel", DepsPanel).update_dependencies(
                self.snapshot.dependencies
            )

    def action_audit_vulnerabilities(self) -> None:
        self.action_focus_panel("deps-panel")
        self.query_one("#deps-panel", DepsPanel).show_audit_tab()
        if self.snapshot is None:
            self.notify("Project snapshot not ready yet.", severity="warning")
            return
        targets = [
            (dep.name, dep.installed_version)
            for dep in self.snapshot.dependencies
            if dep.installed_version
        ]
        if not targets:
            self.notify("No installed packages to audit.")
            return
        self._run_vuln_audit(targets)

    @work(thread=True, exclusive=True, group="audit")
    def _run_vuln_audit(self, targets: list[tuple[str, str]]) -> None:
        self.call_from_thread(self.command_log.show)
        self.call_from_thread(
            self._log,
            f"Auditing {len(targets)} installed package(s) via OSV.dev...",
        )
        result = audit_installed_packages(targets)
        if result.error:
            self.call_from_thread(self._log, f"[error] {result.error}")
            self.call_from_thread(self.notify, result.error, severity="warning")
            return

        for warning in result.warnings:
            self.call_from_thread(self._log, f"[warning] {warning}")

        self.call_from_thread(self._apply_audit_result, result)

    def _apply_audit_result(self, result) -> None:
        self._audit_cache.update(result.vulnerabilities_by_pkg)
        if self.snapshot is not None:
            self._overlay_audit_results(self.snapshot.dependencies)
            self.query_one("#deps-panel", DepsPanel).update_dependencies(
                self.snapshot.dependencies
            )

        vulnerable_items = [
            (pkg, ver, vulns)
            for (pkg, ver), vulns in result.vulnerabilities_by_pkg.items()
            if vulns
        ]
        cache_note = f" ({result.cached_count} cached)" if result.cached_count else ""
        if vulnerable_items:
            total_advisories = sum(len(v) for _, _, v in vulnerable_items)
            pkg_word = "package" if len(vulnerable_items) == 1 else "packages"
            adv_word = "advisory" if total_advisories == 1 else "advisories"
            summary = (
                f"OSV audit complete{cache_note}: "
                f"{len(vulnerable_items)} vulnerable {pkg_word} ({total_advisories} {adv_word})"
            )
            self._log(summary)
            for pkg, ver, vulns in vulnerable_items:
                self._log(f"  - {pkg}=={ver}: {len(vulns)} advisory(ies)")
            self.notify(summary, severity="warning")
        else:
            summary = f"OSV audit complete{cache_note}: no known vulnerabilities found."
            self._log(summary)
            self.notify(summary)

    def action_refresh(self) -> None:
        self.refresh_snapshot()

    def action_focus_panel(self, panel_id: str) -> None:
        if panel_id in self._PANEL_ORDER:
            self._active_panel_idx = self._PANEL_ORDER.index(panel_id)
        panel = self.query_one(f"#{panel_id}")
        if hasattr(panel, "focus_panel"):
            panel.focus_panel()
        self.query_one("#footer-bar", FooterBar).set_context(panel_id)

    def action_next_panel(self) -> None:
        if isinstance(self.screen, DependencyTreeModal):
            self.screen.action_toggle_view()
            return
        if len(self.screen_stack) > 1:
            return
        self._active_panel_idx = (self._active_panel_idx + 1) % len(self._PANEL_ORDER)
        self.action_focus_panel(self._PANEL_ORDER[self._active_panel_idx])

    def action_prev_panel(self) -> None:
        if isinstance(self.screen, DependencyTreeModal):
            self.screen.action_toggle_view()
            return
        if len(self.screen_stack) > 1:
            return
        self._active_panel_idx = (self._active_panel_idx - 1) % len(self._PANEL_ORDER)
        self.action_focus_panel(self._PANEL_ORDER[self._active_panel_idx])

    def action_prev_tab(self) -> None:
        from textual.widgets import Input

        if isinstance(self.focused, Input):
            return
        if len(self.screen_stack) > 1:
            if isinstance(self.screen, DependencyTreeModal):
                self.screen.action_toggle_view()
            return
        panel = self.query_one(f"#{self.active_panel_id}")
        if hasattr(panel, "cycle_tab"):
            panel.cycle_tab(-1)

    def action_next_tab(self) -> None:
        from textual.widgets import Input

        if isinstance(self.focused, Input):
            return
        if len(self.screen_stack) > 1:
            if isinstance(self.screen, DependencyTreeModal):
                self.screen.action_toggle_view()
            return
        panel = self.query_one(f"#{self.active_panel_id}")
        if hasattr(panel, "cycle_tab"):
            panel.cycle_tab(1)

    def action_toggle_filter(self) -> None:
        self.action_focus_panel("deps-panel")
        self.query_one("#deps-panel", DepsPanel).toggle_filter(True)

    def action_toggle_intro(self) -> None:
        if self.intro_panel.has_class("visible"):
            self.intro_panel.hide()
            if self._previous_focus is not None and self._previous_focus.is_attached:
                self._previous_focus.focus()
            self._previous_focus = None
            return
        if self.command_log.has_class("visible"):
            self.command_log.hide()
        self._previous_focus = self.focused
        self.intro_panel.show()
        self.intro_panel.focus()

    def action_handle_escape(self) -> None:
        if self.intro_panel.has_class("visible") and self.focused is self.intro_panel:
            self.intro_panel.hide()
            if self._previous_focus is not None and self._previous_focus.is_attached:
                self._previous_focus.focus()
            self._previous_focus = None
            return
        deps_panel = self.query_one("#deps-panel", DepsPanel)
        if deps_panel.is_pypi_tab_active:
            deps_panel.show_deps_tab()
            return
        if deps_panel.filter_input.has_class("visible"):
            deps_panel.toggle_filter(False)
            return
        if self.command_log.has_class("visible"):
            self.command_log.hide()

    def action_toggle_log(self) -> None:
        if self.intro_panel.has_class("visible"):
            self.intro_panel.hide()
            self.command_log.show()
            return
        self.command_log.toggle()

    def action_show_help(self) -> None:
        self.push_screen(HelpModal())

    def action_toggle_all_pythons(self) -> None:
        self.include_downloadable_pythons = not self.include_downloadable_pythons
        self.refresh_snapshot()

    def action_pin_selected_python(self) -> None:
        if self.active_panel_id != "python-panel":
            return
        pv = self.query_one("#python-panel", PythonPanel).get_highlighted_version()
        if pv is None:
            return
        self._run_pin_python(pv.version)

    @work(group="uv_cmd")
    async def _run_pin_python(self, version: str) -> None:
        self.command_log.show()
        res = await pin_python_version(
            self.project_root,
            version,
            on_output=self._log,
        )
        if res.returncode == 0:
            self.notify(f"Pinned Python {version} (.python-version)")
            self.refresh_snapshot()
        else:
            self.notify(f"Failed to pin Python {version}", severity="error")

    def on_env_panel_env_selected(self, event: EnvPanel.EnvSelected) -> None:
        self.selected_env_path = event.env_path
        self.refresh_snapshot()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id != "deps-table":
            return
        dep = self.query_one("#deps-panel", DepsPanel).get_highlighted_dependency()
        if dep is None:
            return

        def _on_modal_result(result: tuple[str, str] | None) -> None:
            if result is None:
                return
            action, version = result
            py_exe = self._require_target_python()
            if action == "install":
                if py_exe is not None:
                    self._run_pip_install(
                        py_exe,
                        [f"{dep.display_name}=={version}"],
                        upgrade=False,
                    )
            elif action == "pin":
                self._run_pin_package(py_exe, dep.display_name, version)

        self.push_screen(PackageVersionModal(dep), _on_modal_result)

    @work
    async def _run_pin_package(
        self,
        py_exe: Path | None,
        package: str,
        version: str,
    ) -> None:
        self.command_log.show()
        res = await pin_package_version(
            self.project_root,
            py_exe,
            package,
            version,
            on_output=self._log,
        )
        if res.returncode == 0:
            self._invalidate_env_size(self.selected_env_path)
            self.notify(f"Pinned {package}=={version}")
            self.refresh_snapshot()
        else:
            self.notify(f"Failed to pin {package}=={version} (see log).", severity="warning")

    # --- Management Actions (Phase 4) ---

    def _require_target_python(self) -> Path | None:
        if self.snapshot and self.snapshot.active_env and not self.snapshot.active_env.is_broken:
            return self.snapshot.active_env.python_executable
        self.notify("No valid virtual environment selected.", severity="warning")
        return None

    def action_new_venv(self) -> None:
        pv = self.query_one("#python-panel", PythonPanel).get_highlighted_version()
        default_py = pv.version if pv else ""

        def _on_submit(result: tuple[str, str] | None) -> None:
            if result is None:
                return
            name, py_ver = result
            target_dir = self.project_root / name
            if target_dir.exists():
                def _on_overwrite(confirmed: bool) -> None:
                    if confirmed:
                        self._run_create_venv(name, py_ver or None, clear=True)
                    else:
                        self.action_new_venv()

                self.push_screen(
                    ConfirmModal(
                        "Virtual Environment Exists",
                        f"[bold]{name}[/] already exists.\nOverwrite it (--clear) or cancel to choose another name?",
                        confirm_label="Overwrite",
                    ),
                    _on_overwrite,
                )
            else:
                self._run_create_venv(name, py_ver or None, clear=False)

        self.push_screen(CreateVenvModal(default_python=default_py), _on_submit)

    @work
    async def _run_create_venv(self, name: str, py_ver: str | None, clear: bool = False) -> None:
        self.command_log.show()
        res = await create_venv(
            self.project_root,
            venv_name=name,
            python_version=py_ver,
            clear=clear,
            on_output=self._log,
        )
        if res.returncode == 0:
            new_path = (self.project_root / name).resolve()
            self._invalidate_env_size(new_path)
            self.selected_env_path = new_path
            self.notify(f"Created venv: {name}")
            self.refresh_snapshot()
        else:
            self.notify(f"Failed to create venv: {name}", severity="error")

    def action_context_d(self) -> None:
        if self.active_panel_id == "env-panel":
            self._delete_selected_venv()
        elif self.active_panel_id == "deps-panel":
            self._declare_selected_pkg()

    def _delete_selected_venv(self) -> None:
        env = self.query_one("#env-panel", EnvPanel).get_highlighted_env()
        if env is None:
            return
        if env.kind in (EnvKind.CONDA, EnvKind.POETRY) and is_external_env(
            env.path, self.project_root
        ):
            msg = (
                f"Refusing to delete external {env.kind.value} environment "
                f"outside project root: {env.path}"
            )
            self.command_log.show()
            self._log(f"[warning] {msg}")
            self.notify(msg, severity="warning")
            return

        def _on_confirm(confirmed: bool) -> None:
            if confirmed:
                self._run_delete_venv(env.path)

        self.push_screen(
            ConfirmModal(
                "Delete Virtual Environment",
                f"Permanently delete [bold]{env.name}[/] at\n{env.path}?",
            ),
            _on_confirm,
        )

    def _declare_selected_pkg(self) -> None:
        deps_panel = self.query_one("#deps-panel", DepsPanel)
        targets = [d for d in deps_panel.get_target_dependencies() if d.status == DependencyStatus.UNDECLARED]
        if not targets:
            return
        deps_panel.clear_selection()
        for dep in targets:
            self._run_declare_package(dep.display_name, dep.installed_version)

    @work
    async def _run_declare_package(self, package: str, installed_version: str | None) -> None:
        self.command_log.show()
        res = await declare_package(
            self.project_root,
            package,
            installed_version=installed_version,
            on_output=self._log,
        )
        if res.returncode == 0:
            self._invalidate_env_size(self.selected_env_path)
            self.notify(f"Declared {package}")
            self.refresh_snapshot()
        else:
            self.notify(f"Could not declare {package} (see log).", severity="warning")

    @work
    async def _run_delete_venv(self, env_path: Path) -> None:
        self.command_log.show()
        res = await delete_venv(
            env_path,
            on_output=self._log,
            project_root=self.project_root,
        )
        if res.returncode == 0:
            self._invalidate_env_size(env_path)
            if self.selected_env_path == env_path:
                self.selected_env_path = None
            self.notify(f"Deleted {env_path.name}")
            self.refresh_snapshot()
        else:
            self.notify("Delete failed (see log).", severity="error")

    def action_activate_subshell(self) -> None:
        env = self.query_one("#env-panel", EnvPanel).get_highlighted_env()
        if env is None and self.snapshot:
            env = self.snapshot.active_env
        if env is None or env.is_broken:
            self.notify("Select a valid virtual environment first.", severity="warning")
            return

        if env.kind == EnvKind.CONDA:
            cmd = get_activate_command(env.path, kind=env.kind, name=env.name)
            self.command_log.show()
            self._log(f"[info] Conda environments require shell hooks. Run: {cmd}")
            self._log("[info] If hooks are not enabled, run `conda init` once for your shell.")
            self.notify(f"Run: {cmd}")
            return

        sub_env = build_activated_subshell_env(env.path)
        shell_cmd = get_activated_subshell_command(env.path)
        shell_name = Path(shell_cmd[0]).stem
        with self.suspend():
            set_terminal_title(f"{env.name} ({shell_name})")
            print(f"\n[pyvessy] Entering activated subshell for {env.name} ({env.path}). Type 'exit' to return.\n")
            subprocess.run(shell_cmd, cwd=str(self.project_root), env=sub_env, check=False)
        set_terminal_title(self.title, getattr(self, "_driver", None))
        self.refresh_snapshot()

    def action_copy_activate_cmd(self) -> None:
        env = self.query_one("#env-panel", EnvPanel).get_highlighted_env()
        if env is None and self.snapshot:
            env = self.snapshot.active_env
        if env is None:
            return
        cmd = get_activate_command(env.path, kind=env.kind, name=env.name)
        self.copy_to_clipboard(cmd)
        self.notify(f"Copied: {cmd}")

    def action_open_cache_modal(self) -> None:
        self.action_focus_panel("env-panel")
        self.query_one("#env-panel", EnvPanel).show_cache_tab()

    def on_env_panel_cache_action_requested(
        self, event: EnvPanel.CacheActionRequested
    ) -> None:
        if event.action in {"prune", "clean"}:
            self._run_cache_cleanup(event.action)

    @work(group="uv_cmd")
    async def _run_cache_cleanup(self, action: str) -> None:
        self.command_log.show()
        _cache_dir, before_bytes = await get_uv_cache_info()
        if action == "prune":
            res = await prune_uv_cache(self.project_root, on_output=self._log)
        else:
            res = await clean_uv_cache(self.project_root, on_output=self._log)

        if res.returncode == 0:
            _cache_dir2, after_bytes = await get_uv_cache_info()
            if before_bytes is not None and after_bytes is not None:
                freed = max(0, before_bytes - after_bytes)
                msg = (
                    f"Reclaimed {format_size(freed)} "
                    f"({format_size(before_bytes)} -> {format_size(after_bytes)})"
                )
            else:
                msg = f"uv cache {action} completed."
            self._log(msg)
            self.notify(msg)
        else:
            self.notify(f"uv cache {action} failed (see log).", severity="error")

    def action_context_install(self) -> None:
        if self.active_panel_id == "python-panel":
            pv = self.query_one("#python-panel", PythonPanel).get_highlighted_version()
            self._open_python_download_modal(pv.version if pv else "")
            return

        py_exe = self._require_target_python()
        if py_exe is None:
            return

        dep = self.query_one("#deps-panel", DepsPanel).get_highlighted_dependency()
        initial = dep.display_name if (dep and dep.status == DependencyStatus.MISSING) else ""

        def _on_submit(pkg_spec: str | None) -> None:
            if pkg_spec:
                self._run_pip_install(py_exe, pkg_spec.split(), upgrade=False)

        self.push_screen(
            InputModal(
                "Install Package",
                "Enter package name(s) or specifiers:",
                placeholder="e.g. requests>=2.31 httpx",
                initial_value=initial,
                confirm_label="Install",
            ),
            _on_submit,
        )

    @work(group="python_dl_modal")
    async def _open_python_download_modal(self, initial_version: str = "") -> None:
        cfg = load_python_user_config()
        default_dir = cfg.default_download_dir or await get_default_python_dir()
        initial_dir = str(default_dir) if default_dir else ""

        def _on_submit(result: tuple[str, Path | None, bool, bool] | None) -> None:
            if result is None:
                return
            version, target_dir, set_as_default_dir, set_default_shim = result
            if target_dir is not None:
                save_python_custom_dir(target_dir, set_as_default=set_as_default_dir)
            self.download_manager.enqueue(
                package=version,
                mode=TaskMode.INSTALL_PYTHON,
                target_dir=self.project_root,
                python_install_dir=target_dir,
                set_default_shim=set_default_shim,
            )
            self.notify(f"Queued Python install: {version}")

        self.push_screen(
            PythonDownloadModal(initial_version=initial_version, initial_dir=initial_dir),
            _on_submit,
        )

    def action_global_pin_python(self) -> None:
        pv = self.query_one("#python-panel", PythonPanel).get_highlighted_version()
        if pv is None:
            return
        self._run_global_pin_python(pv.version)

    @work(group="uv_cmd")
    async def _run_global_pin_python(self, version: str) -> None:
        self.command_log.show()
        res = await set_global_python(version, cwd=self.project_root, on_output=self._log)
        if res.returncode == 0:
            self.notify(f"Pinned global Python: {version}")
            self.refresh_snapshot()
        else:
            self.notify(f"Failed to pin global Python {version}", severity="error")

    def action_upgrade_selected_python(self) -> None:
        pv = self.query_one("#python-panel", PythonPanel).get_highlighted_version()
        if pv is None or not pv.installed:
            return
        if not pv.managed_by_uv:
            self.notify("Only uv-managed Python versions can be upgraded.", severity="warning")
            return
        self._run_upgrade_python(pv.version, pv.install_dir)

    @work(group="uv_cmd")
    async def _run_upgrade_python(self, version: str, install_dir: Path | None) -> None:
        self.command_log.show()
        res = await upgrade_python(version, install_dir=install_dir, cwd=self.project_root, on_output=self._log)
        if res.returncode == 0:
            self.notify(f"Upgraded Python {version}")
            self.refresh_snapshot()
        else:
            self.notify(f"Failed to upgrade Python {version}", severity="error")

    def action_uninstall_selected_python(self) -> None:
        pv = self.query_one("#python-panel", PythonPanel).get_highlighted_version()
        if pv is None or not pv.installed:
            return
        if not pv.managed_by_uv:
            self.notify("Refusing to uninstall non-uv-managed system Python.", severity="warning")
            return

        def _on_confirm(confirmed: bool) -> None:
            if confirmed:
                self._run_uninstall_python(pv.version, pv.install_dir, pv.managed_by_uv)

        self.push_screen(
            ConfirmModal(
                "Uninstall Python",
                f"Uninstall uv-managed Python [bold]{pv.version}[/]?",
                confirm_label="Uninstall",
            ),
            _on_confirm,
        )

    @work(group="uv_cmd")
    async def _run_uninstall_python(
        self,
        version: str,
        install_dir: Path | None,
        managed_by_uv: bool,
    ) -> None:
        self.command_log.show()
        res = await uninstall_python(
            version,
            install_dir=install_dir,
            is_managed=managed_by_uv,
            cwd=self.project_root,
            on_output=self._log,
        )
        if res.returncode == 0:
            self.notify(f"Uninstalled Python {version}")
            self.refresh_snapshot()
        else:
            self.notify(f"Failed to uninstall Python {version}", severity="error")

    @work
    async def _run_install_python(self, version: str) -> None:
        self.command_log.show()
        res = await install_python_version(version, cwd=self.project_root, on_output=self._log)
        if res.returncode == 0:
            self.notify(f"Installed Python {version}")
            self.refresh_snapshot()
        else:
            self.notify(f"Failed to install Python {version}", severity="error")

    @work
    async def _run_pip_install(self, py_exe: Path, packages: list[str], upgrade: bool) -> None:
        self.command_log.show()
        res = await install_packages(
            py_exe,
            packages,
            cwd=self.project_root,
            upgrade=upgrade,
            on_output=self._log,
        )
        if res.returncode == 0:
            self._invalidate_env_size(self.selected_env_path)
            self.notify(f"Installed: {', '.join(packages)}")
            self.refresh_snapshot()
        else:
            self.notify("Package install failed (see log).", severity="error")

    def action_upgrade_selected_pkg(self) -> None:
        if self.active_panel_id != "deps-panel":
            return
        py_exe = self._require_target_python()
        deps_panel = self.query_one("#deps-panel", DepsPanel)
        targets = deps_panel.get_target_dependencies()
        if not py_exe or not targets:
            return
        names = [d.display_name for d in targets]
        self._preview_and_install(py_exe, names, upgrade=True, clear_selection=bool(deps_panel.selected_packages))

    def action_uninstall_selected_pkg(self) -> None:
        if self.active_panel_id != "deps-panel":
            return
        py_exe = self._require_target_python()
        deps_panel = self.query_one("#deps-panel", DepsPanel)
        targets = [d for d in deps_panel.get_target_dependencies() if d.installed_version]
        if not py_exe or not targets:
            return
        names = [d.display_name for d in targets]
        self._preview_and_uninstall(py_exe, names, clear_selection=bool(deps_panel.selected_packages))

    @work(group="dry_run")
    async def _preview_and_install(
        self,
        py_exe: Path,
        packages: list[str],
        upgrade: bool,
        clear_selection: bool = False,
    ) -> None:
        diff = await dry_run_install(py_exe, packages, cwd=self.project_root, upgrade=upgrade)
        verb = "Upgrade" if upgrade else "Install"
        label = f"{verb}: {', '.join(packages)}"

        def _on_confirm(confirmed: bool | None) -> None:
            if confirmed:
                if clear_selection:
                    self.query_one("#deps-panel", DepsPanel).clear_selection()
                self._snapshot_and_install(py_exe, packages, upgrade=upgrade, undo_label=label)

        self.push_screen(DiffPreviewModal(f"Preview {verb}", label, diff), _on_confirm)

    @work(group="dry_run")
    async def _preview_and_uninstall(
        self,
        py_exe: Path,
        packages: list[str],
        clear_selection: bool = False,
    ) -> None:
        diff = await dry_run_uninstall(py_exe, packages, cwd=self.project_root)
        label = f"Uninstall: {', '.join(packages)}"

        def _on_confirm(confirmed: bool | None) -> None:
            if confirmed:
                if clear_selection:
                    self.query_one("#deps-panel", DepsPanel).clear_selection()
                self._snapshot_and_uninstall(py_exe, packages, undo_label=label)

        self.push_screen(DiffPreviewModal("Preview Uninstall", label, diff), _on_confirm)

    @work
    async def _snapshot_and_install(
        self,
        py_exe: Path,
        packages: list[str],
        upgrade: bool,
        undo_label: str,
    ) -> None:
        freeze = await capture_freeze(py_exe, self.project_root)
        if freeze is not None:
            self._history.push(undo_label, py_exe, freeze)
        self.command_log.show()
        res = await install_packages(
            py_exe,
            packages,
            cwd=self.project_root,
            upgrade=upgrade,
            on_output=self._log,
        )
        if res.returncode == 0:
            self._invalidate_env_size(self.selected_env_path)
            if self.selected_env_path:
                self._pkg_sizes_cache.pop(self.selected_env_path, None)
                self._conflicts_cache.pop(self.selected_env_path, None)
            self.notify(f"Done: {undo_label}")
            self.refresh_snapshot()
        else:
            self.notify("Operation failed (see log).", severity="error")

    @work
    async def _snapshot_and_uninstall(
        self,
        py_exe: Path,
        packages: list[str],
        undo_label: str,
    ) -> None:
        freeze = await capture_freeze(py_exe, self.project_root)
        if freeze is not None:
            self._history.push(undo_label, py_exe, freeze)
        self.command_log.show()
        res = await uninstall_packages(
            py_exe,
            packages,
            cwd=self.project_root,
            on_output=self._log,
        )
        if res.returncode == 0:
            self._invalidate_env_size(self.selected_env_path)
            if self.selected_env_path:
                self._pkg_sizes_cache.pop(self.selected_env_path, None)
                self._conflicts_cache.pop(self.selected_env_path, None)
            self.notify(f"Uninstalled: {', '.join(packages)}")
            self.refresh_snapshot()
        else:
            self.notify("Uninstall failed (see log).", severity="error")

    def action_yank_context(self) -> None:
        text: str | None = None
        if self.active_panel_id == "env-panel":
            env = self.query_one("#env-panel", EnvPanel).get_highlighted_env()
            if env is None and self.snapshot:
                env = self.snapshot.active_env
            if env is not None:
                text = get_activate_command(env.path, kind=env.kind, name=env.name)
        elif self.active_panel_id == "deps-panel":
            deps_panel = self.query_one("#deps-panel", DepsPanel)
            if deps_panel.is_audit_tab_active:
                text = deps_panel.get_selected_audit_yank_text()
            else:
                targets = deps_panel.get_target_dependencies()
                if targets:
                    specs = [
                        f"{d.display_name}=={d.installed_version}" if d.installed_version else d.display_name
                        for d in targets
                    ]
                    text = f"uv add {' '.join(specs)}"
        if not text:
            self.notify("Nothing to copy in current context.", severity="warning")
            return
        copy_text(self, text)
        self.notify(f"Copied: {text}")

    def action_undo_last(self) -> None:
        snap = self._history.peek()
        if snap is None:
            self.notify("Nothing to undo in this session.")
            return

        def _on_confirm(confirmed: bool) -> None:
            if confirmed:
                popped = self._history.pop()
                if popped is not None:
                    self._run_restore_undo(popped.venv_python, popped.freeze_text, popped.label)

        self.push_screen(
            ConfirmModal(
                "Undo Last Action",
                f"Restore environment before:\n[bold]{snap.label}[/]?",
                confirm_label="Undo",
            ),
            _on_confirm,
        )

    @work(group="uv_cmd")
    async def _run_restore_undo(self, py_exe: Path, freeze_text: str, label: str) -> None:
        self.command_log.show()
        self._log(f"Rolling back: {label}")
        res = await restore_from_freeze(
            py_exe,
            freeze_text,
            cwd=self.project_root,
            on_output=self._log,
        )
        if res.returncode == 0:
            self._invalidate_env_size(self.selected_env_path)
            if self.selected_env_path:
                self._pkg_sizes_cache.pop(self.selected_env_path, None)
                self._conflicts_cache.pop(self.selected_env_path, None)
            self.notify(f"Undone: {label}")
            self.refresh_snapshot()
        else:
            self.notify("Undo failed (see log).", severity="error")

    @work
    async def _run_pip_uninstall(self, py_exe: Path, packages: list[str]) -> None:
        self.command_log.show()
        res = await uninstall_packages(
            py_exe,
            packages,
            cwd=self.project_root,
            on_output=self._log,
        )
        if res.returncode == 0:
            self._invalidate_env_size(self.selected_env_path)
            self.notify(f"Uninstalled: {', '.join(packages)}")
            self.refresh_snapshot()
        else:
            self.notify("Uninstall failed (see log).", severity="error")

    def action_sync_missing_pkgs(self) -> None:
        if self.active_panel_id != "deps-panel" or not self.snapshot:
            return
        py_exe = self._require_target_python()
        if not py_exe:
            return
        missing = [
            f"{d.display_name}{d.declared_spec or ''}"
            for d in self.snapshot.dependencies
            if d.status == DependencyStatus.MISSING and not d.installed_version
        ]
        if not missing:
            self.notify("No uninstalled MISSING packages to sync.")
            return
        self._run_pip_install(py_exe, missing, upgrade=False)

    def _enqueue_pypi_action(self, action: str, pkg_name: str) -> None:
        if action == "add":
            self.download_manager.enqueue(
                package=pkg_name,
                mode=TaskMode.ADD,
                target_dir=self.project_root,
            )
            self.notify(f"Queued: uv add {pkg_name}")
        elif action == "install":
            py_exe = self._require_target_python()
            if py_exe is None:
                return
            self.download_manager.enqueue(
                package=pkg_name,
                mode=TaskMode.INSTALL,
                target_dir=self.project_root,
                venv_python=py_exe,
            )
            self.notify(f"Queued: uv pip install {pkg_name}")
        elif action == "wheel":
            self.download_manager.enqueue(
                package=pkg_name,
                mode=TaskMode.DOWNLOAD_WHEEL,
                target_dir=self.project_root,
            )
            self.notify(f"Queued wheel download: {pkg_name}")

    def on_deps_panel_py_pi_action_requested(
        self, event: DepsPanel.PyPIActionRequested
    ) -> None:
        self._enqueue_pypi_action(event.action, event.package)

    def action_open_pypi_browser(self) -> None:
        self.action_focus_panel("deps-panel")
        self.query_one("#deps-panel", DepsPanel).show_pypi_tab()

    def action_toggle_queue_drawer(self) -> None:
        self.action_focus_panel("deps-panel")
        self.query_one("#deps-panel", DepsPanel).show_queue_tab()

    def on_task_updated(self, event: TaskUpdated) -> None:
        if not self.is_running or not self.query("#header-bar"):
            return
        self.query_one("#header-bar", HeaderBar).set_queue_counts(
            self.download_manager.running_count,
            self.download_manager.queued_count,
        )
        self.query_one("#deps-panel", DepsPanel).refresh_queue()
        if isinstance(self.screen, QueueDrawer):
            self.screen.refresh_tasks()

    def on_task_finished(self, event: TaskFinished) -> None:
        if not self.is_running or not self.query("#header-bar"):
            return
        task: DownloadTask = event.task
        self.query_one("#header-bar", HeaderBar).set_queue_counts(
            self.download_manager.running_count,
            self.download_manager.queued_count,
        )
        self.query_one("#deps-panel", DepsPanel).refresh_queue()
        if isinstance(self.screen, QueueDrawer):
            self.screen.refresh_tasks()
        if task.status == TaskStatus.DONE and task.mode in (
            TaskMode.ADD,
            TaskMode.INSTALL,
            TaskMode.INSTALL_PYTHON,
        ):
            self._invalidate_env_size(self.selected_env_path)
            self.notify(f"Finished: {task.mode.value} {task.spec}")
            self.refresh_snapshot()
        elif task.status == TaskStatus.DONE and task.mode == TaskMode.DOWNLOAD_WHEEL:
            name = task.output_path.name if task.output_path else task.spec
            self.notify(f"Downloaded: {name}")
        elif task.status == TaskStatus.FAILED:
            self.notify(f"Failed: {task.mode.value} {task.spec}", severity="error")
        elif task.status == TaskStatus.CANCELLED:
            self.notify(f"Cancelled: {task.mode.value} {task.spec}", severity="warning")

    def action_ignore_selected_pkg(self) -> None:
        if self.active_panel_id != "deps-panel":
            return
        dep = self.query_one("#deps-panel", DepsPanel).get_highlighted_dependency()
        if dep is None:
            return
        if dep.status not in (DependencyStatus.UNUSED, DependencyStatus.IGNORED):
            self.notify("Only UNUSED or IGNORED packages can be toggled with 'I'.")
            return
        try:
            if dep.status == DependencyStatus.UNUSED:
                cfg_path = add_ignored_unused_package(self.project_root, dep.display_name)
                msg = f"Ignored '{dep.name}' in {cfg_path.name}"
                toast = f"Ignored {dep.display_name} in {cfg_path.name}"
            else:
                cfg_path = remove_ignored_unused_package(self.project_root, dep.display_name)
                msg = f"Unignored '{dep.name}' in {cfg_path.name}"
                toast = f"Unignored {dep.display_name} in {cfg_path.name}"
        except (ValueError, OSError) as exc:
            self.command_log.show()
            self._log(f"[error] {exc}")
            self.notify(str(exc), severity="error")
            return
        self._log(msg)
        self.notify(toast)
        self.refresh_snapshot()

    def action_open_dep_tree(self) -> None:
        deps_panel = self.query_one("#deps-panel", DepsPanel)
        dep = deps_panel.get_highlighted_dependency()
        if dep is None:
            return
        if not dep.installed_version:
            msg = f"Cannot inspect dependency tree: {dep.display_name} is not installed."
            self._log(f"[info] {msg}")
            self.notify(msg, severity="warning")
            return
        py_exe = self._require_target_python()
        if py_exe is None:
            return
        self.action_focus_panel("deps-panel")
        deps_panel.show_tree_tab(dep=dep, python_exe=py_exe)

    def action_open_sync_modal(self) -> None:
        if self.active_panel_id != "deps-panel":
            return
        has_venv = bool(
            self.snapshot and self.snapshot.active_env and not self.snapshot.active_env.is_broken
        )

        def _on_action(action: str | None) -> None:
            if action is None:
                return
            py_exe = (
                self.snapshot.active_env.python_executable
                if (
                    self.snapshot
                    and self.snapshot.active_env
                    and not self.snapshot.active_env.is_broken
                )
                else None
            )
            if action == "sync":
                self._run_sync_env(py_exe)
            elif action == "lock":
                self._run_lock_project()
            elif action == "export":
                self._prompt_export_requirements(py_exe)

        self.push_screen(ManifestSyncModal(self.project_root, has_venv=has_venv), _on_action)

    def _prompt_export_requirements(self, py_exe: Path | None) -> None:
        def _on_filename(filename: str | None) -> None:
            if not filename:
                return
            target = Path(filename) if Path(filename).is_absolute() else self.project_root / filename
            if target.exists():
                def _on_confirm(confirmed: bool) -> None:
                    if confirmed:
                        self._run_export_requirements(py_exe, target)
                    else:
                        self._prompt_export_requirements(py_exe)

                self.push_screen(
                    ConfirmModal(
                        "Overwrite File",
                        f"[bold]{filename}[/] already exists.\nOverwrite it?",
                        confirm_label="Overwrite",
                    ),
                    _on_confirm,
                )
            else:
                self._run_export_requirements(py_exe, target)

        self.push_screen(
            InputModal(
                "Export Requirements",
                "Output filename:",
                placeholder="requirements.txt",
                initial_value="requirements.txt",
                confirm_label="Export",
            ),
            _on_filename,
        )

    @work(group="uv_cmd")
    async def _run_sync_env(self, py_exe: Path | None) -> None:
        self.command_log.show()
        res = await sync_environment(self.project_root, py_exe, on_output=self._log)
        if res.returncode == 0:
            self._invalidate_env_size(self.selected_env_path)
            self.notify("Environment synced")
            self.refresh_snapshot()
        else:
            self.notify("Sync failed (see log).", severity="error")

    @work(group="uv_cmd")
    async def _run_export_requirements(self, py_exe: Path | None, target: Path) -> None:
        self.command_log.show()
        res = await export_requirements(
            self.project_root,
            py_exe,
            target,
            on_output=self._log,
        )
        if res.returncode == 0:
            self.notify(f"Exported {target.name}")
            self.refresh_snapshot()
        else:
            self.notify("Export failed (see log).", severity="error")

    @work(group="uv_cmd")
    async def _run_lock_project(self) -> None:
        self.command_log.show()
        res = await lock_project(self.project_root, on_output=self._log)
        if res.returncode == 0:
            self.notify("Updated uv.lock")
            self.refresh_snapshot()
        else:
            self.notify("uv lock failed (see log).", severity="error")
