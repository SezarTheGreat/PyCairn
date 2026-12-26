"""Modal dialogs for pyenvy management actions and help."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static


class InputModal(ModalScreen[str | None]):
    """Generic single-input modal dialog."""

    def __init__(
        self,
        title: str,
        prompt: str,
        placeholder: str = "",
        initial_value: str = "",
        confirm_label: str = "Confirm",
    ) -> None:
        super().__init__()
        self._title = title
        self._prompt = prompt
        self._placeholder = placeholder
        self._initial_value = initial_value
        self._confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog"):
            yield Label(self._title, classes="modal-title")
            yield Label(self._prompt)
            yield Input(
                value=self._initial_value,
                placeholder=self._placeholder,
                id="modal-input",
            )
            with Horizontal(classes="modal-buttons"):
                yield Button("Cancel", variant="default", id="cancel-btn")
                yield Button(self._confirm_label, variant="primary", id="ok-btn")

    def on_mount(self) -> None:
        self.query_one("#modal-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        val = event.value.strip()
        self.dismiss(val if val else None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok-btn":
            val = self.query_one("#modal-input", Input).value.strip()
            self.dismiss(val if val else None)
        else:
            self.dismiss(None)


class CreateVenvModal(ModalScreen[tuple[str, str] | None]):
    """Modal for creating a new virtual environment (name + optional Python version)."""

    def __init__(self, default_python: str = "") -> None:
        super().__init__()
        self._default_python = default_python

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog"):
            yield Label("Create Virtual Environment", classes="modal-title")
            yield Label("Directory name:")
            yield Input(value=".venv", placeholder=".venv", id="venv-name-input")
            yield Label("Python version (optional, e.g. 3.12):")
            yield Input(
                value=self._default_python,
                placeholder="3.12 (leave blank for default)",
                id="venv-py-input",
            )
            with Horizontal(classes="modal-buttons"):
                yield Button("Cancel", variant="default", id="cancel-btn")
                yield Button("Create", variant="primary", id="ok-btn")

    def on_mount(self) -> None:
        self.query_one("#venv-name-input", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok-btn":
            name = self.query_one("#venv-name-input", Input).value.strip() or ".venv"
            py = self.query_one("#venv-py-input", Input).value.strip()
            self.dismiss((name, py))
        else:
            self.dismiss(None)


class ConfirmModal(ModalScreen[bool]):
    """Confirmation dialog for destructive actions."""

    def __init__(self, title: str, message: str, confirm_label: str = "Delete") -> None:
        super().__init__()
        self._title = title
        self._message = message
        self._confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog"):
            yield Label(self._title, classes="modal-title")
            yield Static(self._message)
            with Horizontal(classes="modal-buttons"):
                yield Button("Cancel", variant="default", id="cancel-btn")
                yield Button(self._confirm_label, variant="error", id="ok-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "ok-btn")


class HelpModal(ModalScreen[None]):
    """Keybinding reference modal."""

    BINDINGS = [("escape", "dismiss", "Close"), ("q", "dismiss", "Close"), ("?", "dismiss", "Close")]

    def compose(self) -> ComposeResult:
        help_text = (
            "[bold cyan]Global Navigation[/]\n"
            "  Tab / Shift+Tab  Cycle panels\n"
            "  1 / 2 / 3        Jump to Environments / Python / Dependencies\n"
            "  j / k or ↑ / ↓   Move cursor\n"
            "  r                Refresh project snapshot\n"
            "  l                Toggle command log\n"
            "  q                Quit\n\n"
            "[bold cyan][1] Environments[/]\n"
            "  Enter            Inspect selected environment\n"
            "  n                Create new virtual environment (uv venv)\n"
            "  d                Delete selected virtual environment\n"
            "  a                Open activated subshell\n"
            "  c                Copy activation command\n\n"
            "[bold cyan][2] Python Versions[/]\n"
            "  i                Install highlighted Python version (uv python install)\n"
            "  p                Toggle showing downloadable Python versions\n\n"
            "[bold cyan][3] Dependencies[/]\n"
            "  /                Filter dependencies\n"
            "  i                Install highlighted (or custom) package\n"
            "  u                Upgrade highlighted package\n"
            "  x                Uninstall highlighted package\n"
            "  s                Install all MISSING packages\n"
        )
        with Vertical(classes="modal-dialog"):
            yield Label("pyenvy Keybindings", classes="modal-title")
            yield Static(help_text)
            with Horizontal(classes="modal-buttons"):
                yield Button("Close", variant="primary", id="close-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)
