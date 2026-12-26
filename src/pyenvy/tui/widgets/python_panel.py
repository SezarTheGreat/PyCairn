"""Panel 2: Python Versions list with Vim navigation."""

from __future__ import annotations

from rich.text import Text
from textual.binding import Binding
from textual.widgets import Label, ListItem, ListView, Static

from pyenvy.core.models import PythonVersionInfo


class PythonVersionItem(ListItem):
    """A single Python interpreter version row."""

    def __init__(self, pv: PythonVersionInfo) -> None:
        self.version_info = pv
        text = Text()
        if pv.installed:
            text.append("● ", style="bold green")
        else:
            text.append("○ ", style="dim")
        text.append(pv.version, style="bold white" if pv.installed else "dim")
        text.append(f" ({pv.implementation})", style="dim")
        if pv.managed_by_uv:
            text.append(" [uv] [installed]", style="cyan")
        elif pv.installed:
            text.append(" [installed]", style="green")
        else:
            text.append(" [downloadable]", style="dim yellow")
        super().__init__(Label(text))


class PythonPanel(Static):
    """Left-bottom panel displaying installed/available Python versions."""

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.border_title = "[2] Python Versions"
        self._versions: list[PythonVersionInfo] = []

    def compose(self):
        yield ListView(id="python-list")

    @property
    def list_view(self) -> ListView:
        return self.query_one("#python-list", ListView)

    def focus_panel(self) -> None:
        self.list_view.focus()

    def get_highlighted_version(self) -> PythonVersionInfo | None:
        idx = self.list_view.index
        if idx is not None and 0 <= idx < len(self._versions):
            return self._versions[idx]
        return None

    def update_versions(self, versions: list[PythonVersionInfo]) -> None:
        prev_idx = self.list_view.index or 0
        self._versions = versions
        lv = self.list_view
        lv.clear()
        for pv in versions:
            lv.append(PythonVersionItem(pv))
        if versions:
            lv.index = min(prev_idx, len(versions) - 1)

    def action_cursor_down(self) -> None:
        self.list_view.action_cursor_down()

    def action_cursor_up(self) -> None:
        self.list_view.action_cursor_up()
