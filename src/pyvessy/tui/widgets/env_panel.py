"""Panel 1: [1] Context with Environments | Manifests | Cache underline tabs."""

from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual import work
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.message import Message
from textual.widgets import Label, ListItem, ListView, Static, TabbedContent, TabPane

from pyvessy.core.env_detector import format_size
from pyvessy.core.env_manager import get_uv_cache_info
from pyvessy.core.models import EnvInfo, EnvKind, ProjectSnapshot

_TAB_ORDER = ("tab-envs", "tab-manifests", "tab-cache")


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


class CacheTabActionItem(ListItem):
    """A selectable uv cache maintenance action."""

    def __init__(self, action_id: str, shortcut: str, title: str, subtitle: str) -> None:
        self.action_id = action_id
        text = Text()
        text.append(f"[{shortcut}] ", style="bold cyan")
        text.append(title, style="bold white")
        text.append(f" — {subtitle}", style="dim")
        super().__init__(Label(text))


class CacheListView(ListView):
    """ListView for Cache tab actions so 1/2 don't shadow global panel navigation."""

    BINDINGS = [
        Binding("1", "trigger_cache('prune')", "Prune", show=False),
        Binding("2", "trigger_cache('clean')", "Clean", show=False),
    ]

    def action_trigger_cache(self, action: str) -> None:
        self.post_message(EnvPanel.CacheActionRequested(action))


class EnvPanel(Static):
    """Left-top [1] Context panel with Environments, Manifests, and Cache tabs."""

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
    ]

    class EnvSelected(Message):
        """Emitted when the user presses Enter on an environment."""

        def __init__(self, env_path: Path) -> None:
            self.env_path = env_path
            super().__init__()

    class CacheActionRequested(Message):
        """Emitted when the user triggers prune/clean from the Cache tab."""

        def __init__(self, action: str) -> None:
            self.action = action
            super().__init__()

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.border_title = "[1] Context"
        self._envs: list[EnvInfo] = []
        self._cache_loaded: bool = False

    def compose(self):
        with TabbedContent(initial="tab-envs", id="context-tabs"):
            with TabPane("Environments", id="tab-envs"):
                yield ListView(id="env-list")
            with TabPane("Manifests", id="tab-manifests"):
                with VerticalScroll(id="manifest-scroll"):
                    yield Static("[dim]Waiting for snapshot...[/]", id="manifest-list")
            with TabPane("Cache", id="tab-cache"):
                yield Static("Open tab to inspect uv cache...", id="cache-tab-info")
                yield CacheListView(
                    CacheTabActionItem("prune", "1", "Prune unused", "uv cache prune (safe)"),
                    CacheTabActionItem("clean", "2", "Clean entire", "uv cache clean"),
                    id="cache-tab-list",
                )

    @property
    def tabs(self) -> TabbedContent:
        return self.query_one("#context-tabs", TabbedContent)

    @property
    def active_tab_id(self) -> str:
        return self.tabs.active

    @property
    def list_view(self) -> ListView:
        return self.query_one("#env-list", ListView)

    @property
    def cache_list_view(self) -> ListView:
        return self.query_one("#cache-tab-list", ListView)

    @property
    def is_cache_tab_active(self) -> bool:
        return self.tabs.active == "tab-cache"

    def focus_panel(self) -> None:
        if self.is_cache_tab_active:
            self.cache_list_view.focus()
        elif self.tabs.active == "tab-envs":
            self.list_view.focus()
        else:
            self.tabs.focus()

    def show_envs_tab(self) -> None:
        self.tabs.active = "tab-envs"
        self.list_view.focus()

    def show_manifests_tab(self) -> None:
        self.tabs.active = "tab-manifests"
        self.tabs.focus()

    def show_cache_tab(self) -> None:
        self.tabs.active = "tab-cache"
        self._cache_loaded = True
        self._load_cache_info()
        self.cache_list_view.focus()

    def cycle_tab(self, direction: int = 1) -> None:
        cur = self.tabs.active or "tab-envs"
        idx = _TAB_ORDER.index(cur) if cur in _TAB_ORDER else 0
        nxt = _TAB_ORDER[(idx + direction) % len(_TAB_ORDER)]
        if nxt == "tab-envs":
            self.show_envs_tab()
        elif nxt == "tab-manifests":
            self.show_manifests_tab()
        else:
            self.show_cache_tab()

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if event.pane.id == "tab-cache" and not self._cache_loaded:
            self._cache_loaded = True
            self._load_cache_info()

    @work(exclusive=True, group="context_cache_info")
    async def _load_cache_info(self) -> None:
        info = self.query_one("#cache-tab-info", Static)
        info.update("[dim]Calculating uv cache size...[/]")
        cache_dir, size_bytes = await get_uv_cache_info()
        if cache_dir is None:
            info.update("[bold red]uv cache unavailable (is uv installed?).[/]")
            return
        size_txt = format_size(size_bytes) if size_bytes is not None else "unknown"
        info.update(f"[bold]Path:[/] {cache_dir}\n[bold]Size:[/] [cyan]{size_txt}[/]")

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

    def update_manifests(self, snapshot: ProjectSnapshot) -> None:
        root = snapshot.project_root
        files = (
            ("pyproject.toml", None),
            ("requirements.txt", None),
            ("uv.lock", None),
            (".pyvessy.toml", snapshot.config_warning),
            (
                ".python-version",
                f"pin: {snapshot.pinned_python_version}" if snapshot.pinned_python_version else None,
            ),
        )
        out = Text()
        for idx, (name, extra) in enumerate(files):
            if idx > 0:
                out.append("\n")
            path = root / name
            if path.is_file():
                out.append("● ", style="bold green")
                out.append(name, style="bold white")
                try:
                    out.append(f"  {format_size(path.stat().st_size)}", style="dim")
                except OSError:
                    pass
                if extra:
                    out.append(f"  ({extra})", style="yellow" if name == ".pyvessy.toml" else "cyan")
            else:
                out.append("○ ", style="dim")
                out.append(name, style="dim")
                out.append("  missing", style="dim italic")
        self.query_one("#manifest-list", Static).update(out)

    def action_cursor_down(self) -> None:
        if self.is_cache_tab_active:
            self.cache_list_view.action_cursor_down()
        else:
            self.list_view.action_cursor_down()

    def action_cursor_up(self) -> None:
        if self.is_cache_tab_active:
            self.cache_list_view.action_cursor_up()
        else:
            self.list_view.action_cursor_up()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, EnvItem):
            self.post_message(self.EnvSelected(event.item.env_info.path))
        elif isinstance(event.item, CacheTabActionItem):
            self.post_message(self.CacheActionRequested(event.item.action_id))
