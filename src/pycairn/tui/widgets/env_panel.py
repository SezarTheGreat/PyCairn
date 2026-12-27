"""Panel 1: Virtual Environments list with Vim navigation."""

from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual.binding import Binding
from textual.message import Message
from textual.widgets import Label, ListItem, ListView, Static

from pycairn.core.env_detector import format_size
from pycairn.core.models import EnvInfo, EnvKind


class EnvItem(ListItem):
    """A single virtual environment row."""

    def __init__(self, env: EnvInfo, is_selected_target: bool) -> None:
        self.env_info = env
        kind_styles = {
            EnvKind.UV: "cyan",
            EnvKind.CONDA: "green",
            EnvKind.POETRY: "magenta",
            EnvKind.VENV: "dim",
            EnvKind.SYSTEM: "dim yellow",
        }
        label_text = Text()
        if is_selected_target:
            label_text.append("▶ ", style="bold cyan")
        elif env.is_active:
            label_text.append("* ", style="bold green")
        else:
            label_text.append("  ")

        label_text.append(env.name, style="bold white" if is_selected_target else "white")
        ver = env.python_version or "?"
        label_text.append(f" ({ver})", style="cyan")
        label_text.append(f" [{env.kind.value}]", style=kind_styles.get(env.kind, "dim"))
        if env.size_bytes is not None:
            label_text.append(f" • {format_size(env.size_bytes)}", style="dim")
        if env.is_broken:
            label_text.append(" BROKEN", style="bold red")
        super().__init__(Label(label_text))


class EnvPanel(Static):
    """Left-top panel displaying discovered Python environments."""

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
    ]

    class EnvSelected(Message):
        """Emitted when the user presses Enter on an environment."""

        def __init__(self, env_path: Path) -> None:
            self.env_path = env_path
            super().__init__()

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.border_title = "[1] Environments"
        self._envs: list[EnvInfo] = []

    def compose(self):
        yield ListView(id="env-list")

    @property
    def list_view(self) -> ListView:
        return self.query_one("#env-list", ListView)

    def focus_panel(self) -> None:
        self.list_view.focus()

    def get_highlighted_env(self) -> EnvInfo | None:
        idx = self.list_view.index
        if idx is not None and 0 <= idx < len(self._envs):
            return self._envs[idx]
        return None

    def update_envs(self, envs: list[EnvInfo], selected_env: EnvInfo | None) -> None:
        prev_idx = self.list_view.index or 0
        self._envs = envs
        lv = self.list_view
        lv.clear()
        for env in envs:
            is_target = selected_env is not None and env.path == selected_env.path
            lv.append(EnvItem(env, is_selected_target=is_target))
        if envs:
            lv.index = min(prev_idx, len(envs) - 1)

    def action_cursor_down(self) -> None:
        self.list_view.action_cursor_down()

    def action_cursor_up(self) -> None:
        self.list_view.action_cursor_up()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, EnvItem):
            self.post_message(self.EnvSelected(event.item.env_info.path))
