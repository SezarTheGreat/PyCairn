"""Panel 2: [2] Runtime with Python Versions | Project underline tabs."""

from __future__ import annotations

import tomllib

from rich.text import Text
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Label, ListItem, ListView, Static, TabbedContent, TabPane

from pyvessy.core.env_detector import python_version_matches
from pyvessy.core.models import ProjectSnapshot, PythonVersionInfo

_TAB_ORDER = ("tab-py-versions", "tab-project")


class PythonVersionItem(ListItem):
    """A single Python interpreter version row."""

    def __init__(
        self,
        pv: PythonVersionInfo,
        in_current_env: bool = False,
        is_pinned: bool = False,
    ) -> None:
        self.version_info = pv
        self.in_current_env = in_current_env
        self.is_pinned = is_pinned
        text = Text()
        if pv.installed:
            text.append("● ", style="bold green")
        else:
            text.append("○ ", style="dim")
        text.append(pv.version, style="bold white" if pv.installed else "dim")
        if pv.implementation and pv.implementation.lower() != "cpython":
            text.append(f" ({pv.implementation})", style="dim")
        if pv.managed_by_uv:
            text.append(" [uv] [installed]", style="cyan")
        elif pv.installed:
            text.append(" [installed]", style="green")
        else:
            text.append(" [available]", style="dim yellow")
        if pv.is_global_default:
            text.append(" [global]", style="bold magenta")
        if is_pinned:
            text.append(" [pinned]", style="bold yellow")
        if in_current_env:
            text.append(" [using in current env]", style="bold cyan")
        if pv.is_custom_dir and pv.install_dir is not None:
            text.append(f" [custom: {pv.install_dir.name}]", style="dim cyan")
        super().__init__(Label(text))


class PythonVersionsList(ListView):
    """ListView for Python Versions tab; owns G/U/x so they don't shadow other panels."""

    BINDINGS = [
        Binding("G", "global_pin", "Global Pin", show=False),
        Binding("U", "upgrade_py", "Upgrade Python", show=False),
        Binding("x", "uninstall_py", "Uninstall Python", show=False),
    ]

    def _call_app(self, method: str) -> None:
        fn = getattr(self.app, method, None)
        if callable(fn):
            fn()

    def action_global_pin(self) -> None:
        self._call_app("action_global_pin_python")

    def action_upgrade_py(self) -> None:
        self._call_app("action_upgrade_selected_python")

    def action_uninstall_py(self) -> None:
        self._call_app("action_uninstall_selected_python")


class PythonPanel(Static):
    """Left-bottom [2] Runtime panel with Python Versions and Project tabs."""

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.border_title = "[2] Runtime"
        self._versions: list[PythonVersionInfo] = []

    def compose(self):
        with TabbedContent(initial="tab-py-versions", id="runtime-tabs"):
            with TabPane("Python Versions", id="tab-py-versions"):
                yield PythonVersionsList(id="python-list")
            with TabPane("Project", id="tab-project"):
                with VerticalScroll(id="project-scroll"):
                    yield Static("[dim]Waiting for snapshot...[/]", id="project-summary")

    @property
    def tabs(self) -> TabbedContent:
        return self.query_one("#runtime-tabs", TabbedContent)

    @property
    def active_tab_id(self) -> str:
        return self.tabs.active

    @property
    def list_view(self) -> ListView:
        return self.query_one("#python-list", ListView)

    def focus_panel(self) -> None:
        if self.tabs.active == "tab-py-versions":
            self.list_view.focus()
        else:
            self.tabs.focus()

    def show_versions_tab(self) -> None:
        self.tabs.active = "tab-py-versions"
        self.list_view.focus()

    def show_project_tab(self) -> None:
        self.tabs.active = "tab-project"
        self.tabs.focus()

    def cycle_tab(self, direction: int = 1) -> None:
        cur = self.tabs.active or "tab-py-versions"
        idx = _TAB_ORDER.index(cur) if cur in _TAB_ORDER else 0
        nxt = _TAB_ORDER[(idx + direction) % len(_TAB_ORDER)]
        if nxt == "tab-py-versions":
            self.show_versions_tab()
        else:
            self.show_project_tab()

    def get_highlighted_version(self) -> PythonVersionInfo | None:
        idx = self.list_view.index
        if idx is not None and 0 <= idx < len(self._versions):
            return self._versions[idx]
        return None

    def update_versions(
        self,
        versions: list[PythonVersionInfo],
        active_python_version: str | None = None,
        pinned_python_version: str | None = None,
    ) -> None:
        prev_idx = self.list_view.index or 0
        self._versions = versions
        lv = self.list_view
        lv.clear()
        for pv in versions:
            in_current = (
                pv.installed
                and active_python_version is not None
                and pv.version == active_python_version
            )
            is_pinned = python_version_matches(pv.version, pinned_python_version)
            lv.append(
                PythonVersionItem(
                    pv,
                    in_current_env=in_current,
                    is_pinned=is_pinned,
                )
            )
        if versions:
            lv.index = min(prev_idx, len(versions) - 1)

    def update_project_summary(self, snapshot: ProjectSnapshot) -> None:
        req_py = "-"
        pyproject = snapshot.project_root / "pyproject.toml"
        if pyproject.is_file():
            try:
                data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
                val = data.get("project", {}).get("requires-python")
                if isinstance(val, str) and val.strip():
                    req_py = val.strip()
            except (OSError, tomllib.TOMLDecodeError):
                req_py = "(invalid pyproject.toml)"

        out = Text()
        out.append("Root:            ", style="bold")
        out.append(f"{snapshot.project_root}\n", style="dim")

        out.append("Requires Python: ", style="bold")
        out.append(f"{req_py}\n", style="cyan")

        out.append(".python-version: ", style="bold")
        if snapshot.pinned_python_version:
            pin = snapshot.pinned_python_version
            mismatch = snapshot.active_env is not None and not python_version_matches(
                snapshot.active_env.python_version,
                pin,
            )
            if mismatch:
                out.append(f"{pin} (mismatch)\n", style="bold yellow")
            else:
                out.append(f"{pin}\n", style="bold magenta")
        else:
            out.append("not pinned\n", style="dim")

        out.append("uv:              ", style="bold")
        if snapshot.uv_available:
            out.append(f"{snapshot.uv_version or 'uv'}\n", style="green")
        else:
            out.append("not installed\n", style="bold red")

        out.append("Active Env:      ", style="bold")
        if snapshot.active_env:
            e = snapshot.active_env
            out.append(f"{e.name} ({e.python_version or '?'}) [{e.kind.value}]\n", style="green")
        else:
            out.append("none\n", style="yellow")

        out.append("Outdated Check:  ", style="bold")
        out.append(
            "enabled\n" if snapshot.check_outdated else "disabled\n",
            style="cyan" if snapshot.check_outdated else "dim",
        )
        self.query_one("#project-summary", Static).update(out)

    def action_cursor_down(self) -> None:
        self.list_view.action_cursor_down()

    def action_cursor_up(self) -> None:
        self.list_view.action_cursor_up()
