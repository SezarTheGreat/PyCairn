"""Tests for pyenvy.cli."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from pyenvy.cli import app

runner = CliRunner()


def test_cli_inspect_json(sample_project: Path) -> None:
    result = runner.invoke(app, ["inspect", "--path", str(sample_project), "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert Path(payload["project_root"]) == sample_project.resolve()
    dep_names = {d["name"] for d in payload["dependencies"]}
    assert {"pyyaml", "requests", "opencv-python", "httpx"} <= dep_names
