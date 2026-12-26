"""Textual Pilot tests for PyenvyApp."""

from __future__ import annotations

from pathlib import Path

import pytest

from pyenvy.tui.app import PyenvyApp
from pyenvy.tui.widgets.command_log import CommandLogPanel


@pytest.mark.asyncio
async def test_tui_mounts_and_switches_panels(sample_project: Path) -> None:
    app = PyenvyApp(project_root=sample_project, enable_watcher=False)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.active_panel_id == "env-panel"
        assert app.title.startswith("pyenvy - ")

        await pilot.press("tab")
        assert app.active_panel_id == "python-panel"

        await pilot.press("tab")
        assert app.active_panel_id == "deps-panel"

        await pilot.press("l")
        log_panel = app.query_one("#command-log-panel", CommandLogPanel)
        assert log_panel.has_class("visible")

        await pilot.press("l")
        assert not log_panel.has_class("visible")


@pytest.mark.asyncio
async def test_tui_sets_and_restores_terminal_title(sample_project: Path, monkeypatch) -> None:
    from conftest import create_fake_venv

    create_fake_venv(sample_project / ".venv", version="3.12.4", uv=True)
    recorded_titles: list[str] = []
    monkeypatch.setattr(
        "pyenvy.tui.app.get_terminal_title",
        lambda: "Windows PowerShell",
    )
    monkeypatch.setattr(
        "pyenvy.tui.app.set_terminal_title",
        lambda title, driver=None: recorded_titles.append(title),
    )

    app = PyenvyApp(project_root=sample_project, enable_watcher=False)
    async with app.run_test() as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "pyenvy - .venv" in recorded_titles

    assert recorded_titles[-1] == "Windows PowerShell"


@pytest.mark.asyncio
async def test_help_modal_opens_and_closes(sample_project: Path) -> None:
    app = PyenvyApp(project_root=sample_project, enable_watcher=False)
    async with app.run_test(size=(100, 35)) as pilot:
        await pilot.pause()
        await pilot.press("question_mark")
        await pilot.pause()
        assert len(app.screen_stack) == 2
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1
