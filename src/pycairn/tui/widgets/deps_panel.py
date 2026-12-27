"""Panel 3: Dependencies DataTable with status badges and filtering."""

from __future__ import annotations

from rich.text import Text
from textual.binding import Binding
from textual.widgets import DataTable, Input, Static

from pycairn.core.models import DependencyRecord, DependencyStatus


class DepsPanel(Static):
    """Right-hand panel showing reconciled dependencies."""

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.border_title = "[3] Dependencies"
        self._all_deps: list[DependencyRecord] = []
        self._visible_deps: list[DependencyRecord] = []
        self._filter_query: str = ""

    def compose(self):
        yield Input(placeholder="Filter dependencies (Esc to clear)...", id="deps-filter-input")
        yield DataTable(id="deps-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.table
        table.add_columns("Package", "Status", "Declared", "Installed", "Imports")

    @property
    def table(self) -> DataTable:
        return self.query_one("#deps-table", DataTable)

    @property
    def filter_input(self) -> Input:
        return self.query_one("#deps-filter-input", Input)

    def focus_panel(self) -> None:
        self.table.focus()

    def toggle_filter(self, show: bool | None = None) -> None:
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

    def update_dependencies(self, deps: list[DependencyRecord]) -> None:
        self._all_deps = deps
        synced = sum(1 for d in deps if d.status == DependencyStatus.SYNCED)
        missing = sum(1 for d in deps if d.status == DependencyStatus.MISSING)
        undeclared = sum(1 for d in deps if d.status == DependencyStatus.UNDECLARED)
        unused = sum(1 for d in deps if d.status == DependencyStatus.UNUSED)
        ignored = sum(1 for d in deps if d.status == DependencyStatus.IGNORED)
        vuln_pkgs = sum(1 for d in deps if d.vulnerabilities)
        outdated_pkgs = sum(1 for d in deps if d.installed_version and d.latest_version)
        title = (
            f"[3] Dependencies ({synced} synced, {missing} missing, {undeclared} undeclared, {unused} unused"
        )
        if ignored:
            title += f", [dim]{ignored} ignored[/dim]"
        if vuln_pkgs:
            title += f", [bold red]{vuln_pkgs} vuln[/bold red]"
        if outdated_pkgs:
            title += f", [cyan]{outdated_pkgs} outdated[/cyan]"
        title += ")"
        self.border_title = title
        self._render_rows()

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
            or (bool(d.vulnerabilities) and q in "vuln")
            or (bool(d.installed_version and d.latest_version) and q in "outdated")
            or any(q in m.lower() for m in d.imported_as)
        ]

        status_styles = {
            DependencyStatus.SYNCED: "bold green",
            DependencyStatus.MISSING: "bold red",
            DependencyStatus.UNDECLARED: "bold dark_orange",
            DependencyStatus.UNUSED: "dim yellow",
            DependencyStatus.IGNORED: "dim",
        }

        for dep in self._visible_deps:
            status_txt = Text(dep.status.value, style=status_styles[dep.status])
            if dep.vulnerabilities:
                status_txt.append(f" VULN ({len(dep.vulnerabilities)})", style="bold red")
            declared_txt = dep.declared_spec or ("declared" if dep.declared_source else "-")
            if dep.installed_version and dep.latest_version:
                installed_txt: str | Text = Text(dep.installed_version, style="white")
                installed_txt.append(f" ↑ {dep.latest_version}", style="bold cyan")
            else:
                installed_txt = dep.installed_version or "-"
            imports_txt = ", ".join(dep.imported_as) if dep.imported_as else (dep.note or "-")
            self.table.add_row(
                dep.display_name,
                status_txt,
                declared_txt,
                installed_txt,
                imports_txt,
            )

        if self._visible_deps:
            self.table.move_cursor(row=min(prev_row, len(self._visible_deps) - 1))

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "deps-filter-input":
            self._filter_query = event.value
            self._render_rows()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "deps-filter-input":
            self.table.focus()

    def action_cursor_down(self) -> None:
        self.table.action_cursor_down()

    def action_cursor_up(self) -> None:
        self.table.action_cursor_up()
