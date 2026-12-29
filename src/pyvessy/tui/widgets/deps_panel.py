"""Panel 3: [3] Packages with Dependencies | Search PyPI | Audit | Tree | Queue tabs."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from rich.text import Text
from textual import work
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.timer import Timer
from textual.widgets import (
    DataTable,
    Input,
    OptionList,
    Static,
    TabbedContent,
    TabPane,
    Tree,
)
from textual.widgets.tree import TreeNode as TextualTreeNode

from pyvessy.core.dep_tree import DependencyGraph, TreeNode, load_dependency_graph
from pyvessy.core.download_manager import DownloadManager, DownloadTask, TaskStatus
from pyvessy.core.models import (
    DependencyConflict,
    DependencyRecord,
    DependencyStatus,
    LicenseInfo,
)
from pyvessy.core.pypi_index import (
    PackageDetail,
    fetch_package_detail,
    search_packages,
    sync_index,
)
from pyvessy.core.size_calculator import format_pkg_size
from pyvessy.tui.queue_drawer import _format_progress
from pyvessy.tui.widgets.version_modal import _format_advisory

_TAB_ORDER = ("tab-deps", "tab-pypi", "tab-audit", "tab-tree", "tab-queue")


class PyPIResultsList(OptionList):
    """Results list for Search PyPI tab; owns a/i/w/R so they don't shadow other tabs."""

    BINDINGS = [
        Binding("R", "refresh_pypi_index", "Refresh Index", show=False),
        Binding("a", "pypi_add", "uv add", show=False),
        Binding("i", "pypi_install", "uv pip install", show=False),
        Binding("w", "pypi_wheel", "Download Wheel", show=False),
    ]

    def _panel(self) -> DepsPanel:
        return self.ancestors_with_self[-1] if False else self.query_ancestor(DepsPanel)  # type: ignore[attr-defined]

    def action_refresh_pypi_index(self) -> None:
        self.parent_panel.action_refresh_pypi_index()

    def action_pypi_add(self) -> None:
        self.parent_panel.action_pypi_add()

    def action_pypi_install(self) -> None:
        self.parent_panel.action_pypi_install()

    def action_pypi_wheel(self) -> None:
        self.parent_panel.action_pypi_wheel()

    @property
    def parent_panel(self) -> DepsPanel:
        node = self.parent
        while node is not None and not isinstance(node, DepsPanel):
            node = node.parent
        assert isinstance(node, DepsPanel)
        return node


class DepTreeWidget(Tree):
    """Tree widget for Tree tab; owns v/r/f so r doesn't shadow global refresh."""

    BINDINGS = [
        Binding("v", "toggle_tree_mode", "Toggle Tree Mode", show=False),
        Binding("r", "tree_reverse", "Required By", show=False),
        Binding("f", "tree_forward", "Depends On", show=False),
    ]

    @property
    def parent_panel(self) -> DepsPanel:
        node = self.parent
        while node is not None and not isinstance(node, DepsPanel):
            node = node.parent
        assert isinstance(node, DepsPanel)
        return node

    def action_toggle_tree_mode(self) -> None:
        self.parent_panel.action_toggle_tree_mode()

    def action_tree_reverse(self) -> None:
        self.parent_panel.action_tree_reverse()

    def action_tree_forward(self) -> None:
        self.parent_panel.action_tree_forward()


class QueueTable(DataTable):
    """DataTable for Queue tab; owns x/c so they don't shadow uninstall/copy."""

    BINDINGS = [
        Binding("x", "queue_cancel", "Cancel Task", show=False),
        Binding("c", "queue_clear", "Clear Completed", show=False),
    ]

    @property
    def parent_panel(self) -> DepsPanel:
        node = self.parent
        while node is not None and not isinstance(node, DepsPanel):
            node = node.parent
        assert isinstance(node, DepsPanel)
        return node

    def action_queue_cancel(self) -> None:
        self.parent_panel.action_queue_cancel()

    def action_queue_clear(self) -> None:
        self.parent_panel.action_queue_clear()


_SORT_MODES: tuple[tuple[str, str], ...] = (
    ("status", "Status"),
    ("name", "Name"),
    ("size", "Size"),
    ("outdated", "Outdated"),
)

_STATUS_RANK: dict[DependencyStatus, int] = {
    DependencyStatus.MISSING: 2,
    DependencyStatus.UNDECLARED: 3,
    DependencyStatus.UNUSED: 4,
    DependencyStatus.SYNCED: 5,
    DependencyStatus.IGNORED: 6,
}


