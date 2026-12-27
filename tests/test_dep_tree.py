"""Tests for pycairn.core.dep_tree."""

from __future__ import annotations

from pycairn.core.dep_tree import build_dependency_graph


def test_reverse_and_forward_trees_with_constraints() -> None:
    distributions = {
        "app": {
            "name": "my-app",
            "version": "1.0.0",
            "requires": ["textual>=0.80", "typer>=0.12"],
        },
        "textual": {
            "name": "textual",
            "version": "8.2.8",
            "requires": ["rich>=13.0.0", "uninstalled-sub>=2.0"],
        },
        "typer": {
            "name": "typer",
            "version": "0.30.1",
            "requires": ["rich>=12.0.0"],
        },
        "rich": {
            "name": "Rich",
            "version": "15.0.0",
            "requires": ["Pygments>=2.14"],
        },
        "pygments": {
            "name": "Pygments",
            "version": "2.21.1",
            "requires": [],
        },
    }
    graph = build_dependency_graph(distributions)

    # Reverse tree for rich: required by both textual and typer, both required by my-app (diamond)
    rev = graph.get_reverse_tree("rich")
    assert rev.display_name == "Rich"
    assert [c.name for c in rev.children] == ["textual", "typer"]
    assert rev.children[0].constraint == ">=13.0.0"
    assert rev.children[1].constraint == ">=12.0.0"
    assert rev.children[0].children[0].name == "my-app"
    assert rev.children[1].children[0].name == "my-app"

    # Forward tree for textual: rich -> pygments, plus missing sub-dep
    fwd = graph.get_forward_tree("textual")
    assert [c.name for c in fwd.children] == ["rich", "uninstalled-sub"]
    missing_node = fwd.children[1]
    assert missing_node.missing is True
    assert missing_node.version is None
    assert missing_node.constraint == ">=2.0"
    assert fwd.children[0].children[0].name == "pygments"


def test_extra_and_platform_marker_filtering() -> None:
    distributions = {
        "pkg": {
            "name": "pkg",
            "version": "1.0.0",
            "requires": [
                "core-dep>=1.0",
                'pytest>=8.0; extra == "dev"',
                'tomli>=2.0; python_version < "3.11" and extra == "dev"',
                'colorama>=0.4; sys_platform == "win32"',
                'uvloop>=0.19; sys_platform == "linux"',
                'typing-ext>=4.0; python_version < "3.11"',
            ],
        },
        "core-dep": {"name": "core-dep", "version": "1.2.0", "requires": []},
        "pytest": {"name": "pytest", "version": "9.0.0", "requires": []},
        "colorama": {"name": "colorama", "version": "0.4.6", "requires": []},
        "uvloop": {"name": "uvloop", "version": "0.20.0", "requires": []},
    }
    win_py312 = {
        "os_name": "nt",
        "sys_platform": "win32",
        "python_version": "3.12",
        "python_full_version": "3.12.4",
    }
    graph = build_dependency_graph(distributions, environment=win_py312)
    fwd = graph.get_forward_tree("pkg")
    assert [c.name for c in fwd.children] == ["colorama", "core-dep"]
    assert graph.get_reverse_tree("pytest").children == []


def test_cycle_detection() -> None:
    distributions = {
        "alpha": {"name": "alpha", "version": "1.0", "requires": ["beta>=1.0"]},
        "beta": {"name": "beta", "version": "1.0", "requires": ["alpha>=1.0"]},
    }
    graph = build_dependency_graph(distributions)

    fwd = graph.get_forward_tree("alpha")
    assert len(fwd.children) == 1
    beta_node = fwd.children[0]
    assert beta_node.name == "beta"
    assert len(beta_node.children) == 1
    assert beta_node.children[0].name == "alpha"
    assert beta_node.children[0].circular is True
    assert beta_node.children[0].children == []


def test_top_level_package_and_max_depth() -> None:
    distributions = {
        "top": {"name": "top", "version": "1.0", "requires": ["mid"]},
        "mid": {"name": "mid", "version": "1.0", "requires": ["leaf"]},
        "leaf": {"name": "leaf", "version": "1.0", "requires": []},
    }
    graph = build_dependency_graph(distributions)

    assert graph.get_reverse_tree("top").children == []

    shallow = graph.get_forward_tree("top", max_depth=1)
    assert len(shallow.children) == 1
    assert shallow.children[0].name == "mid"
    assert shallow.children[0].truncated is True
    assert shallow.children[0].children == []
