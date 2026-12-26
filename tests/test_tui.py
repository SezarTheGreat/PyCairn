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

        await pilot.press("tab")
        assert app.active_panel_id == "python-panel"

        await pilot.press("tab")
        assert app.active_panel_id == "deps-panel"

        await pilot.press("l")
        log_panel = app.query_one("#command-log-panel", CommandLogPanel)
        assert log_panel.has_class("visible")

        await pilot.press("l")
        assert not log_panel.has_class("visible")
