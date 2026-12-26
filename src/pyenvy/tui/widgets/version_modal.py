"""Package detail and PyPI version picker modal."""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, ListItem, ListView, Static

from pyenvy.core.models import DependencyRecord
from pyenvy.core.pypi_client import PyPIVersionsResult, fetch_package_versions


class VersionItem(ListItem):
    """A single selectable PyPI release version row."""

    def __init__(self, version: str, is_installed: bool) -> None:
        self.version = version
        self.is_installed = is_installed
        label = Text()
        if is_installed:
            label.append("● ", style="bold green")
            label.append(version, style="bold green")
            label.append(" [installed]", style="bold green")
        else:
            label.append("  ")
            label.append(version, style="white")
        super().__init__(Label(label))


class PackageVersionModal(ModalScreen[tuple[str, str] | None]):
    """Modal displaying package details and available PyPI versions."""

    BINDINGS = [
        Binding("escape", "handle_escape", "Close", show=False),
        Binding("q", "cancel_modal", "Close", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("slash", "show_filter", "Filter", show=False),
        Binding("p", "toggle_prereleases", "Pre-releases", show=False),
        Binding("d", "pin_selected", "Install & Pin", show=False),
    ]

    def __init__(self, dep: DependencyRecord) -> None:
        super().__init__()
        self._dep = dep
        self._include_prereleases: bool = False
        self._all_versions: list[str] = []
        self._visible_versions: list[str] = []
        self._filter_query: str = ""
        self._last_error: str | None = None

    def compose(self) -> ComposeResult:
        installed_txt = self._dep.installed_version or "Not installed"
        declared_txt = self._dep.declared_spec or (
            "declared" if self._dep.declared_source else "Not declared"
        )
        imports_txt = ", ".join(self._dep.imported_as) or "-"

        with Vertical(id="version-modal-dialog", classes="modal-dialog"):
            yield Label(f"Package: {self._dep.display_name}", classes="modal-title")
            with Vertical(id="version-meta"):
                yield Static(
                    f"[bold]Installed:[/] {installed_txt}   "
                    f"[bold]Declared:[/] {declared_txt}   "
                    f"[bold]Imports:[/] {imports_txt}"
                )
            yield Input(
                placeholder="Filter versions (e.g. 2.3, Esc to clear)...",
                id="version-filter-input",
            )
            yield Static("Fetching versions from PyPI...", id="version-status")
            yield ListView(id="version-list")
            with Horizontal(id="version-modal-footer"):
                yield Static(
                    "[bold cyan]Enter[/]:install  "
                    "[bold cyan]d[/]:install & pin  "
                    "[bold cyan]/[/]:filter  "
                    "[bold cyan]p[/]:pre-releases  "
                    "[bold cyan]j/k[/]:move  "
                    "[bold cyan]Esc[/]:close",
                    id="version-footer-hints",
                )

    def on_mount(self) -> None:
        self.list_view.focus()
        self._load_versions()

    @property
    def list_view(self) -> ListView:
        return self.query_one("#version-list", ListView)

    @property
    def filter_input(self) -> Input:
        return self.query_one("#version-filter-input", Input)

    @property
    def status_label(self) -> Static:
        return self.query_one("#version-status", Static)

    @work(exclusive=True)
    async def _load_versions(self) -> None:
        self.status_label.update("Fetching versions from PyPI...")
        result: PyPIVersionsResult = await fetch_package_versions(
            self._dep.display_name,
            include_prereleases=self._include_prereleases,
        )
        self._last_error = result.error
        self._all_versions = result.versions
        self._render_versions(select_installed=True)

    def _render_versions(self, select_installed: bool = False) -> None:
        lv = self.list_view
        prev_idx = lv.index or 0
        lv.clear()

        if self._last_error:
            self._visible_versions = []
            self.status_label.update(f"[bold red]{self._last_error}[/]")
            return

        q = self._filter_query.strip().lower()
        self._visible_versions = [
            v for v in self._all_versions if not q or q in v.lower()
        ]

        pre_badge = "including pre-releases" if self._include_prereleases else "stable only"
        self.status_label.update(
            f"[dim]{len(self._visible_versions)}/{len(self._all_versions)} versions ({pre_badge})[/]"
        )

        installed_idx: int | None = None
        for idx, ver in enumerate(self._visible_versions):
            is_inst = self._dep.installed_version == ver
            if is_inst and installed_idx is None:
                installed_idx = idx
            lv.append(VersionItem(ver, is_installed=is_inst))

        if self._visible_versions:
            if select_installed and installed_idx is not None:
                lv.index = installed_idx
            else:
                lv.index = min(prev_idx, len(self._visible_versions) - 1)

    def _get_selected_version(self) -> str | None:
        idx = self.list_view.index
        if idx is not None and 0 <= idx < len(self._visible_versions):
            return self._visible_versions[idx]
        return None

    def action_cursor_down(self) -> None:
        self.list_view.action_cursor_down()

    def action_cursor_up(self) -> None:
        self.list_view.action_cursor_up()

    def action_show_filter(self) -> None:
        inp = self.filter_input
        inp.add_class("visible")
        inp.focus()

    def action_toggle_prereleases(self) -> None:
        self._include_prereleases = not self._include_prereleases
        self._load_versions()

    def action_pin_selected(self) -> None:
        ver = self._get_selected_version()
        if ver:
            self.dismiss(("pin", ver))

    def action_cancel_modal(self) -> None:
        self.dismiss(None)

    def action_handle_escape(self) -> None:
        inp = self.filter_input
        if inp.has_class("visible"):
            inp.remove_class("visible")
            inp.value = ""
            self._filter_query = ""
            self._render_versions(select_installed=False)
            self.list_view.focus()
            return
        self.dismiss(None)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, VersionItem):
            self.dismiss(("install", event.item.version))

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "version-filter-input":
            self._filter_query = event.value
            self._render_versions(select_installed=False)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "version-filter-input":
            self.list_view.focus()
