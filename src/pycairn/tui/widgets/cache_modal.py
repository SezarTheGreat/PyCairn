"""uv package cache inspection and cleanup modal."""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, ListItem, ListView, Static

from pycairn.core.env_detector import format_size
from pycairn.core.env_manager import get_uv_cache_info


class CacheActionItem(ListItem):
    """A single selectable cache cleanup option."""

    def __init__(self, action_id: str, shortcut: str, title: str, subtitle: str) -> None:
        self.action_id = action_id
        text = Text()
        text.append(f"[{shortcut}] ", style="bold cyan")
        text.append(title, style="bold white")
        text.append(f"  — {subtitle}", style="dim")
        super().__init__(Label(text))


class CacheCleanupModal(ModalScreen[str | None]):
    """Modal displaying uv cache path/size and prune/clean actions."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close", show=False),
        Binding("q", "dismiss", "Close", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("1", "trigger('prune')", "Prune", show=False),
        Binding("2", "trigger('clean')", "Clean", show=False),
    ]

    def compose(self) -> ComposeResult:
        prune_item = CacheActionItem(
            "prune",
            "1",
            "Prune unused cache",
            "uv cache prune (recommended, safe)",
        )
        clean_item = CacheActionItem(
            "clean",
            "2",
            "Clean entire cache",
            "uv cache clean (frees maximum space)",
        )
        with Vertical(id="cache-modal-dialog", classes="modal-dialog"):
            yield Label("uv Cache Cleanup", classes="modal-title")
            yield Static("Calculating uv cache size...", id="cache-info")
            yield ListView(prune_item, clean_item, id="cache-action-list")
            with Horizontal(id="cache-modal-footer"):
                yield Static(
                    "[bold cyan]1-2/Enter[/]:run  "
                    "[bold cyan]j/k[/]:move  "
                    "[bold cyan]Esc[/]:close",
                    id="cache-footer-hints",
                )

    def on_mount(self) -> None:
        lv = self.query_one("#cache-action-list", ListView)
        lv.index = 0
        lv.focus()
        self._load_cache_info()

    @work(exclusive=True, group="cache_info")
    async def _load_cache_info(self) -> None:
        cache_dir, size_bytes = await get_uv_cache_info()
        info_label = self.query_one("#cache-info", Static)
        if cache_dir is None:
            info_label.update("[bold red]uv cache directory unavailable (is uv installed?).[/]")
            return
        size_txt = format_size(size_bytes) if size_bytes is not None else "unknown"
        info_label.update(
            f"[bold]Path:[/] {cache_dir}\n[bold]Current size:[/] [cyan]{size_txt}[/]"
        )

    def action_trigger(self, action_id: str) -> None:
        self.dismiss(action_id)

    def action_cursor_down(self) -> None:
        self.query_one("#cache-action-list", ListView).action_cursor_down()

    def action_cursor_up(self) -> None:
        self.query_one("#cache-action-list", ListView).action_cursor_up()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, CacheActionItem):
            self.dismiss(event.item.action_id)
