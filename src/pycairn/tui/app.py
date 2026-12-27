"""Main Textual application for pycairn."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable

from pycairn.core.config import add_ignored_unused_package
from pycairn.core.env_detector import format_size, get_directory_size, is_external_env
from pycairn.core.env_manager import (
    build_activated_subshell_env,
    clean_uv_cache,
    create_venv,
    declare_package,
    delete_venv,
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
    sync_environment,
    uninstall_packages,
)
from pycairn.core.models import (
    DependencyRecord,
    DependencyStatus,
    EnvInfo,
    EnvKind,
    ProjectSnapshot,
    VulnerabilityInfo,
)
from pycairn.core.pypi_client import check_outdated_packages
from pycairn.core.snapshot import build_snapshot
from pycairn.core.vuln_auditor import audit_installed_packages
from pycairn.core.watcher import watch_project
from pycairn.tui.screens.modals import ConfirmModal, CreateVenvModal, HelpModal, InputModal
from pycairn.tui.terminal_title import get_terminal_title, set_terminal_title
from pycairn.tui.widgets.cache_modal import CacheCleanupModal
from pycairn.tui.widgets.command_log import CommandLogPanel
from pycairn.tui.widgets.deps_panel import DepsPanel
from pycairn.tui.widgets.env_panel import EnvPanel
from pycairn.tui.widgets.footer_bar import FooterBar
from pycairn.tui.widgets.header_bar import HeaderBar
from pycairn.tui.widgets.python_panel import PythonPanel
from pycairn.tui.widgets.sync_modal import ManifestSyncModal
from pycairn.tui.widgets.tree_modal import DependencyTreeModal
from pycairn.tui.widgets.version_modal import PackageVersionModal


class PycairnApp(App[None]):
    """lazygit-style interactive TUI for Python environments and dependencies."""

    CSS_PATH = "styles.tcss"
    TITLE = "PyCairn"

    BINDINGS = [
        Binding("q", "quit", "Quit", show=False),
        Binding("r", "refresh", "Refresh", show=False),
        Binding("1", "focus_panel('env-panel')", "Envs", show=False),
        Binding("2", "focus_panel('python-panel')", "Pythons", show=False),
        Binding("3", "focus_panel('deps-panel')", "Deps", show=False),
        Binding("tab", "next_panel", "Next Panel", show=False, priority=True),
        Binding("shift+tab", "prev_panel", "Prev Panel", show=False, priority=True),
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
        Binding("s", "sync_missing_pkgs", "Sync Missing", show=False),
        Binding("t", "open_dep_tree", "Dependency Tree", show=False),
        Binding("e", "open_sync_modal", "Manifest & Sync", show=False),
    ]

    _PANEL_ORDER = ("env-panel", "python-panel", "deps-panel")

    def __init__(self, project_root: Path | None = None, enable_watcher: bool = True) -> None:
        super().__init__()
        self.project_root = (project_root or Path.cwd()).resolve()
        self.title = f"PyCairn - {self.project_root.name}"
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
        self._last_config_warning: str | None = None

    def compose(self) -> ComposeResult:
        yield HeaderBar(id="header-bar")
        with Horizontal(id="main-container"):
            with Vertical(id="left-column"):
                yield EnvPanel(id="env-panel", classes="panel-box")
                yield PythonPanel(id="python-panel", classes="panel-box")
            with Vertical(id="right-column"):
                yield DepsPanel(id="deps-panel", classes="panel-box")
        yield CommandLogPanel(id="command-log-panel")
        yield FooterBar(id="footer-bar")

    def on_mount(self) -> None:
        self._original_terminal_title = get_terminal_title()
        set_terminal_title(self.title, getattr(self, "_driver", None))
        self.action_focus_panel("env-panel")
        self.refresh_snapshot()
        if self.enable_watcher:
            self._start_watcher()

    def on_unmount(self) -> None:
        if self._watch_stop is not None:
            self._watch_stop.set()
        set_terminal_title(
            self._original_terminal_title or "",
            getattr(self, "_driver", None),
        )

    @property
    def active_panel_id(self) -> str:
        return self._PANEL_ORDER[self._active_panel_idx]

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
                dep.vulnerabilities = list(
                    self._audit_cache.get((dep.name, dep.installed_version), ())
                )
            else:
                dep.vulnerabilities = []

    def _overlay_outdated_results(self, deps: list[DependencyRecord]) -> None:
        for dep in deps:
            if dep.installed_version:
                dep.latest_version = self._outdated_cache.get((dep.name, dep.installed_version))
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
            self.title = f"PyCairn - {snapshot.active_env.name}"
        else:
            self.title = f"PyCairn - {snapshot.project_root.name}"
        set_terminal_title(self.title, getattr(self, "_driver", None))
        self._overlay_audit_results(snapshot.dependencies)
        self._overlay_outdated_results(snapshot.dependencies)
        self._overlay_env_sizes(snapshot.environments)

        self.query_one("#header-bar", HeaderBar).update_from_snapshot(
            snapshot, watching=self._watching, busy=False
        )
        self.query_one("#env-panel", EnvPanel).update_envs(
            snapshot.environments, snapshot.active_env
        )
        self.query_one("#python-panel", PythonPanel).update_versions(
            snapshot.python_versions,
            active_python_version=(
                snapshot.active_env.python_version if snapshot.active_env else None
            ),
            pinned_python_version=snapshot.pinned_python_version,
        )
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

    def action_toggle_filter(self) -> None:
        self.action_focus_panel("deps-panel")
        self.query_one("#deps-panel", DepsPanel).toggle_filter(True)

    def action_handle_escape(self) -> None:
        deps_panel = self.query_one("#deps-panel", DepsPanel)
        if deps_panel.filter_input.has_class("visible"):
            deps_panel.toggle_filter(False)
            return
        if self.command_log.has_class("visible"):
            self.command_log.hide()

    def action_toggle_log(self) -> None:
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
        dep = self.query_one("#deps-panel", DepsPanel).get_highlighted_dependency()
        if dep is None or dep.status != DependencyStatus.UNDECLARED:
            return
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
            print(f"\n[pycairn] Entering activated subshell for {env.name} ({env.path}). Type 'exit' to return.\n")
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
        if self.active_panel_id != "env-panel":
            return

        def _on_action(action: str | None) -> None:
            if action in {"prune", "clean"}:
                self._run_cache_cleanup(action)

        self.push_screen(CacheCleanupModal(), _on_action)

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
            if pv:
                if pv.installed:
                    self.notify(f"Python {pv.version} is already installed.")
                    return
                self._run_install_python(pv.version)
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
        dep = self.query_one("#deps-panel", DepsPanel).get_highlighted_dependency()
        if py_exe and dep:
            self._run_pip_install(py_exe, [dep.display_name], upgrade=True)

    def action_uninstall_selected_pkg(self) -> None:
        if self.active_panel_id != "deps-panel":
            return
        py_exe = self._require_target_python()
        dep = self.query_one("#deps-panel", DepsPanel).get_highlighted_dependency()
        if not py_exe or not dep or not dep.installed_version:
            return

        def _on_confirm(confirmed: bool) -> None:
            if confirmed:
                self._run_pip_uninstall(py_exe, [dep.display_name])

        self.push_screen(
            ConfirmModal(
                "Uninstall Package",
                f"Uninstall [bold]{dep.display_name}[/] ({dep.installed_version})?",
                confirm_label="Uninstall",
            ),
            _on_confirm,
        )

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

    def action_ignore_selected_pkg(self) -> None:
        if self.active_panel_id != "deps-panel":
            return
        dep = self.query_one("#deps-panel", DepsPanel).get_highlighted_dependency()
        if dep is None:
            return
        if dep.status != DependencyStatus.UNUSED:
            self.notify("Only UNUSED packages can be ignored with 'I'.")
            return
        try:
            cfg_path = add_ignored_unused_package(self.project_root, dep.display_name)
        except (ValueError, OSError) as exc:
            self.command_log.show()
            self._log(f"[error] {exc}")
            self.notify(str(exc), severity="error")
            return
        self._log(f"Ignored '{dep.name}' in {cfg_path.name}")
        self.notify(f"Ignored {dep.display_name} in {cfg_path.name}")
        self.refresh_snapshot()

    def action_open_dep_tree(self) -> None:
        if self.active_panel_id != "deps-panel":
            return
        dep = self.query_one("#deps-panel", DepsPanel).get_highlighted_dependency()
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
        self.push_screen(DependencyTreeModal(dep, py_exe))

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
