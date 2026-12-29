"""Comprehensive end-to-end automated test suite for pyvessy.

Exercises both the core engine / CLI and the Textual TUI (via `app.run_test()`)
with real temporary project directories and mocked external boundaries
(HTTP via urllib, subprocess calls, and async `uv` invocations).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from conftest import create_fake_venv
from pyvessy import __version__
from pyvessy.cli import app as cli_app
from pyvessy.core.config import load_config
from pyvessy.core.env_detector import detect_environments
from pyvessy.core.env_manager import CommandResult
from pyvessy.core.models import DependencyStatus, EnvInfo, EnvKind, ProjectSnapshot, PythonVersionInfo
from pyvessy.core.pkg_inspector import EnvPackageProbe, InstalledDist
from pyvessy.core.pypi_client import clear_pypi_cache
from pyvessy.core.python_versions import format_uv_version, get_uv_info
from pyvessy.core.snapshot import build_snapshot
from pyvessy.core.vuln_auditor import OSV_QUERYBATCH_URL, OSV_VULN_URL, clear_vuln_cache
from pyvessy.tui.app import PyvessyApp
from pyvessy.tui.screens.modals import HelpModal
from pyvessy.tui.widgets.cache_modal import CacheCleanupModal
from pyvessy.tui.widgets.command_log import CommandLogPanel
from pyvessy.tui.widgets.deps_panel import DepsPanel
from pyvessy.tui.widgets.env_panel import EnvItem, EnvPanel
from pyvessy.tui.widgets.header_bar import HeaderBar
from pyvessy.tui.widgets.python_panel import PythonPanel
from pyvessy.tui.widgets.sync_modal import ManifestSyncModal
from pyvessy.tui.widgets.tree_modal import DependencyTreeModal
from pyvessy.tui.widgets.version_modal import PackageVersionModal

runner = CliRunner()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _FakeHTTPResponse:
    """Minimal context-manager response mimicking `urllib.request.urlopen`."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _make_fake_probe(
    installed: dict[str, str],
    import_to_dist: dict[str, list[str]],
) -> EnvPackageProbe:
    """Build an `EnvPackageProbe` for deterministic core engine tests."""
    return EnvPackageProbe(
        distributions={
            name: InstalledDist(name=name, version=ver)
            for name, ver in installed.items()
        },
        packages_distributions=import_to_dist,
        stdlib_names=frozenset({"os", "sys", "json", "pathlib", "typing"}),
    )


def _create_five_state_repo(tmp_path: Path) -> Path:
    """Create a realistic repo covering all 5 dependency states + syntax error + multi-file imports."""
    src = tmp_path / "src" / "demo"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "app.py").write_text(
        "import os\n"
        "import requests\n"
        "from PIL import Image\n"
        "import nonexistent_pkg\n",
        encoding="utf-8",
    )
    (src / "utils.py").write_text(
        "import json\n"
        "import requests\n"
        "import PIL.ImageOps\n",
        encoding="utf-8",
    )
    (src / "broken.py").write_text("def broken(\n", encoding="utf-8")

    (tmp_path / "pyproject.toml").write_text(
        '[project]\n'
        'name = "demo"\n'
        'version = "0.1.0"\n'
        'dependencies = [\n'
        '    "requests>=2.31.0",\n'
        '    "nonexistent-pkg>=1.0",\n'
        '    "unused-lib>=0.5",\n'
        '    "ignored-lib>=0.2",\n'
        ']\n',
        encoding="utf-8",
    )
    (tmp_path / ".pyvessy.toml").write_text(
        'ignore_unused = ["ignored-lib"]\n',
        encoding="utf-8",
    )
    (tmp_path / ".python-version").write_text("3.12\n", encoding="utf-8")
    create_fake_venv(tmp_path / ".venv", version="3.12.4", uv=True)
    return tmp_path


@pytest.fixture(autouse=True)
def _reset_network_caches() -> None:
    """Ensure session caches never leak across E2E tests."""
    clear_vuln_cache()
    clear_pypi_cache()


