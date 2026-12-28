"""Modal displaying a color-coded dry-run diff preview before mutations."""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static

from pycairn.core.env_manager import DryRunDiff


class DiffPreviewModal(ModalScreen[bool]):
    """Confirm or cancel a mutating operation after reviewing dry-run changes."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("n", "cancel", "Cancel", show=False),
        Binding("y", "confirm", "Confirm", show=False),
        Binding("enter", "confirm", "Confirm", show=False),
    ]

    def __init__(self, title: str, action_label: str, diff: DryRunDiff) -> None:
        super().__init__()
        self._title = title
        self._action_label = action_label
        self._diff = diff

    def compose(self) -> ComposeResult:
        with Vertical(id="diff-preview-dialog", classes="modal-box"):
            yield Label(f"[bold]{self._title}[/bold]", classes="modal-title")
            yield Static(self._action_label, id="diff-preview-subtitle")
            with VerticalScroll(id="diff-preview-scroll"):
                yield Static(self._render_diff(), id="diff-preview-body")
            with Horizontal(classes="modal-buttons"):
                yield Button("Confirm (y/Enter)", variant="primary", id="ok-btn")
                yield Button("Cancel (n/Esc)", id="cancel-btn")

    def _render_diff(self) -> Text:
        out = Text()
        diff = self._diff
        if diff.is_empty:
            if diff.fallback_targets:
                out.append("No detailed dry-run diff available. Target(s):\n", style="dim")
                for target in diff.fallback_targets:
                    out.append(f"  • {target}\n", style="cyan")
            else:
                out.append("No changes detected.\n", style="dim green")
            return out

        for pkg, old_ver, new_ver in diff.upgraded:
            out.append(f"~ {pkg}  {old_ver} → {new_ver}\n", style="bold yellow")
        for spec in diff.added:
            out.append(f"+ {spec}\n", style="bold green")
        for spec in diff.removed:
            out.append(f"- {spec}\n", style="bold red")
        return out

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "ok-btn")

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)
