"""Toggleable download queue drawer modal and Textual task messages."""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import DataTable, Label, Static

from pyvessy.core.download_manager import DownloadManager, DownloadTask, TaskMode, TaskStatus


class TaskUpdated(Message):
    """Posted whenever a DownloadTask changes state or progress."""

    def __init__(self, task: DownloadTask) -> None:
        self.task = task
        super().__init__()


class TaskFinished(Message):
    """Posted when a DownloadTask reaches DONE, FAILED, or CANCELLED."""

    def __init__(self, task: DownloadTask) -> None:
        self.task = task
        super().__init__()


def _format_mb(num_bytes: int | float) -> str:
    return f"{num_bytes / (1024 * 1024):.1f}"


def _format_eta(remaining_bytes: int, speed_bps: float) -> str:
    if speed_bps <= 0 or remaining_bytes <= 0:
        return ""
    secs = int(remaining_bytes / speed_bps)
    if secs < 60:
        return f"{secs}s"
    return f"{secs // 60}m {secs % 60}s"


def _format_progress(task: DownloadTask) -> str:
    if task.mode == TaskMode.DOWNLOAD_WHEEL:
        if task.status == TaskStatus.DONE and task.output_path is not None:
            return f"✓ {task.output_path.name}"
        if task.status == TaskStatus.RUNNING:
            speed_str = f"{_format_mb(task.speed_bps)} MB/s" if task.speed_bps > 0 else ""
            if task.total_bytes > 0:
                pct = min(100, int((task.bytes_downloaded / task.total_bytes) * 100))
                filled = pct // 10
                bar = "█" * filled + "░" * (10 - filled)
                size_str = f"{_format_mb(task.bytes_downloaded)}/{_format_mb(task.total_bytes)} MB"
                eta_str = _format_eta(task.total_bytes - task.bytes_downloaded, task.speed_bps)
                parts = [f"{bar} {pct}%", size_str]
                if speed_str:
                    parts.append(speed_str)
                if eta_str:
                    parts.append(eta_str)
                return "  ".join(parts)
            dl_str = f"{_format_mb(task.bytes_downloaded)} MB"
            return f"{dl_str}  {speed_str}".strip()

    if task.total_bytes > 0:
        pct = min(100, int((task.bytes_downloaded / task.total_bytes) * 100))
        filled = pct // 10
        bar = "█" * filled + "░" * (10 - filled)
        return f"{bar} {pct}%"
    if task.status == TaskStatus.RUNNING:
        return "running..."
    if task.status == TaskStatus.DONE:
        return "done"
    if task.status == TaskStatus.QUEUED:
        return "waiting"
    return "-"


class QueueDrawer(ModalScreen[None]):
    """Modal table displaying background package install/download tasks."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close", show=False),
        Binding("Q", "dismiss", "Close", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("x", "cancel_selected", "Cancel", show=False),
        Binding("r", "retry_selected", "Retry", show=False),
        Binding("c", "clear_completed", "Clear Completed", show=False),
    ]

    def __init__(self, manager: DownloadManager) -> None:
        super().__init__()
        self._manager = manager
        self._visible_tasks: list[DownloadTask] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="queue-drawer-dialog", classes="modal-dialog"):
            yield Label("Download Queue", classes="modal-title")
            yield Static("", id="queue-status")
            yield DataTable(id="queue-table", cursor_type="row")
            with Horizontal(id="queue-drawer-footer"):
                yield Static(
                    "[bold cyan]x[/]:cancel  "
                    "[bold cyan]r[/]:retry  "
                    "[bold cyan]c[/]:clear completed  "
                    "[bold cyan]j/k[/]:move  "
                    "[bold cyan]Esc/Q[/]:close",
                    id="queue-footer-hints",
                )

    def on_mount(self) -> None:
        table = self.table
        table.add_columns("Package", "Mode", "Status", "Progress", "Error")
        table.focus()
        self.refresh_tasks()

    @property
    def table(self) -> DataTable:
        return self.query_one("#queue-table", DataTable)

    @property
    def status_label(self) -> Static:
        return self.query_one("#queue-status", Static)

    def refresh_tasks(self, tasks: list[DownloadTask] | None = None) -> None:
        task_list = self._manager.list_tasks() if tasks is None else tasks
        prev_row = self.table.cursor_row
        self._visible_tasks = list(task_list)

        running = sum(1 for t in task_list if t.status == TaskStatus.RUNNING)
        queued = sum(1 for t in task_list if t.status == TaskStatus.QUEUED)
        if not task_list:
            self.status_label.update("[dim]Queue is empty. Press s in [3] Dependencies to add packages.[/]")
        else:
            self.status_label.update(
                f"[dim]{len(task_list)} task(s) • {running} running • {queued} queued[/]"
            )

        status_styles = {
            TaskStatus.QUEUED: "dim",
            TaskStatus.RUNNING: "bold cyan",
            TaskStatus.DONE: "bold green",
            TaskStatus.FAILED: "bold red",
            TaskStatus.CANCELLED: "bold yellow",
        }

        self.table.clear()
        for task in self._visible_tasks:
            self.table.add_row(
                task.spec,
                task.mode.value,
                Text(task.status.value, style=status_styles[task.status]),
                _format_progress(task),
                task.error or "",
            )

        if self._visible_tasks:
            self.table.move_cursor(row=min(prev_row, len(self._visible_tasks) - 1))

    def _get_selected_task(self) -> DownloadTask | None:
        idx = self.table.cursor_row
        if 0 <= idx < len(self._visible_tasks):
            return self._visible_tasks[idx]
        return None

    def action_cursor_down(self) -> None:
        self.table.action_cursor_down()

    def action_cursor_up(self) -> None:
        self.table.action_cursor_up()

    def action_cancel_selected(self) -> None:
        task = self._get_selected_task()
        if task and self._manager.cancel(task.id):
            self.refresh_tasks()

    def action_retry_selected(self) -> None:
        task = self._get_selected_task()
        if task and self._manager.retry(task.id):
            self.refresh_tasks()

    def action_clear_completed(self) -> None:
        removed = self._manager.clear_completed()
        if removed:
            self.refresh_tasks()
