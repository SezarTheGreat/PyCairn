"""Typer CLI entry point for pycairn (`pycairn` / `pyc`)."""

from __future__ import annotations

import json
from importlib.metadata import PackageNotFoundError, version as pkg_version
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from pycairn.core.models import DependencyStatus
from pycairn.core.snapshot import build_snapshot

app = typer.Typer(
    name="pycairn",
    help="A lazygit-style interactive TUI & CLI dashboard for Python projects.",
    invoke_without_command=True,
    no_args_is_help=False,
)
console = Console()


def _get_version() -> str:
    try:
        return pkg_version("pycairn")
    except PackageNotFoundError:
        from pycairn import __version__

        return __version__


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"pycairn {_get_version()}")
        raise typer.Exit()


@app.callback()
def main(
    ctx: typer.Context,
    path: Path = typer.Option(
        Path("."),
        "--path",
        "-p",
        help="Project root directory.",
    ),
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show the pycairn version and exit.",
    ),
) -> None:
    """Launch the interactive pycairn TUI when invoked without a subcommand."""
    if ctx.invoked_subcommand is not None:
        return

    try:
        from pycairn.tui.app import PycairnApp
    except ImportError:
        typer.echo(
            "TUI is not yet available. Run `pycairn inspect` to inspect the project.",
            err=True,
        )
        raise typer.Exit(code=1)

    PycairnApp(project_root=path.resolve()).run()


@app.command()
def inspect(
    path: Path = typer.Option(
        Path("."),
        "--path",
        "-p",
        help="Project root directory to inspect.",
    ),
    env: Optional[Path] = typer.Option(
        None,
        "--env",
        "-e",
        help="Specific virtual environment path to inspect against.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Output the full ProjectSnapshot as JSON.",
    ),
    all_pythons: bool = typer.Option(
        False,
        "--all-pythons",
        help="Include downloadable Python versions from uv.",
    ),
) -> None:
    """Inspect virtual environments, Python versions, and dependency sync status."""
    snapshot = build_snapshot(
        project_root=path.resolve(),
        selected_env_path=env.resolve() if env else None,
        include_downloadable_pythons=all_pythons,
    )

    if json_output:
        typer.echo(json.dumps(snapshot.to_dict(), indent=2))
        return

    active_label = (
        f"{snapshot.active_env.name} ({snapshot.active_env.python_version or 'unknown'})"
        if snapshot.active_env
        else "None"
    )
    console.print(f"[bold cyan]Project:[/] {snapshot.project_root}")
    console.print(f"[bold cyan]Active/Target Env:[/] {active_label}")
    console.print(
        f"[bold cyan]uv:[/] {snapshot.uv_version if snapshot.uv_available else 'not installed'}"
    )
    console.print()

    if snapshot.environments:
        env_table = Table(title="Virtual Environments")
        env_table.add_column("Name", style="bold")
        env_table.add_column("Kind")
        env_table.add_column("Python")
        env_table.add_column("Active")
        env_table.add_column("Path")
        for item in snapshot.environments:
            env_table.add_row(
                item.name,
                item.kind.value,
                item.python_version or "?",
                "*" if item.is_active else "",
                str(item.path),
            )
        console.print(env_table)
        console.print()

    dep_table = Table(title="Dependencies")
    dep_table.add_column("Package", style="bold")
    dep_table.add_column("Status")
    dep_table.add_column("Declared")
    dep_table.add_column("Installed")
    dep_table.add_column("Imported As")
    dep_table.add_column("Note")

    status_styles = {
        DependencyStatus.SYNCED: "green",
        DependencyStatus.MISSING: "red",
        DependencyStatus.UNDECLARED: "dark_orange",
        DependencyStatus.UNUSED: "yellow",
        DependencyStatus.IGNORED: "dim",
    }
    for dep in snapshot.dependencies:
        style = status_styles[dep.status]
        dep_table.add_row(
            dep.display_name,
            f"[{style}]{dep.status.value}[/{style}]",
            dep.declared_spec or ("declared" if dep.declared_source else "-"),
            dep.installed_version or "-",
            ", ".join(dep.imported_as) or "-",
            dep.note or "",
        )
    console.print(dep_table)

    if snapshot.config_warning:
        console.print(f"\n[yellow]Config warning:[/] {snapshot.config_warning}")
    if snapshot.scan_errors:
        console.print(
            f"\n[yellow]Warning:[/] {len(snapshot.scan_errors)} file(s) had AST scan errors."
        )
