"""Collapsible bottom command output log widget."""

from __future__ import annotations

from textual.widgets import RichLog, Static


class CommandLogPanel(Static):
    """Collapsible RichLog panel for streaming uv command output."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.border_title = "Command Log (l to toggle, Esc to hide)"

    def compose(self):
        yield RichLog(id="command-rich-log", highlight=True, markup=False, wrap=True)

    @property
    def log_widget(self) -> RichLog:
        return self.query_one("#command-rich-log", RichLog)

    def write_line(self, line: str) -> None:
        self.log_widget.write(line)

    def show(self) -> None:
        self.add_class("visible")

    def hide(self) -> None:
        self.remove_class("visible")

    def toggle(self) -> bool:
        if self.has_class("visible"):
            self.hide()
            return False
        self.show()
        return True
