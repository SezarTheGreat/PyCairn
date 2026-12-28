"""Context-sensitive keybinding footer bar."""

from __future__ import annotations

from rich.text import Text
from textual.widgets import Static


class FooterBar(Static):
    """Bottom bar displaying active panel keybindings."""

    def set_context(self, panel_id: str) -> None:
        common = [
            ("0", "intro"),
            ("Tab/1-3", "panels"),
            ("[/]", "tabs"),
            ("j/k", "move"),
            ("r", "refresh"),
            ("y", "yank"),
            ("z", "undo"),
            ("l", "log"),
            ("Q", "queue"),
            ("?", "help"),
            ("q", "quit"),
        ]
        if panel_id == "env-panel":
            specific = [
                ("Enter", "inspect"),
                ("n", "new venv"),
                ("d", "delete"),
                ("a", "activate"),
                ("c", "copy cmd"),
                ("C", "cache"),
            ]
        elif panel_id == "python-panel":
            specific = [
                ("i", "install python"),
                ("P", "pin"),
                ("G", "global pin"),
                ("U", "upgrade"),
                ("x", "uninstall"),
                ("p", "toggle all"),
            ]
        else:
            specific = [
                ("Enter", "versions"),
                ("/", "filter"),
                ("A", "audit"),
                ("t", "tree"),
                ("e", "sync/export"),
                ("d", "declare"),
                ("I", "ignore"),
                ("i", "install"),
                ("u", "upgrade"),
                ("x", "uninstall"),
                ("Space", "select"),
                ("S", "sort"),
                ("s", "search PyPI"),
            ]

        text = Text()
        for idx, (key, desc) in enumerate(specific + common):
            if idx > 0:
                text.append("  ")
            text.append(key, style="bold cyan")
            text.append(f":{desc}", style="dim white")
        self.update(text)
