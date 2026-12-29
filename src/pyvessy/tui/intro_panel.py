"""Toggleable [0] PyVessy introductory panel sharing the Command Log slot."""

from __future__ import annotations

from rich.text import Text
from textual.containers import VerticalScroll
from textual.widgets import Static

PYVESSY_ASCII_ART = (
    "\033[0;93;46m▓▀■\033[0;96;46m \033[0;36m▀███▄\033[0;37m \033[0;93m█\033[0;93;46m▀■\033[0;96;46m \033[0;37m \033[0;36m████\033[0;37m \033[0;93m█\033[0;93;46m▀■\033[0;96;46m \033[0;37m \033[0;36m████\033[0;37m \033[0;93;46m▓▀■\033[0;96;46m \033[0;36m▀███▄\033[0;37m \033[0;93m█\033[0;93;46m▀■\033[0;96;46m \033[0;36m▀████\033[0;37m \033[0;93m█\033[0;93;46m▀■\033[0;96;46m \033[0;36m▀████\033[0;37m \033[0;93m█\033[0;93;46m▀■\033[0;96;46m \033[0;37m \033[0;36m████\033[0m\n"
    "\033[0;93;46m▒\033[0;36m███\033[0;37m \033[0;36m█\033[0;93;46m░\033[0;36m██\033[0;37m \033[0;93;46m▒\033[0;36m███\033[0;37m \033[0;93;46m░\033[0;36m███\033[0;37m \033[0;93;46m▒\033[0;36m███\033[0;37m \033[0;93;46m░\033[0;36m███\033[0;37m \033[0;93;46m▒\033[0;36m███\033[0;37m \033[0;36m████\033[0;37m \033[0;93;46m▒\033[0;36m███\033[0;37m \033[0;93;46m░\033[0;36m███\033[0;37m \033[0;93;46m▒\033[0;36m███\033[0;37m \033[0;93;46m░\033[0;36m███\033[0;37m \033[0;93;46m▒\033[0;36m███\033[0;37m \033[0;93;46m░\033[0;36m███\033[0m\n"
    "\033[0;93;46m░\033[0;36m██\033[0;93;46m░\033[0;37m \033[0;36m███▀\033[0;37m \033[0;36m▀██\033[0;93;46m░\033[0;37m \033[0;36m████\033[0;37m \033[0;93;46m░\033[0;36m██\033[0;93;46m░\033[0;37m \033[0;36m████\033[0;37m \033[0;93;46m░\033[0;36m██\033[0;93;46m░\033[0;37m \033[0;36m▄\033[0;37m \033[0;36m▀▓\033[0;37m \033[0;36m███\033[0;93;46m░\033[0;36m▄▄▄▄▄\033[0;37m \033[0;36m███\033[0;93;46m░\033[0;36m▄▄▄▄▄\033[0;37m \033[0;36m▀██\033[0;93;46m░\033[0;37m \033[0;36m████\033[0m\n"
    "\033[0;36m█▓▀▀▀▀▀\033[0;37m       \033[0;36m▀▀██▓\033[0;37m \033[0;36m█▓▀▀\033[0;37m \033[0;36m▀██▓\033[0;37m \033[0;36m█▓▀▀▀▓\033[0;37m         \033[0;36m▀██▓\033[0;37m      \033[0;36m▀██▓\033[0;37m     \033[0;36m▀▀██▓\033[0m\n"
    "\033[0;36m▀\033[0;90m▄\033[0;90;43m█░\033[0;37m       \033[0;90m▄▄\033[0;90;43m░\033[0;37m \033[0;90m█▄\033[0;36m▀█\033[0;37m \033[0;36m▀\033[0;90m▄\033[0;90;43m█░\033[0;37m \033[0;90m█▄\033[0;36m▀█\033[0;37m \033[0;36m▀\033[0;90m▄\033[0;90;43m█░\033[0;37m   \033[0;90m▄▄\033[0;37m \033[0;90m▀▄\033[0;90;43m█░\033[0;37m \033[0;90m█▄\033[0;36m▀█\033[0;37m \033[0;90m▀▄\033[0;90;43m█░\033[0;37m \033[0;90m█▄\033[0;36m▀█\033[0;37m  \033[0;90m▄▄\033[0;90;43m░\033[0;37m \033[0;90m█▄\033[0;36m▀█\033[0m\n"
    "\033[0;90m███\033[0;90;43m▒\033[0;37m      \033[0;90m███\033[0;90;43m▒\033[0;37m \033[0;90m▓██▄\033[0;37m \033[0;90m███\033[0;90;43m▒\033[0;37m \033[0;90m▓██▄\033[0;37m \033[0;90m███\033[0;90;43m▒\033[0;37m \033[0;90m█▓██\033[0;37m \033[0;90m███\033[0;90;43m▒\033[0;37m \033[0;90m▓██▄\033[0;37m \033[0;90m███\033[0;90;43m▒\033[0;37m \033[0;90m▓██▄\033[0;37m \033[0;90m███\033[0;90;43m▒\033[0;37m \033[0;90m▓██▄\033[0m\n"
    "\033[0;90m███\033[0;90;43m▓\033[0;37m      \033[0;90m███\033[0;90;43m▓\033[0;37m \033[0;90m████\033[0;37m \033[0;90m▀██\033[0;90;43m▓\033[0;37m \033[0;90m███▀\033[0;37m \033[0;90m███\033[0;90;43m▓\033[0;37m \033[0;90m████\033[0;37m \033[0;90m███\033[0;90;43m▓\033[0;37m \033[0;90m████\033[0;37m \033[0;90m███\033[0;90;43m▓\033[0;37m \033[0;90m████\033[0;37m \033[0;90m███\033[0;90;43m▓\033[0;37m \033[0;90m████\033[0m\n"
    "\033[0;90m▀▀▀▀\033[0;37m      \033[0;90m▀▀▀▀▀▀▀▀▀\033[0;37m   \033[0;90m▀▀▀▀▀\033[0;37m    \033[0;90m▀▀▀▀▀▀▀\033[0;37m  \033[0;90m▀▀▀▀▀▀▀▀▀\033[0;37m \033[0;90m▀▀▀▀▀▀▀▀▀\033[0;37m \033[0;90m▀▀▀▀▀▀▀▀▀\033[0m"
)


