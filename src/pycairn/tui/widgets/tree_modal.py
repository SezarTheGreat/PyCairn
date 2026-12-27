"""Interactive Dependency Tree modal showing Required By and Depends On views."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, Static, Tree
from textual.widgets.tree import TreeNode as TextualTreeNode

from pycairn.core.dep_tree import DependencyGraph, TreeNode, load_dependency_graph
from pycairn.core.models import DependencyRecord


class DependencyTreeModal(ModalScreen[None]):
    """Modal displaying reverse (Required By) and forward (Depends On) dependency trees."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close", show=False),
        Binding("q", "dismiss", "Close", show=False),
        Binding("tab", "toggle_view", "Switch View", show=False, priority=True),
        Binding("r", "show_reverse", "Required By", show=False),
        Binding("f", "show_forward", "Depends On", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("space", "toggle_node", "Toggle Node", show=False),
    ]

    def __init__(self, dep: DependencyRecord, python_exe: Path) -> None:
        super().__init__()
        self._dep = dep
        self._python_exe = python_exe
        self._mode: Literal["reverse", "forward"] = "reverse"
        self._graph: DependencyGraph | None = None

    @property
    def mode(self) -> Literal["reverse", "forward"]:
        return self._mode

    def compose(self) -> ComposeResult:
        ver_label = self._dep.installed_version or "?"
        with Vertical(id="tree-modal-dialog", classes="modal-dialog"):
            yield Label(
                f"Dependency Tree: {self._dep.display_name} ({ver_label})",
                classes="modal-title",
            )
            yield Static("", id="tree-mode-tabs")
            yield Static("Loading dependency graph...", id="tree-status")
            yield Tree(f"{self._dep.display_name} {ver_label}", id="dep-tree")
            with Horizontal(id="tree-modal-footer"):
                yield Static(
                    "[bold cyan]Tab[/]:switch view  "
                    "[bold cyan]r/f[/]:mode  "
                    "[bold cyan]Enter/Space[/]:toggle  "
                    "[bold cyan]j/k[/]:move  "
                    "[bold cyan]Esc[/]:close",
                    id="tree-footer-hints",
                )

    def on_mount(self) -> None:
        self._update_mode_tabs()
        self.tree_widget.focus()
        self._load_graph()

    @property
    def tree_widget(self) -> Tree[str]:
        return self.query_one("#dep-tree", Tree)

    @property
    def status_label(self) -> Static:
        return self.query_one("#tree-status", Static)

    @property
    def mode_tabs(self) -> Static:
        return self.query_one("#tree-mode-tabs", Static)

    def _update_mode_tabs(self) -> None:
        tabs = Text()
        if self._mode == "reverse":
            tabs.append("● Required By", style="bold cyan")
            tabs.append("   ")
            tabs.append("○ Depends On", style="dim")
        else:
            tabs.append("○ Required By", style="dim")
            tabs.append("   ")
            tabs.append("● Depends On", style="bold cyan")
        tabs.append("   (Tab to switch)", style="dim")
        self.mode_tabs.update(tabs)

    @work(thread=True, exclusive=True)
    def _load_graph(self) -> None:
        graph = load_dependency_graph(self._python_exe)
        self.app.call_from_thread(self._apply_graph, graph)

    def _apply_graph(self, graph: DependencyGraph) -> None:
        self._graph = graph
        self._render_tree()

    def _format_node_label(
        self,
        node: TreeNode,
        parent_name: str | None = None,
        is_root: bool = False,
    ) -> Text:
        label = Text()
        if node.missing:
            label.append(node.display_name, style="bold red")
            label.append(" [missing]", style="bold red")
        elif is_root:
            label.append(node.display_name, style="bold cyan")
            if node.version:
                label.append(f" {node.version}", style="cyan")
        else:
            label.append(node.display_name, style="bold white")
            if node.version:
                label.append(f" {node.version}", style="green")

        if node.constraint and not is_root:
            if self._mode == "reverse" and parent_name:
                label.append(f" (requires {parent_name}{node.constraint})", style="dim")
            else:
                label.append(f" ({node.constraint})", style="dim")

        if node.circular:
            label.append(" (circular)", style="bold yellow")
        if node.truncated:
            label.append(" (max depth)", style="dim")
        return label

    def _populate_textual_node(
        self,
        ui_node: TextualTreeNode[str],
        data_node: TreeNode,
        depth: int,
    ) -> None:
        for child in data_node.children:
            child_label = self._format_node_label(
                child,
                parent_name=data_node.display_name,
                is_root=False,
            )
            if child.children:
                branch = ui_node.add(child_label, data=child.name, expand=(depth < 1))
                self._populate_textual_node(branch, child, depth + 1)
            else:
                ui_node.add_leaf(child_label, data=child.name)

    def _render_tree(self) -> None:
        self._update_mode_tabs()
        tree = self.tree_widget
        tree.clear()

        if self._graph is None:
            self.status_label.update("Loading dependency graph...")
            return

        if self._graph.error:
            self.status_label.update(f"[bold red]{self._graph.error}[/]")
            tree.root.set_label(Text(self._dep.display_name, style="bold red"))
            return

        root_data = (
            self._graph.get_reverse_tree(self._dep.name)
            if self._mode == "reverse"
            else self._graph.get_forward_tree(self._dep.name)
        )
        root_label = self._format_node_label(root_data, is_root=True)
        tree.root.set_label(root_label)
        tree.root.data = root_data.name
        self._populate_textual_node(tree.root, root_data, depth=0)
        tree.root.expand()

        if not root_data.children:
            if self._mode == "reverse":
                self.status_label.update(
                    "[dim]Top-level package — not required by any other installed package.[/]"
                )
            else:
                self.status_label.update("[dim]No runtime dependencies.[/]")
        else:
            count = len(root_data.children)
            noun = "dependent" if self._mode == "reverse" else "dependency"
            plural = "dependents" if self._mode == "reverse" else "dependencies"
            word = noun if count == 1 else plural
            self.status_label.update(f"[dim]{count} direct {word}[/]")

    def action_toggle_view(self) -> None:
        self._mode = "forward" if self._mode == "reverse" else "reverse"
        self._render_tree()

    def action_show_reverse(self) -> None:
        if self._mode != "reverse":
            self._mode = "reverse"
            self._render_tree()

    def action_show_forward(self) -> None:
        if self._mode != "forward":
            self._mode = "forward"
            self._render_tree()

    def action_cursor_down(self) -> None:
        self.tree_widget.action_cursor_down()

    def action_cursor_up(self) -> None:
        self.tree_widget.action_cursor_up()

    def action_toggle_node(self) -> None:
        self.tree_widget.action_toggle_node()
