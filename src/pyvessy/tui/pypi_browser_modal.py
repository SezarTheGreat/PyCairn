"""Interactive PyPI package browser modal with local index search and live preview."""

from __future__ import annotations

from collections.abc import Callable

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.timer import Timer
from textual.widgets import Input, Label, OptionList, Static

from pyvessy.core.pypi_index import (
    PackageDetail,
    fetch_package_detail,
    search_packages,
    sync_index,
)


class PyPIBrowserModal(ModalScreen[tuple[str, str] | None]):
    """Split-pane modal for searching PyPI and installing packages via uv."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close", show=False),
        Binding("R", "refresh_index", "Refresh Index", show=False),
        Binding("a", "add_package", "uv add", show=False),
        Binding("i", "install_package", "uv pip install", show=False),
        Binding("w", "download_wheel", "Download Wheel", show=False),
    ]

    def __init__(self, on_enqueue: Callable[[str, str], None] | None = None) -> None:
        super().__init__()
        self._on_enqueue = on_enqueue
        self._debounce_timer: Timer | None = None
        self._current_results: list[str] = []
        self._selected_pkg: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="pypi-browser-dialog", classes="modal-dialog"):
            yield Label("PyPI Package Browser", classes="modal-title")
            with Horizontal(id="pypi-top-bar"):
                yield Input(
                    placeholder="Search PyPI packages (e.g. httpx, rich, pandas)...",
                    id="pypi-search-input",
                )
                yield Static("Syncing PyPI index...", id="pypi-index-status")
            with Horizontal(id="pypi-main-split"):
                yield OptionList(id="pypi-results-list")
                with VerticalScroll(id="pypi-preview-pane"):
                    yield Static(
                        "[dim]Start typing to search PyPI packages.[/]",
                        id="pypi-preview-content",
                    )
            with Horizontal(id="pypi-browser-footer"):
                yield Static(
                    "[bold cyan]a[/]:uv add  "
                    "[bold cyan]i[/]:uv pip install  "
                    "[bold cyan]w[/]:download wheel  "
                    "[bold cyan]R[/]:refresh index  "
                    "[bold cyan]↑/↓[/]:move  "
                    "[bold cyan]Esc[/]:close",
                    id="pypi-footer-hints",
                )

    def on_mount(self) -> None:
        self.search_input.focus()
        self._sync_index_worker(force=False)

    @property
    def search_input(self) -> Input:
        return self.query_one("#pypi-search-input", Input)

    @property
    def results_list(self) -> OptionList:
        return self.query_one("#pypi-results-list", OptionList)

    @property
    def status_label(self) -> Static:
        return self.query_one("#pypi-index-status", Static)

    @property
    def preview_label(self) -> Static:
        return self.query_one("#pypi-preview-content", Static)

    @work(exclusive=True, group="pypi_index")
    async def _sync_index_worker(self, force: bool = False) -> None:
        self.status_label.update("[yellow]Syncing PyPI index...[/]")
        try:
            await sync_index(force=force)
        except Exception as exc:
            self.status_label.update(f"[bold red]Index error: {exc}[/]")
            return
        self.status_label.update("[bold green]Index ready[/]")
        # Re-run current query in case the user already typed while syncing
        self._run_search(self.search_input.value)

    def _run_search(self, query: str) -> None:
        matches = search_packages(query, limit=30)
        self._current_results = matches
        ol = self.results_list
        ol.clear_options()
        if not matches:
            self._selected_pkg = None
            if query.strip():
                self.preview_label.update(f"[dim]No matches for '{query.strip()}'.[/]")
            else:
                self.preview_label.update("[dim]Start typing to search PyPI packages.[/]")
            return

        ol.add_options(matches)
        ol.highlighted = 0
        self._selected_pkg = matches[0]
        self._load_detail_worker(matches[0])

    @work(exclusive=True, group="pypi_detail")
    async def _load_detail_worker(self, pkg_name: str) -> None:
        self.preview_label.update(f"[dim]Loading metadata for {pkg_name}...[/]")
        detail: PackageDetail = await fetch_package_detail(pkg_name)
        if detail.error:
            self.preview_label.update(f"[bold red]{detail.error}[/]")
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
        self.preview_label.update(preview)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "pypi-search-input":
            return
        if self._debounce_timer is not None:
            self._debounce_timer.stop()
        query = event.value
        self._debounce_timer = self.set_timer(0.15, lambda: self._run_search(query))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "pypi-search-input" and self._current_results:
            self.results_list.focus()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id != "pypi-results-list":
            return
        idx = event.option_index
        if 0 <= idx < len(self._current_results):
            pkg = self._current_results[idx]
            if pkg != self._selected_pkg:
                self._selected_pkg = pkg
                self._load_detail_worker(pkg)

    def action_refresh_index(self) -> None:
        if isinstance(self.focused, Input):
            return
        self._sync_index_worker(force=True)

    def action_add_package(self) -> None:
        if isinstance(self.focused, Input):
            return
        if not self._selected_pkg:
            return
        if self._on_enqueue is not None:
            self._on_enqueue("add", self._selected_pkg)
        else:
            self.dismiss(("add", self._selected_pkg))

    def action_install_package(self) -> None:
        if isinstance(self.focused, Input):
            return
        if not self._selected_pkg:
            return
        if self._on_enqueue is not None:
            self._on_enqueue("install", self._selected_pkg)
        else:
            self.dismiss(("install", self._selected_pkg))

    def action_download_wheel(self) -> None:
        if isinstance(self.focused, Input):
            return
        if not self._selected_pkg:
            return
        if self._on_enqueue is not None:
            self._on_enqueue("wheel", self._selected_pkg)
        else:
            self.dismiss(("wheel", self._selected_pkg))
