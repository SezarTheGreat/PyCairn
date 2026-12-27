"""Package detail and PyPI version picker modal."""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Label, ListItem, ListView, Static

from pycairn.core.models import DependencyRecord, VulnerabilityInfo
from pycairn.core.pypi_client import PyPIVersionsResult, fetch_package_versions


def _severity_style(severity: str) -> str:
    upper = severity.upper()
    if "CRITICAL" in upper or "HIGH" in upper:
        return "bold red"
    if "MODERATE" in upper or "MEDIUM" in upper:
        return "bold yellow"
    if "LOW" in upper:
        return "cyan"
    return "dim"


def _format_advisory(vuln: VulnerabilityInfo) -> tuple[Text, Text]:
    cve = next((a for a in vuln.aliases if a.upper().startswith("CVE-")), None)
    header = Text()
    if cve:
        header.append(cve, style="bold red")
        header.append(f" ({vuln.id})", style="dim")
    else:
        header.append(vuln.id, style="bold red")
    header.append("  ")
    header.append(vuln.severity, style=_severity_style(vuln.severity))
    header.append("  ")
    if vuln.fixed_version:
        header.append(f"Fixed in: {vuln.fixed_version}", style="bold green")
    else:
        header.append("No fix listed", style="dim")

    summary_txt = Text(vuln.summary or "No summary provided.", style="white")
    return header, summary_txt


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
        Binding("y", "copy_first_location", "Copy Location", show=False),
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

        dialog_classes = (
            "modal-dialog has-vulns" if self._dep.vulnerabilities else "modal-dialog"
        )
        with Vertical(id="version-modal-dialog", classes=dialog_classes):
            yield Label(f"Package: {self._dep.display_name}", classes="modal-title")
            with Vertical(id="version-meta"):
                yield Static(
                    f"[bold]Installed:[/] {installed_txt}   "
                    f"[bold]Declared:[/] {declared_txt}   "
                    f"[bold]Imports:[/] {imports_txt}"
                )
            if self._dep.vulnerabilities:
                with VerticalScroll(id="version-vulns"):
                    yield Static(
                        f"Security Advisories ({len(self._dep.vulnerabilities)})",
                        classes="vuln-section-title",
                    )
                    for vuln in self._dep.vulnerabilities:
                        header, summary = _format_advisory(vuln)
                        yield Static(header, classes="vuln-header-line")
                        yield Static(summary, classes="vuln-summary")
            if self._dep.import_locations:
                count = len(self._dep.import_locations)
                loc_word = "location" if count == 1 else "locations"
                with VerticalScroll(id="version-locations"):
                    yield Static(
                        f"Used In ({count} {loc_word}) [dim](y: copy first)[/]",
                        classes="loc-section-title",
                    )
                    for loc in self._dep.import_locations:
                        line_txt = Text()
                        line_txt.append(f"{loc.file_path}:{loc.line_number}", style="bold cyan")
                        line_txt.append(f"  ({loc.module_name})", style="dim")
                        yield Static(line_txt, classes="loc-line")
            else:
                yield Static(
                    "Used In: Not imported in project codebase.",
                    id="version-locations-empty",
                )
            yield Input(
                placeholder="Filter versions (e.g. 2.3, Esc to clear)...",
                id="version-filter-input",
            )
            yield Static("Fetching versions from PyPI...", id="version-status")
            yield ListView(id="version-list")
            with Horizontal(id="version-modal-footer"):
                loc_hint = "[bold cyan]y[/]:copy loc  " if self._dep.import_locations else ""
                yield Static(
                    "[bold cyan]Enter[/]:install  "
                    "[bold cyan]d[/]:install & pin  "
                    "[bold cyan]/[/]:filter  "
                    "[bold cyan]p[/]:pre-releases  "
                    f"{loc_hint}"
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

    def action_copy_first_location(self) -> None:
        if not self._dep.import_locations:
            return
        first = self._dep.import_locations[0]
        ref = f"{first.file_path}:{first.line_number}"
        self.app.copy_to_clipboard(ref)
        self.notify(f"Copied: {ref}")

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