# ---------------------------------------------------------------------------
# 1. CLI & Packaging
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_cli_version_flag(flag: str) -> None:
    result = runner.invoke(cli_app, [flag])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_cli_inspect_json_full_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _create_five_state_repo(tmp_path)
    fake_probe = _make_fake_probe(
        installed={
            "requests": "2.31.0",
            "pillow": "13.0.0",
            "unused-lib": "0.5.0",
            "ignored-lib": "0.2.0",
        },
        import_to_dist={
            "requests": ["requests"],
            "PIL": ["pillow"],
            "unused_lib": ["unused-lib"],
            "ignored_lib": ["ignored-lib"],
        },
    )
    monkeypatch.setattr("pyvessy.core.snapshot.probe_environment_packages", lambda _: fake_probe)

    result = runner.invoke(cli_app, ["inspect", "--json", "--path", str(repo)])
    assert result.exit_code == 0
    data = json.loads(result.output)

    assert "environments" in data
    assert len(data["environments"]) >= 1
    assert data["pinned_python_version"] == "3.12"
    assert "dependencies" in data
    assert isinstance(data["dependencies"], list)

    deps_by_name = {d["name"]: d for d in data["dependencies"]}
    req_dep = deps_by_name["requests"]
    assert "import_locations" in req_dep
    locs = {(loc["file_path"].replace("\\", "/"), loc["line_number"]) for loc in req_dep["import_locations"]}
    assert ("src/demo/app.py", 2) in locs
    assert ("src/demo/utils.py", 2) in locs


# ---------------------------------------------------------------------------
# 2. AST Scanner & Dependency Classification (5 States)
# ---------------------------------------------------------------------------


def test_ast_scanner_and_five_state_classification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _create_five_state_repo(tmp_path)
    fake_probe = _make_fake_probe(
        installed={
            "requests": "2.31.0",
            "pillow": "13.0.0",
            "unused-lib": "0.5.0",
            "ignored-lib": "0.2.0",
        },
        import_to_dist={
            "requests": ["requests"],
            "PIL": ["pillow"],
            "unused_lib": ["unused-lib"],
            "ignored_lib": ["ignored-lib"],
        },
    )
    monkeypatch.setattr("pyvessy.core.snapshot.probe_environment_packages", lambda _: fake_probe)

    snapshot = build_snapshot(project_root=repo)
    assert snapshot.pinned_python_version == "3.12"
    # Syntax error in broken.py must be recorded without crashing inspection
    assert any(err.file_path.name == "broken.py" for err in snapshot.scan_errors)

    by_name = {dep.name: dep for dep in snapshot.dependencies}
    assert by_name["requests"].status == DependencyStatus.SYNCED
    assert by_name["nonexistent-pkg"].status == DependencyStatus.MISSING
    assert by_name["pillow"].status == DependencyStatus.UNDECLARED
    assert "PIL" in by_name["pillow"].imported_as
    assert by_name["unused-lib"].status == DependencyStatus.UNUSED
    assert by_name["ignored-lib"].status == DependencyStatus.IGNORED

    # Multi-file relative import_locations
    req_locs = {
        (loc.file_path.replace("\\", "/"), loc.line_number)
        for loc in by_name["requests"].import_locations
    }
    assert ("src/demo/app.py", 2) in req_locs
    assert ("src/demo/utils.py", 2) in req_locs

    pil_locs = {
        (loc.file_path.replace("\\", "/"), loc.line_number)
        for loc in by_name["pillow"].import_locations
    }
    assert ("src/demo/app.py", 3) in pil_locs
    assert ("src/demo/utils.py", 3) in pil_locs


