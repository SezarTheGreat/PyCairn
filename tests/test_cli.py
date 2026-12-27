"""Tests for pycairn.cli."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from pycairn.cli import app

runner = CliRunner()


def test_cli_inspect_json(sample_project: Path) -> None:
    (sample_project / ".python-version").write_text("3.12\n", encoding="utf-8")
    result = runner.invoke(app, ["inspect", "--path", str(sample_project), "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert Path(payload["project_root"]) == sample_project.resolve()
    assert payload["pinned_python_version"] == "3.12"
    dep_names = {d["name"] for d in payload["dependencies"]}
    assert {"pyyaml", "requests", "opencv-python", "httpx"} <= dep_names
    yaml_dep = next(d for d in payload["dependencies"] if d["name"] == "pyyaml")
    assert yaml_dep["import_locations"] == [
        {"file_path": "src/myapp/main.py", "line_number": 3, "module_name": "yaml"}
    ]