class IntroStatusBox(Static):
    """Compact lazygit-style [0] status box at the top of the left column."""

    can_focus = False

    def __init__(self, target_name: str = "main", **kwargs) -> None:
        super().__init__(**kwargs)
        self.border_title = "[0] Status"
        self._target_name = target_name

    def on_mount(self) -> None:
        self.update_target(self._target_name)

    def update_target(self, target_name: str) -> None:
        self._target_name = target_name
        label = Text()
        label.append("✓ ", style="bold green")
        label.append("PyVessy", style="bold white")
        label.append(" → ", style="dim")
        label.append(target_name, style="white")
        self.update(label)

    def set_active(self, active: bool) -> None:
        if active:
            self.add_class("active")
        else:
            self.remove_class("active")


class IntroPanel(Static):
    """Collapsible introductory banner panel toggled with `0`."""

    can_focus = True

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.border_title = "[0] PyVessy"

    def compose(self):
        banner = Text.from_ansi(PYVESSY_ASCII_ART)
        banner.no_wrap = True
        with VerticalScroll(id="intro-scroll"):
            yield Static(banner, id="intro-ascii")
            yield Static(
                "[dim]PyVessy — Python environment & dependency dashboard  •  "
                "Press [bold cyan]0[/bold cyan] or [bold cyan]Esc[/bold cyan] to close  •  "
                "[bold cyan]l[/bold cyan] for Command Log[/dim]",
                id="intro-subtitle",
            )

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