class DepsTable(DataTable):
    """DataTable for Dependencies tab; owns Space (multi-select) and S (sort)."""

    BINDINGS = [
        Binding("space", "toggle_select", "Select", show=False),
        Binding("S", "cycle_sort", "Sort", show=False),
    ]

    @property
    def parent_panel(self) -> DepsPanel:
        node = self.parent
        while node is not None and not isinstance(node, DepsPanel):
            node = node.parent
        assert isinstance(node, DepsPanel)
        return node

    def action_toggle_select(self) -> None:
        self.parent_panel.toggle_selected_row()

    def action_cycle_sort(self) -> None:
        self.parent_panel.cycle_sort_mode()


class DepsPanel(Static):
    """Right-hand [3] Packages panel with 5 underline tabs."""

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
    ]

    class PyPIActionRequested(Message):
        """Emitted when the user triggers add/install/wheel from the Search PyPI tab."""

        def __init__(self, action: str, package: str) -> None:
            self.action = action
            self.package = package
            super().__init__()

    def __init__(self, download_manager: DownloadManager | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.border_title = "[3] Packages"
        self.border_subtitle = "0 of 0"
        self._download_manager = download_manager
        self._all_deps: list[DependencyRecord] = []
        self._visible_deps: list[DependencyRecord] = []
        self._filter_query: str = ""

        # PyPI tab state
        self._pypi_synced_once: bool = False
        self._pypi_debounce_timer: Timer | None = None
        self._pypi_results: list[str] = []
        self._pypi_selected: str | None = None

        # Tree tab state
        self._tree_mode: Literal["reverse", "forward"] = "reverse"
        self._tree_dep: DependencyRecord | None = None
        self._tree_graph: DependencyGraph | None = None

        # Queue tab state
        self._queue_tasks: list[DownloadTask] = []

        # QoL state: sort, multi-select, conflicts & licenses
        self._sort_idx: int = 0
        self.selected_packages: set[str] = set()
        self._conflicts: list[DependencyConflict] = []
        self._licenses: list[LicenseInfo] = []

    def set_download_manager(self, manager: DownloadManager) -> None:
        self._download_manager = manager

    def compose(self):
        with TabbedContent(initial="tab-deps", id="deps-tabs"):
            with TabPane("Dependencies", id="tab-deps"):
                yield Input(
                    placeholder="Filter dependencies (Esc to clear)...",
                    id="deps-filter-input",
                )
                yield DepsTable(id="deps-table", cursor_type="row")
            with TabPane("Search PyPI", id="tab-pypi"):
                with Horizontal(id="pypi-top-bar"):
                    yield Input(
                        placeholder="Search PyPI packages (e.g. httpx, rich, pandas)...",
                        id="pypi-search-input",
                    )
                    yield Static("Index idle", id="pypi-index-status")
                with Horizontal(id="pypi-main-split"):
                    yield PyPIResultsList(id="pypi-results-list")
                    with VerticalScroll(id="pypi-preview-pane"):
                        yield Static(
                            "[dim]Start typing to search PyPI packages.[/]",
                            id="pypi-preview-content",
                        )
                yield Static(
                    "[bold cyan]a[/]:uv add  "
                    "[bold cyan]i[/]:uv pip install  "
                    "[bold cyan]w[/]:download wheel  "
                    "[bold cyan]R[/]:refresh index  "
                    "[bold cyan]Esc[/]:back to Deps",
                    id="pypi-tab-hints",
                )
            with TabPane("Audit", id="tab-audit"):
                yield Static(
                    "[dim]Press [bold cyan]A[/bold cyan] to audit installed packages via OSV.dev.[/dim]",
                    id="audit-tab-summary",
                )
                with VerticalScroll(id="audit-tab-results"):
                    yield Static("", id="audit-tab-body")
            with TabPane("Tree", id="tab-tree"):
                yield Static("", id="tree-tab-mode")
                yield Static(
                    "[dim]Select an installed package in Dependencies and press [bold cyan]t[/bold cyan].[/dim]",
                    id="tree-tab-status",
                )
                yield DepTreeWidget("Select a package", id="tree-tab-widget")
            with TabPane("Queue", id="tab-queue"):
                yield Static("[dim]Queue is empty.[/dim]", id="queue-tab-status")
                yield QueueTable(id="queue-tab-table", cursor_type="row")

    def on_mount(self) -> None:
        self.table.add_columns("Package", "Status", "Size", "Declared", "Installed", "Imports")
        self.queue_table.add_columns("Package", "Mode", "Status", "Progress", "Error")
        self._update_tree_mode_label()
        self._update_subtitle()

    @property
    def tabs(self) -> TabbedContent:
        return self.query_one("#deps-tabs", TabbedContent)

    @property
    def active_tab_id(self) -> str:
        return self.tabs.active

    @property
    def is_pypi_tab_active(self) -> bool:
        return self.tabs.active == "tab-pypi"

    @property
    def is_audit_tab_active(self) -> bool:
        return self.tabs.active == "tab-audit"

    @property
    def is_tree_tab_active(self) -> bool:
        return self.tabs.active == "tab-tree"

    @property
    def is_queue_tab_active(self) -> bool:
        return self.tabs.active == "tab-queue"

    @property
    def table(self) -> DataTable:
        return self.query_one("#deps-table", DataTable)

    @property
    def queue_table(self) -> DataTable:
        return self.query_one("#queue-tab-table", DataTable)

    @property
    def tree_widget(self) -> Tree[str]:
        return self.query_one("#tree-tab-widget", Tree)

    @property
    def filter_input(self) -> Input:
        return self.query_one("#deps-filter-input", Input)

    @property
    def pypi_search_input(self) -> Input:
        return self.query_one("#pypi-search-input", Input)

    @property
    def pypi_results_list(self) -> OptionList:
        return self.query_one("#pypi-results-list", OptionList)

    @property
    def pypi_status_label(self) -> Static:
        return self.query_one("#pypi-index-status", Static)

    @property
    def pypi_preview_label(self) -> Static:
        return self.query_one("#pypi-preview-content", Static)

    def focus_panel(self) -> None:
        if self.is_pypi_tab_active:
            self.pypi_search_input.focus()
        elif self.is_tree_tab_active:
            self.tree_widget.focus()
        elif self.is_queue_tab_active:
            self.queue_table.focus()
        elif self.is_audit_tab_active:
            self.query_one("#audit-tab-results", VerticalScroll).focus()
        else:
            self.table.focus()

    def show_deps_tab(self) -> None:
        self.tabs.active = "tab-deps"
        self.table.focus()
        self._update_subtitle()

    def show_pypi_tab(self) -> None:
        self.tabs.active = "tab-pypi"
        if not self._pypi_synced_once:
            self._pypi_synced_once = True
            self._sync_pypi_index(force=False)
        self.pypi_search_input.focus()
        self._update_subtitle()

    def show_audit_tab(self) -> None:
        self.tabs.active = "tab-audit"
        self.update_audit_view(self._all_deps)
        self.tabs.focus()
        self._update_subtitle()

    def show_tree_tab(
        self,
        dep: DependencyRecord | None = None,
        python_exe: Path | None = None,
    ) -> None:
        self.tabs.active = "tab-tree"
        if dep is not None and python_exe is not None:
            self._tree_dep = dep
            self._tree_graph = None
            self.query_one("#tree-tab-status", Static).update("Loading dependency graph...")
            self._load_tree_graph(python_exe)
        self.tree_widget.focus()
        self._update_subtitle()

    def show_queue_tab(self) -> None:
        self.tabs.active = "tab-queue"
        self.refresh_queue()
        self.queue_table.focus()
        self._update_subtitle()

    def cycle_tab(self, direction: int = 1) -> None:
        cur = self.tabs.active or "tab-deps"
        idx = _TAB_ORDER.index(cur) if cur in _TAB_ORDER else 0
        nxt = _TAB_ORDER[(idx + direction) % len(_TAB_ORDER)]
        if nxt == "tab-deps":
            self.show_deps_tab()
        elif nxt == "tab-pypi":
            self.show_pypi_tab()
        elif nxt == "tab-audit":
            self.show_audit_tab()
        elif nxt == "tab-tree":
            self.show_tree_tab()
        else:
            self.show_queue_tab()

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if event.pane.id == "tab-pypi" and not self._pypi_synced_once:
            self._pypi_synced_once = True
            self._sync_pypi_index(force=False)
        elif event.pane.id == "tab-audit":
            self.update_audit_view(self._all_deps)
        elif event.pane.id == "tab-queue":
            self.refresh_queue()
        self._update_subtitle()

    def _update_subtitle(self) -> None:
        active = self.tabs.active
        if active == "tab-deps":
            total = len(self._all_deps)
            visible = len(self._visible_deps)
            _, sort_label = _SORT_MODES[self._sort_idx]
            parts: list[str] = [f"Sort: {sort_label}"]
            if self.selected_packages:
                parts.append(f"{len(self.selected_packages)} selected")
            if visible == 0:
                parts.append("0 of 0" if total == 0 else f"0 of {total} filtered")
            else:
                pos = min(self.table.cursor_row + 1, visible)
                if self._filter_query.strip():
                    parts.append(f"{pos} of {visible} ({total} total)")
                else:
                    parts.append(f"{pos} of {total}")
            self.border_subtitle = " | ".join(parts)
        elif active == "tab-pypi":
            total = len(self._pypi_results)
            idx = self.pypi_results_list.highlighted
            pos = (idx + 1) if (idx is not None and total > 0) else 0
            self.border_subtitle = f"{pos} of {total}" if total else "0 results"
        elif active == "tab-audit":
            vuln_count = sum(len(d.vulnerabilities) for d in self._all_deps)
            self.border_subtitle = f"{vuln_count} advisories"
        elif active == "tab-tree":
            self.border_subtitle = "Required By" if self._tree_mode == "reverse" else "Depends On"
        elif active == "tab-queue":
            total = len(self._queue_tasks)
            pos = min(self.queue_table.cursor_row + 1, total) if total else 0
            self.border_subtitle = f"{pos} of {total}"

    def toggle_filter(self, show: bool | None = None) -> None:
        self.tabs.active = "tab-deps"
        inp = self.filter_input
        should_show = (not inp.has_class("visible")) if show is None else show
        if should_show:
            inp.add_class("visible")
            inp.focus()
        else:
            inp.remove_class("visible")
            inp.value = ""
            self._filter_query = ""
            self._render_rows()
            self.table.focus()

    def get_highlighted_dependency(self) -> DependencyRecord | None:
        row_idx = self.table.cursor_row
        if 0 <= row_idx < len(self._visible_deps):
            return self._visible_deps[row_idx]
        return None

    def get_target_dependencies(self) -> list[DependencyRecord]:
        """Return multi-selected dependencies if any, else the highlighted row."""
        if self.selected_packages:
            return [d for d in self._all_deps if d.name in self.selected_packages]
        dep = self.get_highlighted_dependency()
        return [dep] if dep is not None else []

    def toggle_selected_row(self) -> None:
        dep = self.get_highlighted_dependency()
        if dep is None:
            return
        cur_row = self.table.cursor_row
        if dep.name in self.selected_packages:
            self.selected_packages.remove(dep.name)
        else:
            self.selected_packages.add(dep.name)
        self._render_rows()
        if self._visible_deps:
            nxt = min(cur_row + 1, len(self._visible_deps) - 1)
            self.table.move_cursor(row=nxt)
        self._update_subtitle()

    def clear_selection(self) -> bool:
        if not self.selected_packages:
            return False
        self.selected_packages.clear()
        self._render_rows()
        return True

    def cycle_sort_mode(self) -> str:
        self._sort_idx = (self._sort_idx + 1) % len(_SORT_MODES)
        self._render_rows()
        return _SORT_MODES[self._sort_idx][1]

    def update_audit_health(
        self,
        conflicts: list[DependencyConflict],
        licenses: list[LicenseInfo],
    ) -> None:
        self._conflicts = conflicts
        self._licenses = licenses
        if self.is_audit_tab_active:
            self.update_audit_view(self._all_deps)

    def get_selected_audit_yank_text(self) -> str | None:
        """Return a useful CVE URL or conflict line for `y` inside Audit tab."""
        for dep in self._all_deps:
            for vuln in dep.vulnerabilities:
                if vuln.reference_url:
                    return vuln.reference_url
                return f"https://osv.dev/vulnerability/{vuln.id}"
        if self._conflicts:
            return self._conflicts[0].message
        return None

    def update_dependencies(self, deps: list[DependencyRecord]) -> None:
        self._all_deps = deps
        synced = sum(1 for d in deps if d.status == DependencyStatus.SYNCED)
        missing = sum(1 for d in deps if d.status == DependencyStatus.MISSING)
        undeclared = sum(1 for d in deps if d.status == DependencyStatus.UNDECLARED)
        unused = sum(1 for d in deps if d.status == DependencyStatus.UNUSED)
        ignored = sum(1 for d in deps if d.status == DependencyStatus.IGNORED)
        conflict_pkgs = sum(1 for d in deps if d.conflicts)
        vuln_pkgs = sum(1 for d in deps if d.vulnerabilities)
        outdated_pkgs = sum(1 for d in deps if d.installed_version and d.latest_version)
        title = (
            f"[3] Packages ({synced} synced, {missing} missing, {undeclared} undeclared, {unused} unused"
        )
        if ignored:
            title += f", [dim]{ignored} ignored[/dim]"
        if conflict_pkgs:
            title += f", [bold magenta]{conflict_pkgs} conflict[/bold magenta]"
        if vuln_pkgs:
            title += f", [bold red]{vuln_pkgs} vuln[/bold red]"
        if outdated_pkgs:
            title += f", [cyan]{outdated_pkgs} outdated[/cyan]"
        title += ")"
        self.border_title = title
        self._render_rows()
        if self.is_audit_tab_active:
            self.update_audit_view(deps)

    def _render_rows(self) -> None:
        prev_row = self.table.cursor_row
        self.table.clear()
        q = self._filter_query.strip().lower()
        self._visible_deps = [
            d
            for d in self._all_deps
            if not q
            or q in d.display_name.lower()
            or q in d.status.value.lower()
            or (bool(d.conflicts) and q in "conflict")
            or (bool(d.vulnerabilities) and q in "vuln")
            or (bool(d.installed_version and d.latest_version) and q in "outdated")
            or any(q in m.lower() for m in d.imported_as)
        ]

        sort_key, _ = _SORT_MODES[self._sort_idx]
        if sort_key == "name":
            self._visible_deps.sort(key=lambda d: d.display_name.lower())
        elif sort_key == "size":
            self._visible_deps.sort(
                key=lambda d: (-(d.size_bytes or -1), d.display_name.lower())
            )
        elif sort_key == "outdated":
            self._visible_deps.sort(
                key=lambda d: (
                    0 if (d.installed_version and d.latest_version) else 1,
                    d.display_name.lower(),
                )
            )
        else:
            # Default: VULN/CONFLICT -> MISSING -> UNDECLARED -> UNUSED -> SYNCED -> IGNORED
            self._visible_deps.sort(
                key=lambda d: (
                    0 if (d.vulnerabilities or d.conflicts) else _STATUS_RANK.get(d.status, 9),
                    d.display_name.lower(),
                )
            )

        status_styles = {
            DependencyStatus.SYNCED: "bold green",
            DependencyStatus.MISSING: "bold red",
            DependencyStatus.UNDECLARED: "bold dark_orange",
            DependencyStatus.UNUSED: "dim yellow",
            DependencyStatus.IGNORED: "dim",
        }

        for dep in self._visible_deps:
            pkg_txt = Text()
            if dep.name in self.selected_packages:
                pkg_txt.append("[x] ", style="bold cyan")
            pkg_txt.append(dep.display_name, style="bold white" if dep.name in self.selected_packages else "white")

            status_txt = Text(dep.status.value, style=status_styles[dep.status])
            if dep.conflicts:
                status_txt.append(" CONFLICT", style="bold magenta")
            if dep.vulnerabilities:
                status_txt.append(f" VULN ({len(dep.vulnerabilities)})", style="bold red")
            size_txt = format_pkg_size(dep.size_bytes) if dep.installed_version else "-"
            declared_txt = dep.declared_spec or ("declared" if dep.declared_source else "-")
            if dep.installed_version and dep.latest_version:
                installed_txt: str | Text = Text(dep.installed_version, style="white")
                installed_txt.append(f" ↑ {dep.latest_version}", style="bold cyan")
            else:
                installed_txt = dep.installed_version or "-"
            imports_txt = ", ".join(dep.imported_as) if dep.imported_as else (dep.note or "-")
            self.table.add_row(
                pkg_txt,
                status_txt,
                size_txt,
                declared_txt,
                installed_txt,
                imports_txt,
            )

        if self._visible_deps:
            self.table.move_cursor(row=min(prev_row, len(self._visible_deps) - 1))
        self._update_subtitle()

    # --- Audit Tab ---

    def update_audit_view(self, deps: list[DependencyRecord]) -> None:
        summary_lbl = self.query_one("#audit-tab-summary", Static)
        body_lbl = self.query_one("#audit-tab-body", Static)
        vulnerable = [d for d in deps if d.vulnerabilities]
        total_adv = sum(len(d.vulnerabilities) for d in vulnerable)
        copyleft = sum(1 for lic in self._licenses if lic.flag == "COPYLEFT")
        unknown_lic = sum(1 for lic in self._licenses if lic.flag == "UNKNOWN")

        summary_lbl.update(
            f"[bold red]{total_adv} CVE(s)[/bold red]  •  "
            f"[bold magenta]{len(self._conflicts)} conflict(s)[/bold magenta]  •  "
            f"[yellow]{copyleft} copyleft / {unknown_lic} unknown license(s)[/yellow]  "
            "[dim]• A:re-audit  y:copy URL[/dim]"
        )

        out = Text()
        # Section 1: Security Advisories (OSV CVEs)
        out.append("1. Security Advisories (OSV CVEs)\n", style="bold cyan underline")
        if not vulnerable:
            out.append("  No vulnerabilities cached. Press A to audit via OSV.dev.\n\n", style="dim")
        else:
            for dep in vulnerable:
                out.append(f"  {dep.display_name} ({dep.installed_version or '?'})\n", style="bold white")
                for vuln in dep.vulnerabilities:
                    hdr, smry = _format_advisory(vuln)
                    out.append("    • ")
                    out.append_text(hdr)
                    out.append("\n      ")
                    out.append_text(smry)
                    out.append("\n")
            out.append("\n")

        # Section 2: Dependency Conflicts (uv pip check)
        out.append("2. Dependency Conflicts (uv pip check)\n", style="bold cyan underline")
        if not self._conflicts:
            out.append("  No broken or incompatible requirements detected.\n\n", style="dim green")
        else:
            for conflict in self._conflicts:
                out.append("  • ", style="bold magenta")
                out.append(f"{conflict.message}\n", style="magenta")
            out.append("\n")

        # Section 3: License Summary
        out.append("3. License Summary\n", style="bold cyan underline")
        if not self._licenses:
            out.append("  No installed package licenses scanned yet.\n", style="dim")
        else:
            out.append(f"  {'Package':<24} {'Version':<12} {'License':<28} Flag\n", style="bold dim")
            for lic in self._licenses[:60]:
                flag_style = (
                    "bold red"
                    if lic.flag == "COPYLEFT"
                    else ("yellow" if lic.flag == "UNKNOWN" else "dim")
                )
                out.append(f"  {lic.package[:23]:<24} {lic.version[:11]:<12} {lic.license_name[:27]:<28} ")
                out.append(f"{lic.flag or '-'}\n", style=flag_style)

        body_lbl.update(out)

    # --- Tree Tab ---

    def _update_tree_mode_label(self) -> None:
        tabs = Text()
        if self._tree_mode == "reverse":
            tabs.append("● Required By", style="bold cyan")
            tabs.append("   ")
            tabs.append("○ Depends On", style="dim")
        else:
            tabs.append("○ Required By", style="dim")
            tabs.append("   ")
            tabs.append("● Depends On", style="bold cyan")
        tabs.append("   (v or r/f to switch)", style="dim")
        self.query_one("#tree-tab-mode", Static).update(tabs)

    @work(thread=True, exclusive=True, group="tab_tree")
    def _load_tree_graph(self, python_exe: Path) -> None:
        graph = load_dependency_graph(python_exe)
        self.app.call_from_thread(self._apply_tree_graph, graph)

    def _apply_tree_graph(self, graph: DependencyGraph) -> None:
        self._tree_graph = graph
        self._render_tree()

    def _format_tree_node(
        self,
        node: TreeNode,
        parent_name: str | None = None,
        is_root: bool = False,
    ) -> Text:
        label = Text()
        if node.missing:
            label.append(node.display_name, style="bold red")
            label.append(" [missing]", style="bold red")
        elif is_root:
            label.append(node.display_name, style="bold cyan")
            if node.version:
                label.append(f" {node.version}", style="cyan")
        else:
            label.append(node.display_name, style="bold white")
            if node.version:
                label.append(f" {node.version}", style="green")
        if node.constraint and not is_root:
            if self._tree_mode == "reverse" and parent_name:
                label.append(f" (requires {parent_name}{node.constraint})", style="dim")
            else:
                label.append(f" ({node.constraint})", style="dim")
        if node.circular:
            label.append(" (circular)", style="bold yellow")
        if node.truncated:
            label.append(" (max depth)", style="dim")
        return label

    def _populate_tree_node(
        self,
        ui_node: TextualTreeNode[str],
        data_node: TreeNode,
        depth: int,
    ) -> None:
        for child in data_node.children:
            lbl = self._format_tree_node(child, parent_name=data_node.display_name)
            if child.children:
                branch = ui_node.add(lbl, data=child.name, expand=(depth < 1))
                self._populate_tree_node(branch, child, depth + 1)
            else:
                ui_node.add_leaf(lbl, data=child.name)

    def _render_tree(self) -> None:
        self._update_tree_mode_label()
        tree = self.tree_widget
        tree.clear()
        status = self.query_one("#tree-tab-status", Static)

        if self._tree_dep is None or self._tree_graph is None:
            status.update(
                "[dim]Select an installed package in Dependencies and press [bold cyan]t[/bold cyan].[/dim]"
            )
            return
        if self._tree_graph.error:
            status.update(f"[bold red]{self._tree_graph.error}[/]")
            return

        root_data = (
            self._tree_graph.get_reverse_tree(self._tree_dep.name)
            if self._tree_mode == "reverse"
            else self._tree_graph.get_forward_tree(self._tree_dep.name)
        )
        tree.root.set_label(self._format_tree_node(root_data, is_root=True))
        tree.root.data = root_data.name
        self._populate_tree_node(tree.root, root_data, depth=0)
        tree.root.expand()

        if not root_data.children:
            if self._tree_mode == "reverse":
                status.update(
                    "[dim]Top-level package — not required by any other installed package.[/dim]"
                )
            else:
                status.update("[dim]No runtime dependencies.[/dim]")
        else:
            count = len(root_data.children)
            word = (
                ("dependent" if count == 1 else "dependents")
                if self._tree_mode == "reverse"
                else ("dependency" if count == 1 else "dependencies")
            )
            status.update(f"[dim]{count} direct {word}[/dim]")
        self._update_subtitle()

    # --- Queue Tab ---

    def refresh_queue(self) -> None:
        if self._download_manager is None:
            return
        tasks = self._download_manager.list_tasks()
        prev_row = self.queue_table.cursor_row
        self._queue_tasks = list(tasks)

        running = sum(1 for t in tasks if t.status == TaskStatus.RUNNING)
        queued = sum(1 for t in tasks if t.status == TaskStatus.QUEUED)
        status_lbl = self.query_one("#queue-tab-status", Static)
        if not tasks:
            status_lbl.update("[dim]Queue is empty. Use Search PyPI to queue packages.[/dim]")
        else:
            status_lbl.update(
                f"[dim]{len(tasks)} task(s) • {running} running • {queued} queued  "
                "(x:cancel  r:retry  c:clear)[/dim]"
            )

        status_styles = {
            TaskStatus.QUEUED: "dim",
            TaskStatus.RUNNING: "bold cyan",
            TaskStatus.DONE: "bold green",
            TaskStatus.FAILED: "bold red",
            TaskStatus.CANCELLED: "bold yellow",
        }
        self.queue_table.clear()
        for task in self._queue_tasks:
            self.queue_table.add_row(
                task.spec,
                task.mode.value,
                Text(task.status.value, style=status_styles[task.status]),
                _format_progress(task),
                task.error or "",
            )
        if self._queue_tasks:
            self.queue_table.move_cursor(row=min(prev_row, len(self._queue_tasks) - 1))
        self._update_subtitle()

    # --- PyPI Search Tab Workers & Handlers ---

    @work(exclusive=True, group="pypi_tab_index")
    async def _sync_pypi_index(self, force: bool = False) -> None:
        self.pypi_status_label.update("[yellow]Syncing PyPI index...[/]")
        try:
            await sync_index(force=force)
        except Exception as exc:
            self.pypi_status_label.update(f"[bold red]Index error: {exc}[/]")
            return
        self.pypi_status_label.update("[bold green]Index ready[/]")
        self._run_pypi_search(self.pypi_search_input.value)

    def _run_pypi_search(self, query: str) -> None:
        matches = search_packages(query, limit=30)
        self._pypi_results = matches
        ol = self.pypi_results_list
        ol.clear_options()
        if not matches:
            self._pypi_selected = None
            if query.strip():
                self.pypi_preview_label.update(f"[dim]No matches for '{query.strip()}'.[/]")
            else:
                self.pypi_preview_label.update("[dim]Start typing to search PyPI packages.[/]")
            self._update_subtitle()
            return

        ol.add_options(matches)
        ol.highlighted = 0
        self._pypi_selected = matches[0]
        self._load_pypi_detail(matches[0])
        self._update_subtitle()

    @work(exclusive=True, group="pypi_tab_detail")
    async def _load_pypi_detail(self, pkg_name: str) -> None:
        self.pypi_preview_label.update(f"[dim]Loading metadata for {pkg_name}...[/]")
        detail: PackageDetail = await fetch_package_detail(pkg_name)
        if detail.error:
            self.pypi_preview_label.update(f"[bold red]{detail.error}[/]")
            return

        preview = Text()
        preview.append(detail.name, style="bold cyan")
        if detail.latest_version:
            preview.append(f"  {detail.latest_version}", style="bold green")
        preview.append("\n\n")
        if detail.summary:
            preview.append(detail.summary + "\n\n", style="white")
        preview.append("Requires Python: ", style="bold")
        preview.append((detail.requires_python or "-") + "\n", style="cyan")
        preview.append("License:         ", style="bold")
        preview.append((detail.license or "-") + "\n", style="white")
        preview.append("Homepage:        ", style="bold")
        preview.append((detail.home_page or "-") + "\n", style="dim")
        if detail.versions:
            preview.append(
                f"Releases:        {len(detail.versions)} (latest: {detail.versions[0]})",
                style="dim",
            )
        self.pypi_preview_label.update(preview)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id in {"deps-table", "queue-tab-table"}:
            self._update_subtitle()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "deps-filter-input":
            self._filter_query = event.value
            self._render_rows()
        elif event.input.id == "pypi-search-input":
            if self._pypi_debounce_timer is not None:
                self._pypi_debounce_timer.stop()
            query = event.value
            self._pypi_debounce_timer = self.set_timer(
                0.15, lambda: self._run_pypi_search(query)
            )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "deps-filter-input":
            self.table.focus()
        elif event.input.id == "pypi-search-input" and self._pypi_results:
            self.pypi_results_list.focus()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id != "pypi-results-list":
            return
        idx = event.option_index
        if 0 <= idx < len(self._pypi_results):
            pkg = self._pypi_results[idx]
            if pkg != self._pypi_selected:
                self._pypi_selected = pkg
                self._load_pypi_detail(pkg)
            self._update_subtitle()

    def action_cursor_down(self) -> None:
        if self.is_tree_tab_active:
            self.tree_widget.action_cursor_down()
        elif self.is_queue_tab_active:
            self.queue_table.action_cursor_down()
        elif not self.is_pypi_tab_active and not self.is_audit_tab_active:
            self.table.action_cursor_down()

    def action_cursor_up(self) -> None:
        if self.is_tree_tab_active:
            self.tree_widget.action_cursor_up()
        elif self.is_queue_tab_active:
            self.queue_table.action_cursor_up()
        elif not self.is_pypi_tab_active and not self.is_audit_tab_active:
            self.table.action_cursor_up()

    def action_toggle_tree_mode(self) -> None:
        if self.is_tree_tab_active:
            self._tree_mode = "forward" if self._tree_mode == "reverse" else "reverse"
            self._render_tree()

    def action_tree_reverse(self) -> None:
        if self.is_tree_tab_active and self._tree_mode != "reverse":
            self._tree_mode = "reverse"
            self._render_tree()

    def action_tree_forward(self) -> None:
        if self.is_tree_tab_active and self._tree_mode != "forward":
            self._tree_mode = "forward"
            self._render_tree()

    def action_queue_cancel(self) -> None:
        if not self.is_queue_tab_active or self._download_manager is None:
            return
        idx = self.queue_table.cursor_row
        if 0 <= idx < len(self._queue_tasks):
            if self._download_manager.cancel(self._queue_tasks[idx].id):
                self.refresh_queue()

    def action_queue_clear(self) -> None:
        if not self.is_queue_tab_active or self._download_manager is None:
            return
        if self._download_manager.clear_completed():
            self.refresh_queue()

    def action_refresh_pypi_index(self) -> None:
        if self.is_pypi_tab_active and not isinstance(self.app.focused, Input):
            self._sync_pypi_index(force=True)

    def _emit_pypi_action(self, action: str) -> None:
        if (
            self.is_pypi_tab_active
            and not isinstance(self.app.focused, Input)
            and self._pypi_selected
        ):
            self.post_message(self.PyPIActionRequested(action, self._pypi_selected))

    def action_pypi_add(self) -> None:
        self._emit_pypi_action("add")

    def action_pypi_install(self) -> None:
        self._emit_pypi_action("install")

    def action_pypi_wheel(self) -> None:
        self._emit_pypi_action("wheel")
