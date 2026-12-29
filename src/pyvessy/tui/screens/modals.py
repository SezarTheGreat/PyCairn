"""Modal dialogs for pyvessy management actions and help."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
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

    _SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
        (
            "Global Navigation",
            (
                ("0", "Toggle [0] PyVessy intro banner"),
                ("Tab / Shift+Tab", "Cycle panels"),
                ("[ / ]", "Previous / next tab (global)"),
                ("1 / 2 / 3", "Jump to Context / Runtime / Packages"),
                ("j / k or ↑ / ↓", "Move cursor"),
                ("r", "Refresh project snapshot"),
                ("l", "Toggle command log"),
                ("Q", "Toggle Download Queue drawer"),
                ("q", "Quit"),
            ),
        ),
        (
            "[1] Environments",
            (
                ("Enter", "Inspect selected environment"),
                ("n", "Create new virtual environment (uv venv)"),
                ("d", "Delete selected virtual environment"),
                ("a", "Open activated subshell"),
                ("c", "Copy activation command"),
                ("C", "Inspect & prune/clean uv package cache"),
            ),
        ),
        (
            "[2] Python Versions",
            (
                ("i", "Install highlighted Python version (uv python install)"),
                ("P", "Pin highlighted Python version (.python-version)"),
                ("p", "Toggle showing downloadable Python versions"),
            ),
        ),
        (
            "[3] Dependencies",
            (
                ("Enter", "Open version picker for highlighted package"),
                ("/", "Filter dependencies"),
                ("A", "Audit installed packages for vulnerabilities (OSV.dev)"),
                ("t", "Show dependency tree (Required By / Depends On)"),
                ("e", "Open Manifest & Sync modal (sync, export, lock)"),
                ("d", "Declare UNDECLARED package in manifest"),
                ("I", "Toggle ignore for UNUSED / IGNORED package in .pyvessy.toml"),
                ("i", "Install highlighted (or custom) package"),
                ("u", "Upgrade highlighted package"),
                ("x", "Uninstall highlighted package"),
                ("s", "Search PyPI package browser (a/i/w inside)"),
                ("S", "Install all MISSING packages"),
            ),
        ),
    )

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog"):
            yield Label("pyvessy Keybindings", classes="modal-title")
            with VerticalScroll():
                for section_title, bindings in self._SECTIONS:
                    yield Static(section_title, classes="help-section")
                    with Grid(classes="help-grid"):
                        for key, desc in bindings:
                            yield Static(key, classes="help-key")
                            yield Static(desc, classes="help-desc")
            with Horizontal(classes="modal-buttons"):
                yield Button("Close", variant="primary", id="close-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)
