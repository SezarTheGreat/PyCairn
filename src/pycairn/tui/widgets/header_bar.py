"""Top status header bar for pycairn."""

from __future__ import annotations

from rich.text import Text
from textual.widgets import Static

from pycairn.core.env_detector import python_version_matches
from pycairn.core.models import ProjectSnapshot


class HeaderBar(Static):
    """Displays project path, active/selected environment, Python version, and watch status."""

    def update_from_snapshot(
        self,
        snapshot: ProjectSnapshot,
        watching: bool = False,
        busy: bool = False,
    ) -> None:
        text = Text()
        text.append(" PyCairn ", style="bold black on cyan")
        text.append(f" {snapshot.project_root.name} ", style="bold white")

        if snapshot.active_env:
            env = snapshot.active_env
            ver = env.python_version or "?"
            badge = "ACTIVE" if env.is_active else "TARGET"
            text.append(f"│ {badge}: ", style="dim")
            text.append(f"{env.name} ({ver})", style="bold green")
        else:
            text.append("│ NO VENV ", style="bold yellow")

        if snapshot.pinned_python_version:
            pinned = snapshot.pinned_python_version
            mismatch = snapshot.active_env is not None and not python_version_matches(
                snapshot.active_env.python_version,
                pinned,
            )
            if mismatch:
                text.append(f" │ PIN: {pinned} (mismatch)", style="bold yellow")
            else:
                text.append(f" │ PIN: {pinned}", style="bold magenta")

        if snapshot.uv_available:
            text.append(f" │ {snapshot.uv_version or 'uv'}", style="cyan")
        else:
            text.append(" │ uv: missing", style="bold red")

        if snapshot.scan_errors:
            text.append(f" │ {len(snapshot.scan_errors)} AST err", style="yellow")

        if busy:
            text.append(" │ [scanning...]", style="bold magenta")
        elif watching:
            text.append(" │ ● LIVE", style="bold green")

        self.update(text)
