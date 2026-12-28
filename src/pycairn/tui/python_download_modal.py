"""Modal for downloading a Python interpreter to the default or a custom directory."""

from __future__ import annotations

from pathlib import Path

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, Static

from pycairn.core.python_manager import validate_download_dir


class PythonDownloadModal(ModalScreen[tuple[str, Path | None, bool, bool] | None]):
    """Prompt for Python version, target download directory, and flags.

    Dismisses with `(version, target_dir, set_as_default_dir, set_default_shim)`
    or `None` when cancelled.
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    def __init__(
        self,
        initial_version: str = "",
        initial_dir: str = "",
    ) -> None:
        super().__init__()
        self._initial_version = initial_version
        self._initial_dir = initial_dir

    def compose(self) -> ComposeResult:
        with Vertical(id="python-dl-dialog", classes="modal-box"):
            yield Label("[bold]Download / Install Python[/bold]", classes="modal-title")
            yield Label("Python Version:", classes="modal-field-label")
            yield Input(
                value=self._initial_version,
                placeholder="e.g. 3.13, 3.14.0, 3.13t, pypy@3.11",
                id="py-dl-version-input",
            )
            yield Label("Download Directory (blank = uv default):", classes="modal-field-label")
            yield Input(
                value=self._initial_dir,
                placeholder="e.g. D:\\Pythons or ~/.local/share/uv/python",
                id="py-dl-dir-input",
            )
            yield Static("", id="py-dl-dir-status")
            yield Checkbox(
                "Set as global default directory for future downloads",
                value=False,
                id="py-dl-default-dir",
            )
            yield Checkbox(
                "Register global python/python3 shim (--default)",
                value=False,
                id="py-dl-default-shim",
            )
            with Horizontal(classes="modal-buttons"):
                yield Button("Enqueue Download", variant="primary", id="ok-btn")
                yield Button("Cancel", id="cancel-btn")

    def on_mount(self) -> None:
        self._update_dir_status(self._initial_dir)
        self.query_one("#py-dl-version-input", Input).focus()

    def _update_dir_status(self, raw: str) -> None:
        path, status = validate_download_dir(raw)
        lbl = self.query_one("#py-dl-dir-status", Static)
        if path is None and raw.strip():
            lbl.update(f"[bold red]{status}[/bold red]")
        elif status == "Exists":
            lbl.update(f"[green]{status}[/green]")
        elif status == "Will create directory":
            lbl.update(f"[yellow]{status}[/yellow]")
        else:
            lbl.update(f"[dim]{status}[/dim]")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "py-dl-dir-input":
            self._update_dir_status(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok-btn":
            self._submit()
        else:
            self.dismiss(None)

    def _submit(self) -> None:
        version = self.query_one("#py-dl-version-input", Input).value.strip()
        if not version:
            self.query_one("#py-dl-dir-status", Static).update(
                "[bold red]Please enter a Python version.[/bold red]"
            )
            return
        raw_dir = self.query_one("#py-dl-dir-input", Input).value.strip()
        target_dir: Path | None = None
        if raw_dir:
            target_dir, status = validate_download_dir(raw_dir)
            if target_dir is None:
                self.query_one("#py-dl-dir-status", Static).update(
                    f"[bold red]{status}[/bold red]"
                )
                return
        set_default_dir = self.query_one("#py-dl-default-dir", Checkbox).value
        set_default_shim = self.query_one("#py-dl-default-shim", Checkbox).value
        self.dismiss((version, target_dir, set_default_dir, set_default_shim))

    def action_cancel(self) -> None:
        self.dismiss(None)
