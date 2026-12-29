"""Manifest & Sync action modal for syncing, exporting, and locking."""

from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, ListItem, ListView, Static


class SyncActionItem(ListItem):
    """A single selectable action row inside ManifestSyncModal."""

    def __init__(
        self,
        action_id: str,
        shortcut: str,
        title: str,
        subtitle: str,
        enabled: bool = True,
    ) -> None:
        self.action_id = action_id
        self.enabled = enabled
        self.reason = subtitle
        text = Text()
        if enabled:
            text.append(f"[{shortcut}] ", style="bold cyan")
            text.append(title, style="bold white")
            text.append(f"  — {subtitle}", style="dim")
        else:
            text.append(f"[{shortcut}] ", style="dim")
            text.append(title, style="dim")
            text.append(f"  — {subtitle}", style="dim italic")
        super().__init__(Label(text))


class ManifestSyncModal(ModalScreen[str | None]):
    """Modal displaying detected project manifests and sync/export/lock actions."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close", show=False),
        Binding("q", "dismiss", "Close", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("1", "trigger('sync')", "Sync", show=False),
        Binding("2", "trigger('export')", "Export", show=False),
        Binding("3", "trigger('lock')", "Lock", show=False),
    ]

    def __init__(self, project_root: Path, has_venv: bool) -> None:
        super().__init__()
        self._project_root = project_root
        self._has_venv = has_venv
        self.has_pyproject = (project_root / "pyproject.toml").is_file()
        self.has_uv_lock = (project_root / "uv.lock").is_file()
        self.has_requirements = (project_root / "requirements.txt").is_file()
        self._actions: dict[str, SyncActionItem] = {}

    def compose(self) -> ComposeResult:
        status_line = Text()
        for idx, (label, present) in enumerate(
            (
                ("pyproject.toml", self.has_pyproject),
                ("uv.lock", self.has_uv_lock),
                ("requirements.txt", self.has_requirements),
            )
        ):
            if idx > 0:
                status_line.append("   ")
            if present:
                status_line.append(f"● {label}", style="bold green")
            else:
                status_line.append(f"○ {label}", style="dim")

        if self.has_pyproject:
            sync_enabled, sync_sub = True, "uv sync"
        elif self.has_requirements and self._has_venv:
            sync_enabled, sync_sub = True, "uv pip install -r requirements.txt"
        elif self.has_requirements:
            sync_enabled, sync_sub = False, "no valid virtual environment selected"
        else:
            sync_enabled, sync_sub = False, "no pyproject.toml or requirements.txt"

        if self.has_pyproject and self.has_uv_lock:
            export_enabled, export_sub = True, "uv export --no-hashes"
        elif self._has_venv:
            export_enabled, export_sub = True, "uv pip freeze (UTF-8, LF)"
        else:
            export_enabled, export_sub = False, "no valid virtual environment selected"

        if self.has_pyproject:
            lock_enabled, lock_sub = True, "uv lock"
        else:
            lock_enabled, lock_sub = False, "requires pyproject.toml"

        sync_item = SyncActionItem("sync", "1", "Sync environment", sync_sub, sync_enabled)
        export_item = SyncActionItem(
            "export", "2", "Export requirements.txt", export_sub, export_enabled
        )
        lock_item = SyncActionItem("lock", "3", "Update uv.lock", lock_sub, lock_enabled)
        self._actions = {
            "sync": sync_item,
            "export": export_item,
            "lock": lock_item,
        }

        with Vertical(id="sync-modal-dialog", classes="modal-dialog"):
            yield Label("Manifest & Sync", classes="modal-title")
            yield Static(status_line, id="sync-manifests")
            yield ListView(sync_item, export_item, lock_item, id="sync-action-list")
            with Horizontal(id="sync-modal-footer"):
                yield Static(
                    "[bold cyan]1-3/Enter[/]:run  "
                    "[bold cyan]j/k[/]:move  "
                    "[bold cyan]Esc[/]:close",
                    id="sync-footer-hints",
                )

    def on_mount(self) -> None:
        lv = self.query_one("#sync-action-list", ListView)
        lv.index = 0
        lv.focus()

    def _activate_item(self, item: SyncActionItem) -> None:
        if not item.enabled:
            self.notify(f"Unavailable: {item.reason}", severity="warning")
            return
        self.dismiss(item.action_id)

    def action_trigger(self, action_id: str) -> None:
        item = self._actions.get(action_id)
        if item is not None:
            self._activate_item(item)

    def action_cursor_down(self) -> None:
        self.query_one("#sync-action-list", ListView).action_cursor_down()

    def action_cursor_up(self) -> None:
        self.query_one("#sync-action-list", ListView).action_cursor_up()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, SyncActionItem):
            self._activate_item(event.item)