# ---------------------------------------------------------------------------
# 3. Dependency Intelligence (Mocked Network / Target Venv)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_vuln_audit_badge_and_modal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _create_five_state_repo(tmp_path)
    fake_probe = _make_fake_probe(
        installed={"requests": "2.31.0"},
        import_to_dist={"requests": ["requests"]},
    )
    monkeypatch.setattr("pyvessy.core.snapshot.probe_environment_packages", lambda _: fake_probe)

    def fake_urlopen(req: Any, timeout: float = 8.0) -> _FakeHTTPResponse:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url == OSV_QUERYBATCH_URL:
            return _FakeHTTPResponse(
                {"results": [{"vulns": [{"id": "GHSA-e2e-0001"}]}]}
            )
        if url == f"{OSV_VULN_URL}GHSA-e2e-0001":
            return _FakeHTTPResponse(
                {
                    "id": "GHSA-e2e-0001",
                    "aliases": ["CVE-2026-99999"],
                    "summary": "E2E redirect leak vulnerability",
                    "database_specific": {"severity": "HIGH"},
                    "affected": [
                        {
                            "package": {"name": "requests", "ecosystem": "PyPI"},
                            "ranges": [{"type": "ECOSYSTEM", "events": [{"fixed": "2.32.4"}]}],
                        }
                    ],
                }
            )
        if "pypi.org/pypi/" in url:
            return _FakeHTTPResponse(
                {"releases": {"2.31.0": [{"yanked": False}], "2.32.4": [{"yanked": False}]}}
            )
        raise AssertionError(f"Unexpected HTTP URL: {url}")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    app = PyvessyApp(project_root=repo, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        # Run vulnerability audit in Panel [3]
        await pilot.press("3")
        await pilot.press("A")
        await app.workers.wait_for_complete()
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        # Find requests row
        req_row_idx = next(
            idx
            for idx, dep in enumerate(deps_panel._visible_deps)
            if dep.name == "requests"
        )
        status_cell = str(deps_panel.table.get_row_at(req_row_idx)[1])
        assert "VULN (1)" in status_cell

        # Move cursor to requests row in Dependencies tab and open Enter modal
        deps_panel.show_deps_tab()
        await pilot.pause()
        deps_panel.table.move_cursor(row=req_row_idx)
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()

        modal = app.screen
        assert isinstance(modal, PackageVersionModal)
        assert modal.query("#version-vulns")
        vuln_header = str(modal.query_one(".vuln-header-line").render())
        vuln_summary = str(modal.query_one(".vuln-summary").render())
        assert "CVE-2026-99999" in vuln_header
        assert "Fixed in: 2.32.4" in vuln_header
        assert "E2E redirect leak vulnerability" in vuln_summary

        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1


@pytest.mark.asyncio
async def test_e2e_dep_tree_circular_and_tab_toggle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _create_five_state_repo(tmp_path)
    fake_probe = _make_fake_probe(
        installed={"alpha": "1.0.0", "beta": "2.0.0"},
        import_to_dist={"alpha": ["alpha"], "beta": ["beta"]},
    )
    (repo / "src" / "demo" / "app.py").write_text("import alpha\n", encoding="utf-8")
    (repo / "src" / "demo" / "utils.py").write_text("", encoding="utf-8")
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.1.0"\ndependencies = ["alpha>=1.0"]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr("pyvessy.core.snapshot.probe_environment_packages", lambda _: fake_probe)

    circular_payload = json.dumps(
        {
            "distributions": {
                "alpha": {"name": "alpha", "version": "1.0.0", "requires": ["beta>=2.0"]},
                "beta": {"name": "beta", "version": "2.0.0", "requires": ["alpha>=1.0"]},
            },
            "environment": {},
        }
    )
    real_run = subprocess.run

    def fake_run(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(cmd, list) and len(cmd) >= 3 and cmd[1] == "-c" and "importlib.metadata" in cmd[2]:
            return subprocess.CompletedProcess(cmd, 0, stdout=circular_payload, stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr("pyvessy.core.dep_tree.subprocess.run", fake_run)

    app = PyvessyApp(project_root=repo, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        alpha_idx = next(
            idx for idx, dep in enumerate(deps_panel._visible_deps) if dep.name == "alpha"
        )
        deps_panel.table.move_cursor(row=alpha_idx)
        await pilot.press("3")
        await pilot.press("t")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert deps_panel.is_tree_tab_active
        assert deps_panel._tree_mode == "reverse"
        rev_labels = [str(c.label) for c in deps_panel.tree_widget.root.children]
        assert any("beta" in lbl for lbl in rev_labels)

        # Toggle to forward ("Depends On") with v; cycle must not crash
        await pilot.press("v")
        await pilot.pause()
        assert deps_panel._tree_mode == "forward"
        fwd_labels = [str(c.label) for c in deps_panel.tree_widget.root.children]
        assert any("beta" in lbl for lbl in fwd_labels)
        beta_node = deps_panel.tree_widget.root.children[0]
        cycle_labels = [str(c.label) for c in beta_node.children]
        assert any("alpha" in lbl and "circular" in lbl.lower() for lbl in cycle_labels)

        deps_panel.show_deps_tab()
        await pilot.pause()
        assert deps_panel.active_tab_id == "tab-deps"


@pytest.mark.asyncio
async def test_e2e_outdated_indicator_and_config_opt_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "outdated_repo"
    repo.mkdir()
    create_fake_venv(repo / ".venv", version="3.12.4", uv=True)
    (repo / "app.py").write_text("import requests\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "outdated"\nversion = "0.1.0"\ndependencies = ["requests>=2.31.0"]\n',
        encoding="utf-8",
    )

    fake_probe = _make_fake_probe(
        installed={"requests": "2.31.0"},
        import_to_dist={"requests": ["requests"]},
    )
    monkeypatch.setattr("pyvessy.core.snapshot.probe_environment_packages", lambda _: fake_probe)

    pypi_calls: list[str] = []

    def fake_urlopen(req: Any, timeout: float = 5.0) -> _FakeHTTPResponse:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        pypi_calls.append(url)
        return _FakeHTTPResponse(
            {
                "releases": {
                    "2.31.0": [{"yanked": False}],
                    "2.32.9": [{"yanked": False}],
                    "2.33.0rc1": [{"yanked": False}],
                }
            }
        )

    # Override conftest's autouse stub to run the real PyPI client end-to-end
    import pyvessy.core.pypi_client as pypi_client

    monkeypatch.setattr("pyvessy.tui.app.check_outdated_packages", pypi_client.check_outdated_packages)
    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    app = PyvessyApp(project_root=repo, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        installed_cell = str(deps_panel.table.get_row_at(0)[4])
        assert "2.31.0 ↑ 2.32.9" in installed_cell
        assert len(pypi_calls) == 1

    # Now disable outdated checks via .pyvessy.toml
    clear_pypi_cache()
    pypi_calls.clear()
    (repo / ".pyvessy.toml").write_text("check_outdated = false\n", encoding="utf-8")

    app2 = PyvessyApp(project_root=repo, enable_watcher=False)
    async with app2.run_test(size=(120, 40)) as pilot:
        await app2.workers.wait_for_complete()
        await pilot.pause()
        await app2.workers.wait_for_complete()
        await pilot.pause()

        deps_panel2 = app2.query_one("#deps-panel", DepsPanel)
        installed_cell2 = str(deps_panel2.table.get_row_at(0)[3])
        assert "↑" not in installed_cell2
        assert pypi_calls == []


@pytest.mark.asyncio
async def test_e2e_version_picker_locations_highlight_prereleases_and_esc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _create_five_state_repo(tmp_path)
    fake_probe = _make_fake_probe(
        installed={"pillow": "13.0.0"},
        import_to_dist={"PIL": ["pillow"]},
    )
    monkeypatch.setattr("pyvessy.core.snapshot.probe_environment_packages", lambda _: fake_probe)

    def fake_urlopen(req: Any, timeout: float = 5.0) -> _FakeHTTPResponse:
        return _FakeHTTPResponse(
            {
                "releases": {
                    "13.2.0rc1": [{"yanked": False}],
                    "13.1.0": [{"yanked": False}],
                    "13.0.0": [{"yanked": False}],
                    "12.0.0": [{"yanked": False}],
                }
            }
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    app = PyvessyApp(project_root=repo, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        pil_idx = next(
            idx for idx, d in enumerate(deps_panel._visible_deps) if d.name == "pillow"
        )
        deps_panel.table.move_cursor(row=pil_idx)
        await pilot.press("3")
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()

        modal = app.screen
        assert isinstance(modal, PackageVersionModal)
        # Used In import locations shown
        assert modal.query("#version-locations")
        loc_texts = [str(w.render()) for w in modal.query(".loc-line")]
        assert any("app.py:3" in t for t in loc_texts)
        assert any("utils.py:3" in t for t in loc_texts)

        # Installed version highlighted / selected (index 1: [13.1.0, 13.0.0, 12.0.0])
        assert modal._get_selected_version() == "13.0.0"
        assert "13.2.0rc1" not in modal._visible_versions

        # Toggle pre-releases
        await pilot.press("p")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "13.2.0rc1" in modal._visible_versions

        # Close on Esc
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1


# ---------------------------------------------------------------------------
# 4. Environment & Manifest Workflows
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_python_pin_mismatch_and_shift_p(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "pin_repo"
    repo.mkdir()
    py_exe = create_fake_venv(repo / ".venv", version="3.15.3", uv=True)
    (repo / ".python-version").write_text("3.14\n", encoding="utf-8")

    uv_calls: list[list[str]] = []

    async def fake_run_uv(args: list[str], cwd: Path, on_output: Any = None) -> CommandResult:
        uv_calls.append(list(args))
        if args[:2] == ["python", "pin"]:
            (cwd / ".python-version").write_text(f"{args[2]}\n", encoding="utf-8")
        return CommandResult(command=["uv", *args], returncode=0)

    monkeypatch.setattr("pyvessy.core.env_manager.run_uv_command", fake_run_uv)
    monkeypatch.setattr(
        "pyvessy.core.snapshot.list_python_versions",
        lambda only_installed=True: [
            PythonVersionInfo(
                key="cpython-3.15.3",
                version="3.15.3",
                implementation="cpython",
                path=py_exe,
                installed=True,
            ),
            PythonVersionInfo(
                key="cpython-3.14.7",
                version="3.14.7",
                implementation="cpython",
                path=repo / "py314",
                installed=True,
            ),
        ],
    )
    monkeypatch.setattr(
        "pyvessy.core.snapshot.probe_environment_packages",
        lambda _: _make_fake_probe({}, {}),
    )

    app = PyvessyApp(project_root=repo, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        header = app.query_one("#header-bar", HeaderBar)
        assert "PIN: 3.14 (mismatch)" in str(header.render())

        await pilot.press("2")
        await pilot.press("P")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert ["python", "pin", "3.15.3"] in uv_calls
        header_after = str(header.render())
        assert "PIN: 3.15.3" in header_after
        assert "mismatch" not in header_after


@pytest.mark.asyncio
async def test_e2e_one_key_declare_pyproject_and_requirements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Part A: pyproject.toml triggers `uv add`
    pyproj_repo = tmp_path / "pyproj_repo"
    pyproj_repo.mkdir()
    create_fake_venv(pyproj_repo / ".venv", version="3.12.4", uv=True)
    (pyproj_repo / "app.py").write_text("import PIL\n", encoding="utf-8")
    (pyproj_repo / "pyproject.toml").write_text(
        '[project]\nname = "p"\nversion = "0.1.0"\ndependencies = []\n',
        encoding="utf-8",
    )

    uv_calls: list[list[str]] = []

    async def fake_run_uv(args: list[str], cwd: Path, on_output: Any = None) -> CommandResult:
        uv_calls.append(list(args))
        return CommandResult(command=["uv", *args], returncode=0)

    fake_probe = _make_fake_probe(
        installed={"pillow": "13.0.0"},
        import_to_dist={"PIL": ["pillow"]},
    )
    monkeypatch.setattr("pyvessy.core.env_manager.run_uv_command", fake_run_uv)
    monkeypatch.setattr("pyvessy.core.snapshot.probe_environment_packages", lambda _: fake_probe)

    app_pyproj = PyvessyApp(project_root=pyproj_repo, enable_watcher=False)
    async with app_pyproj.run_test(size=(120, 40)) as pilot:
        await app_pyproj.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("3")
        await pilot.press("d")
        await app_pyproj.workers.wait_for_complete()
        await pilot.pause()

        assert uv_calls == [["add", "pillow"]]

    # Part B: requirements.txt appends directly
    req_repo = tmp_path / "req_repo"
    req_repo.mkdir()
    create_fake_venv(req_repo / ".venv", version="3.12.4", uv=True)
    (req_repo / "app.py").write_text("import PIL\n", encoding="utf-8")
    (req_repo / "requirements.txt").write_text("", encoding="utf-8")

    app_req = PyvessyApp(project_root=req_repo, enable_watcher=False)
    async with app_req.run_test(size=(120, 40)) as pilot:
        await app_req.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("3")
        await pilot.press("d")
        await app_req.workers.wait_for_complete()
        await pilot.pause()

    assert (req_repo / "requirements.txt").read_text(encoding="utf-8").strip() == "pillow==13.0.0"


@pytest.mark.asyncio
async def test_e2e_one_key_ignore_unused_writes_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "ignore_repo"
    repo.mkdir()
    create_fake_venv(repo / ".venv", version="3.12.4", uv=True)
    (repo / "app.py").write_text("import os\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "ig"\nversion = "0.1.0"\ndependencies = ["pytest-asyncio>=0.24"]\n',
        encoding="utf-8",
    )
    fake_probe = _make_fake_probe(
        installed={"pytest-asyncio": "1.5.0"},
        import_to_dist={"pytest_asyncio": ["pytest-asyncio"]},
    )
    monkeypatch.setattr("pyvessy.core.snapshot.probe_environment_packages", lambda _: fake_probe)

    app = PyvessyApp(project_root=repo, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        deps_panel = app.query_one("#deps-panel", DepsPanel)
        assert "UNUSED" in str(deps_panel.table.get_row_at(0)[1])

        await pilot.press("3")
        await pilot.press("I")
        await app.workers.wait_for_complete()
        await pilot.pause()

        cfg = load_config(repo)
        assert "pytest-asyncio" in cfg.ignore_unused
        assert "IGNORED" in str(deps_panel.table.get_row_at(0)[1])


@pytest.mark.asyncio
async def test_e2e_manifest_sync_modal_detects_manifests_and_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "sync_repo"
    repo.mkdir()
    create_fake_venv(repo / ".venv", version="3.12.4", uv=True)
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "s"\nversion = "0.1.0"\ndependencies = []\n',
        encoding="utf-8",
    )
    (repo / "requirements.txt").write_text("requests==2.31.0\n", encoding="utf-8")
    monkeypatch.setattr(
        "pyvessy.core.snapshot.probe_environment_packages",
        lambda _: _make_fake_probe({}, {}),
    )

    app = PyvessyApp(project_root=repo, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        await pilot.press("3")
        await pilot.press("e")
        await pilot.pause()

        modal = app.screen
        assert isinstance(modal, ManifestSyncModal)
        assert modal.has_pyproject is True
        assert modal.has_requirements is True
        assert modal._actions["lock"].enabled is True
        assert modal._actions["sync"].enabled is True

        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1


@pytest.mark.asyncio
async def test_e2e_disk_usage_and_cache_modal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pyvessy.core.env_detector import get_directory_size

    repo = tmp_path / "disk_repo"
    repo.mkdir()
    venv_dir = repo / ".venv"
    create_fake_venv(venv_dir, version="3.12.4", uv=True)
    (venv_dir / "blob.bin").write_bytes(b"x" * (2 * 1024 * 1024))  # 2 MB

    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    monkeypatch.setattr("pyvessy.tui.app.get_directory_size", get_directory_size)
    monkeypatch.setattr(
        "pyvessy.core.snapshot.probe_environment_packages",
        lambda _: _make_fake_probe({}, {}),
    )

    async def fake_cache_info() -> tuple[Path, int]:
        return tmp_path / "uv-cache", 64 * 1024 * 1024

    monkeypatch.setattr("pyvessy.tui.widgets.env_panel.get_uv_cache_info", fake_cache_info)

    app = PyvessyApp(project_root=repo, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

        env_panel = app.query_one("#env-panel", EnvPanel)
        item = list(env_panel.list_view.children)[0]
        assert isinstance(item, EnvItem)
        assert "2 MB" in str(item.query_one("Label").render())

        await pilot.press("1")
        await pilot.press("C")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert env_panel.active_tab_id == "tab-cache"
        assert "64 MB" in str(env_panel.query_one("#cache-tab-info").render())


@pytest.mark.asyncio
async def test_e2e_multi_tool_conda_poetry_detection_and_delete_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "multi_proj"
    proj.mkdir()

    # Local .conda/conda-meta/
    local_conda = proj / ".conda"
    (local_conda / "conda-meta").mkdir(parents=True)
    (local_conda / "python.exe").write_text("", encoding="utf-8")

    # External Conda env
    ext_conda = tmp_path / "ext_conda_envs" / "ml-env"
    (ext_conda / "conda-meta").mkdir(parents=True)
    (ext_conda / "python.exe").write_text("", encoding="utf-8")

    # External Poetry env
    ext_poetry = tmp_path / "poetry_cache" / "multi-proj-py312"
    create_fake_venv(ext_poetry, version="3.12.4", uv=False)
    (proj / "poetry.lock").write_text("", encoding="utf-8")

    monkeypatch.setenv("CONDA_PREFIX", str(ext_conda))
    monkeypatch.setenv("CONDA_DEFAULT_ENV", "ml-env")
    monkeypatch.setattr("pyvessy.core.env_detector.shutil.which", lambda name: "poetry" if name == "poetry" else None)

    real_run = subprocess.run

    def fake_run(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(cmd, list) and cmd[:3] == ["poetry", "env", "list"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{ext_poetry}\n", stderr="")
        if isinstance(cmd, list) and "-c" in cmd and "platform.python_version" in " ".join(cmd):
            return subprocess.CompletedProcess(cmd, 0, stdout="3.11.9\n", stderr="")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr("pyvessy.core.env_detector.subprocess.run", fake_run)

    envs = detect_environments(proj)
    kinds = {e.name: e.kind for e in envs}
    assert kinds.get(".conda") == EnvKind.CONDA
    assert kinds.get("ml-env") == EnvKind.CONDA
    assert kinds.get("multi-proj-py312") == EnvKind.POETRY

    # Verify TUI displays [conda] and [poetry] badges and refuses deleting external env
    snapshot = ProjectSnapshot(
        project_root=proj,
        environments=[e for e in envs if e.name in {"ml-env", "multi-proj-py312"}],
        active_env=next(e for e in envs if e.name == "ml-env"),
        uv_available=True,
        uv_version="uv 0.11.32",
    )
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=proj, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        env_panel = app.query_one("#env-panel", EnvPanel)
        labels = [str(item.query_one("Label").render()) for item in env_panel.list_view.children]
        assert any("[conda]" in lbl for lbl in labels)
        assert any("[poetry]" in lbl for lbl in labels)

        # Pressing d on external conda env must block deletion (no ConfirmModal)
        await pilot.press("1")
        await pilot.press("d")
        await pilot.pause()
        assert len(app.screen_stack) == 1
        assert app.query_one("#command-log-panel", CommandLogPanel).has_class("visible")
        assert ext_conda.is_dir()


# ---------------------------------------------------------------------------
# 5. UI Polish
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_header_trims_uv_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert format_uv_version("uv 0.11.32 (abcdef123 2026-12-01)") == "uv 0.11.32"

    monkeypatch.setattr("pyvessy.core.python_versions.shutil.which", lambda _: "uv")
    monkeypatch.setattr(
        "pyvessy.core.python_versions.subprocess.run",
        lambda *a, **kw: subprocess.CompletedProcess(
            ["uv", "--version"], 0, stdout="uv 0.11.32 (deadbeef 2026-12-01)\n", stderr=""
        ),
    )
    avail, ver = get_uv_info()
    assert avail is True
    assert ver == "uv 0.11.32"

    snapshot = ProjectSnapshot(
        project_root=tmp_path,
        uv_available=avail,
        uv_version=ver,
    )
    monkeypatch.setattr("pyvessy.tui.app.build_snapshot", lambda **kwargs: snapshot)

    app = PyvessyApp(project_root=tmp_path, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()

        header_text = str(app.query_one("#header-bar", HeaderBar).render())
        assert "uv 0.11.32" in header_text
        assert "deadbeef" not in header_text


@pytest.mark.asyncio
async def test_e2e_help_modal_lists_all_new_bindings(sample_project: Path) -> None:
    app = PyvessyApp(project_root=sample_project, enable_watcher=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("question_mark")
        await pilot.pause()

        assert len(app.screen_stack) == 2
        modal = app.screen
        assert isinstance(modal, HelpModal)

        key_texts = {str(w.render()).strip() for w in modal.query(".help-key")}
        for expected_key in ("A", "t", "d", "I", "e", "P", "C", "Enter"):
            assert expected_key in key_texts, f"Missing keybinding '{expected_key}' in HelpModal"

        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1
