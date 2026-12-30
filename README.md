<div align="center">
<pre>
▓▀■ ▀███▄ █▀■  ████ █▀■  ████ ▓▀■ ▀███▄ █▀■ ▀████ █▀■ ▀████ █▀■  ████
▒███ █░██ ▒███ ░███ ▒███ ░███ ▒███ ████ ▒███ ░███ ▒███ ░███ ▒███ ░███
░██░ ███▀ ▀██░ ████ ░██░ ████ ░██░ ▄ ▀▓ ███░▄▄▄▄▄ ███░▄▄▄▄▄ ▀██░ ████
█▓▀▀▀▀▀       ▀▀██▓ █▓▀▀ ▀██▓ █▓▀▀▀▓         ▀██▓      ▀██▓     ▀▀██▓
▀▄█░       ▄▄░ █▄▀█ ▀▄█░ █▄▀█ ▀▄█░   ▄▄ ▀▄█░ █▄▀█ ▀▄█░ █▄▀█  ▄▄░ █▄▀█
███▒      ███▒ ▓██▄ ███▒ ▓██▄ ███▒ █▓██ ███▒ ▓██▄ ███▒ ▓██▄ ███▒ ▓██▄
███▓      ███▓ ████ ▀██▓ ███▀ ███▓ ████ ███▓ ████ ███▓ ████ ███▓ ████
▀▀▀▀      ▀▀▀▀▀▀▀▀▀   ▀▀▀▀▀    ▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀ ▀▀▀▀▀▀▀▀▀ ▀▀▀▀▀▀▀▀▀
</pre>
</div>

<p align="center">
  <a href="https://www.python.org/">
    <img alt="Python >=3.11" src="https://shieldcn.dev/badge/python-%3E%3D3.11-3776ab.svg?variant=secondary&size=xs&logo=python" />
  </a>
  <a href="https://docs.astral.sh/uv/">
    <img alt="Powered by uv" src="https://shieldcn.dev/badge/powered%20by-uv-261230.svg?variant=secondary&size=xs&logo=uv" />
  </a>
  <a href="https://textual.textualize.io/">
    <img alt="Built with Textual" src="https://shieldcn.dev/badge/TUI-Textual-7c3aed.svg?variant=secondary&size=xs" />
  </a>
  <a href="https://github.com/SezarTheGreat/PyVessy/stargazers">
    <img alt="GitHub stars" src="https://shieldcn.dev/github/stars/SezarTheGreat/PyVessy.svg?variant=secondary&size=xs" />
  </a>
  <a href="https://github.com/SezarTheGreat/PyVessy/commits/main">
    <img alt="Last commit" src="https://shieldcn.dev/github/last-commit/SezarTheGreat/PyVessy.svg?variant=secondary&size=xs" />
  </a>
  <a href="LICENSE">
    <img alt="MIT License" src="https://shieldcn.dev/badge/license-MIT-22c55e.svg?variant=secondary&size=xs" />
  </a>
</p>

**PyVessy** (`pyvessy` / `pvs`) is a `lazygit`-style interactive TUI and CLI dashboard for Python virtual environments, live AST dependency tracking, PyPI package browsing, security auditing, and global Python version management—powered by `uv` and Textual.

<p align="center">
  <img src="docs/assets/demo.svg" alt="PyVessy TUI Preview" width="880" />
</p>

---

## Why PyVessy?

| Area | What it does |
| :--- | :--- |
| **Live AST Dependency Radar** | Scans project source files via `ast` and classifies every dependency into 5 states: `SYNCED`, `MISSING`, `UNDECLARED`, `UNUSED`, and `IGNORED`. Maps import aliases (e.g., `PIL` → `pillow`), tracks exact `file:line` import locations, watches file changes via `watchfiles`, and survives syntax errors without aborting the scan. |
| **Multi-Tool Environment Discovery** | Detects `uv`, standard `.venv`/`venv`, Conda/Mamba, and Poetry environments (plus system interpreters). Computes directory sizes asynchronously and blocks accidental deletion of external Conda/Poetry environments outside the project root. |
| **Global Python Version Manager** | Wraps `uv python` to list installed and downloadable interpreters, install standalone builds (including to custom directories persisted in `~/.config/pyvessy/config.toml`), upgrade/uninstall `uv`-managed versions, pin project versions (`.python-version`), and set global defaults. |
| **Built-in PyPI Browser & Async Queue** | Caches the PEP 691 Simple index locally for fast offline-friendly fuzzy search. Executes `uv add`, `uv pip install`, Python installs, and direct `.whl` streaming downloads in a bounded `asyncio` queue (`max_concurrency=2`) with byte progress, speed/ETA tracking, and SHA-256 verification. |
| **Health, Security & Bloat Diagnostics** | Audits installed packages against **OSV.dev** CVEs, detects broken requirements via `uv pip check`, scans `.dist-info/METADATA` licenses (flagging `COPYLEFT` and `UNKNOWN`), highlights outdated packages (`↑`), reports per-package disk sizes, and renders interactive `Required By` / `Depends On` dependency trees. |
| **High-Trust QoL Workflows** | Supports multi-select (`Space`) bulk actions, `uv --dry-run` diff preview modals before upgrades/uninstalls, session rollback (`z`) from `uv pip freeze` snapshots (stack depth 10), column sorting (`S`), live filtering (`/`), and context-aware clipboard yank (`y`). |

---

## Installation & Quick Start

### Prerequisites

- **Python `>=3.11`**
- **[`uv`](https://docs.astral.sh/uv/getting-started/installation/)** on `PATH` (required for environment management, Python downloads, caching, syncing, and installs)

### Install

**Homebrew (macOS & Linux):**

```bash
brew install SezarTheGreat/tap/pyvessy
```

**Scoop (Windows):**

```powershell
scoop bucket add pyvessy https://github.com/SezarTheGreat/scoop-bucket
scoop install pyvessy
```

**Winget (Windows):**

```powershell
winget install SezarTheGreat.PyVessy
```

**PyPI (`uv` / `pip`):**

```bash
uv tool install pyvessy
# or
pip install pyvessy
```

**From source with `uv`:**

```bash
# Directly from GitHub
uv tool install git+https://github.com/SezarTheGreat/PyVessy.git

# Or editable from a local clone
git clone https://github.com/SezarTheGreat/PyVessy.git
cd PyVessy
uv tool install -e .
```

### Launch

Both `pyvessy` and the short alias `pvs` launch the interactive TUI:

```bash
# Open in the current directory
pyvessy
# or
pyc

# Target a specific project root
pyvessy --path /path/to/project
pyc -p ../my-service
```

---

## TUI Architecture (Windows & Tabs)

PyVessy follows a `lazygit`-inspired split layout with numbered panels and underline tabs.

| Window | Tabs | Purpose |
| :--- | :--- | :--- |
| **`[0] PyVessy`** | *(toggleable)* | Compact status box in the left column; pressing `0` toggles the ASCII intro banner in the Command Log slot. |
| **`[1] Context`** | `Environments` · `Manifests` · `Cache` | Switch/inspect/create/delete virtual environments, check manifest status (`pyproject.toml`, `requirements.txt`, `uv.lock`, `.pyvessy.toml`, `.python-version`), and inspect/prune/clean the `uv` cache. |
| **`[2] Runtime`** | `Python Versions` · `Project` | Manage local, `uv`-managed, global, and downloadable Python versions; view project metadata (`requires-python`, `.python-version` mismatch warnings, active env, `uv` version, outdated check setting). |
| **`[3] Packages`** | `Dependencies` · `Search PyPI` · `Audit` · `Tree` · `Queue` | Inspect AST-synced dependencies, search PyPI with live metadata previews, review OSV CVEs / `uv pip check` conflicts / licenses, browse dependency trees, and monitor background downloads. |
| **Command Log** | *(toggleable)* | Streams live `uv` subprocess output and audit logs at the bottom of the screen (`l`). |

---

## Complete Keybindings Reference

All bindings below are verified directly against `src/pyvessy/tui/`.

### Global Navigation

| Key | Action |
| :--- | :--- |
| `1` / `2` / `3` | Jump to `[1] Context`, `[2] Runtime`, or `[3] Packages` |
| `Tab` / `Shift+Tab` | Cycle active panel (inside the Dependency Tree modal, toggles mode) |
| `[` / `]` | Switch to previous / next tab inside the focused panel |
| `j` / `k` or `↑` / `↓` | Move cursor down / up |
| `0` | Toggle `[0] PyVessy` intro banner |
| `l` | Toggle Command Log drawer |
| `Q` | Jump to `[3] Packages` → `Queue` tab |
| `z` | Undo last upgrade/uninstall via `uv pip freeze` snapshot |
| `y` | Context-aware copy (activate command, `uv add ...`, or Audit CVE URL/conflict) |
| `r` | Refresh project snapshot |
| `?` | Open keybinding help modal |
| `Esc` | Close intro banner, exit `Search PyPI` back to `Dependencies`, clear filter, or hide log |
| `q` | Quit PyVessy |

### Panel `[1]` Context

| Tab | Key | Action |
| :--- | :--- | :--- |
| **Environments** | `Enter` | Inspect highlighted environment |
| **Environments** | `n` | Create a new virtual environment (`uv venv`) |
| **Environments** | `d` | Delete highlighted environment (blocks external Conda/Poetry envs) |
| **Environments** | `a` | Spawn an activated subshell (prints hook command for Conda) |
| **Environments** | `c` | Copy shell activation command |
| **Environments** | `C` | Jump to `Cache` tab |
| **Cache** | `1` / `Enter` | Prune unused cache entries (`uv cache prune`) |
| **Cache** | `2` / `Enter` | Clean entire cache (`uv cache clean`) |

### Panel `[2]` Runtime

| Key | Action |
| :--- | :--- |
| `i` | Open Python Download modal (default or custom directory, enqueued in background) |
| `p` | Toggle showing downloadable Python versions from `uv` |
| `P` | Pin highlighted version to `.python-version` (`uv python pin`) |
| `G` | Set highlighted version as global default |
| `U` | Upgrade highlighted `uv`-managed Python version |
| `x` | Uninstall highlighted `uv`-managed Python version (with confirmation) |

### Panel `[3]` Packages

<details open>
<summary><strong>Tab-by-tab bindings</strong></summary>

| Tab | Key | Action |
| :--- | :--- | :--- |
| **Dependencies** | `Enter` | Open package details & PyPI version picker modal |
| **Dependencies** | `/` | Open live filter bar (matches package, status, conflict, vuln, outdated, imports) |
| **Dependencies** | `Space` | Toggle row selection for bulk actions and advance cursor |
| **Dependencies** | `S` | Cycle sort order: `Status` → `Name` → `Size` → `Outdated` |
| **Dependencies** | `i` | Install package(s) (pre-fills highlighted `MISSING` package) |
| **Dependencies** | `u` | Upgrade highlighted/selected package(s) with dry-run diff preview |
| **Dependencies** | `x` | Uninstall highlighted/selected package(s) with dry-run diff preview |
| **Dependencies** | `d` | Declare `UNDECLARED` package(s) in project manifest |
| **Dependencies** | `I` | Toggle `UNUSED` / `IGNORED` status in `.pyvessy.toml` |
| **Dependencies** | `A` | Jump to `Audit` tab and run OSV.dev vulnerability scan |
| **Dependencies** | `t` | Open `Tree` tab for highlighted installed package |
| **Dependencies** | `e` | Open Manifest & Sync modal |
| **Dependencies** | `s` | Jump to `Search PyPI` tab |
| **Search PyPI** | `a` | Enqueue `uv add <package>` *(when results list is focused)* |
| **Search PyPI** | `i` | Enqueue `uv pip install <package>` *(when results list is focused)* |
| **Search PyPI** | `w` | Enqueue `.whl` download with SHA-256 verification *(when results list is focused)* |
| **Search PyPI** | `R` | Force-refresh local PEP 691 PyPI index *(when results list is focused)* |
| **Audit** | `A` | Re-run OSV.dev vulnerability audit |
| **Audit** | `y` | Copy first advisory URL (or first dependency conflict message) |
| **Tree** | `v` | Toggle between `Required By` (reverse) and `Depends On` (forward) |
| **Tree** | `r` / `f` | Switch directly to `Required By` (`r`) or `Depends On` (`f`) |
| **Queue** | `x` | Cancel queued/running task |
| **Queue** | `c` | Clear completed/failed/cancelled tasks |

</details>

### Modals

| Modal | Key | Action |
| :--- | :--- | :--- |
| **Package Version Picker** (`Enter`) | `Enter` | Install highlighted version into target environment |
| | `d` | Install and pin highlighted version |
| | `/` | Filter release versions |
| | `p` | Toggle pre-releases |
| | `y` | Copy first `file:line` import location |
| | `Esc` / `q` | Close modal |
| **Manifest & Sync** (`e`) | `1` / `Enter` | Sync environment (`uv sync` or `uv pip install -r requirements.txt`) |
| | `2` | Export `requirements.txt` (`uv export --no-hashes` or `uv pip freeze`) |
| | `3` | Update `uv.lock` (`uv lock`) |
| | `Esc` / `q` | Close modal |
| **Python Download** (`i` in Runtime) | `Enter` | Validate directory and enqueue Python install |
| | `Esc` | Cancel |
| **Dry-Run Diff Preview** | `y` / `Enter` | Confirm and execute mutation |
| | `n` / `Esc` | Cancel |

---

## CLI Reference

When invoked without a subcommand, `pyvessy` (or `pyc`) opens the TUI.

### Options

| Command / Flag | Description |
| :--- | :--- |
| `pyvessy` / `pyc` | Launch the interactive TUI for the current directory. |
| `--path`, `-p <dir>` | Project root directory (defaults to `.`). |
| `--version`, `-V` | Print the installed `pyvessy` version and exit. |

### `pyvessy inspect`

Run a non-interactive snapshot of environments, Python versions, and AST dependency status:

| Flag | Description |
| :--- | :--- |
| `--path`, `-p <dir>` | Project root directory to inspect (defaults to `.`). |
| `--env`, `-e <dir>` | Specific virtual environment path to inspect against. |
| `--json` | Output the full `ProjectSnapshot` as JSON. |
| `--all-pythons` | Include downloadable Python versions from `uv`. |

```bash
# Pretty table summary
pyvessy inspect

# Inspect another project against a specific environment
pyc inspect --path ../api --env ../api/.venv

# Machine-readable JSON output for CI/scripts
pyvessy inspect --json --all-pythons > snapshot.json
```

---

## Configuration

### Project Config (`.pyvessy.toml` or `[tool.pyvessy]`)

PyVessy checks `.pyvessy.toml` in the project root first, then falls back to `[tool.pyvessy]` in `pyproject.toml`. Toggling an unused package with `I` writes directly to `.pyvessy.toml` (seeding from `[tool.pyvessy]` if creating the file for the first time).

```toml
# .pyvessy.toml (or place under [tool.pyvessy] in pyproject.toml)

# Canonicalized package names ignored when reported as UNUSED
ignore_unused = ["pytest", "ruff", "python-dotenv"]

# Extra directory names or glob patterns to skip during AST scanning
ignore_dirs = ["migrations", "generated", "scripts/scratch"]

# Check PyPI for newer installed package versions (default: true)
check_outdated = true
```

### User Config (`~/.config/pyvessy/config.toml`)

Custom Python download directories configured from the `[2] Runtime` download modal (`i`) are persisted under `[python]`:

```toml
[python]
default_download_dir = "/path/to/pythons"
custom_dirs = ["/path/to/pythons"]
```

---

## Project Architecture & Development

`pyvessy.core` contains all environment discovery, AST scanning, PyPI/OSV networking, `uv` subprocess wrappers, and snapshot models with zero Textual dependencies. `pyvessy.tui` consumes those modules through background Textual workers so the UI stays responsive during network and subprocess operations.

```text
src/pyvessy/
├── __init__.py
├── __main__.py
├── cli.py                  # Typer CLI entry point (`pyvessy` / `pyc`)
├── core/                   # Framework-agnostic engine
│   ├── ast_scanner.py      # AST import scanner + file:line location tracking
│   ├── auditor.py          # `uv pip check` conflicts + .dist-info license scanner
│   ├── config.py           # `.pyvessy.toml` / `[tool.pyvessy]` loader & writer
│   ├── dep_tree.py         # Forward & reverse dependency graph builder
│   ├── download_manager.py # Bounded asyncio queue (uv add/install/python + .whl streaming)
│   ├── env_detector.py     # uv, venv, Conda/Mamba, Poetry discovery & disk sizing
│   ├── env_manager.py      # uv subprocess wrappers, dry-run diffs, freeze/restore, cache
│   ├── history.py          # Session undo stack
│   ├── models.py           # Shared dataclasses & enums
│   ├── pkg_inspector.py    # Installed metadata & import-name mapping
│   ├── pypi_client.py      # PyPI release listing & outdated checks
│   ├── pypi_index.py       # Local PEP 691 index cache & fuzzy search
│   ├── python_manager.py   # Global Python version manager & user config
│   ├── python_versions.py  # Installed/downloadable Python discovery
│   ├── size_calculator.py  # Per-package disk size calculation
│   ├── snapshot.py         # Full ProjectSnapshot orchestrator
│   ├── vuln_auditor.py     # OSV.dev batch CVE auditor
│   └── watcher.py          # watchfiles async change stream
└── tui/                    # Textual application
    ├── app.py              # PyvessyApp, global bindings, worker orchestration
    ├── clipboard.py
    ├── diff_preview_modal.py
    ├── intro_panel.py
    ├── pypi_browser_modal.py
    ├── python_download_modal.py
    ├── queue_drawer.py
    ├── styles.tcss
    ├── terminal_title.py
    ├── screens/
    │   └── modals.py       # Input, CreateVenv, Confirm, Help modals
    └── widgets/
        ├── cache_modal.py
        ├── command_log.py
        ├── deps_panel.py
        ├── env_panel.py
        ├── footer_bar.py
        ├── header_bar.py
        ├── python_panel.py
        ├── sync_modal.py
        ├── tree_modal.py
        └── version_modal.py
```

### Local Development & Tests

```bash
git clone https://github.com/SezarTheGreat/PyVessy.git
cd PyVessy

# Install dependencies including dev tools (pytest, pytest-asyncio)
uv sync --extra dev

# Run the test suite
pytest -v
```

---

## Contributing & License

Issues and pull requests are welcome at [github.com/SezarTheGreat/PyVessy](https://github.com/SezarTheGreat/PyVessy). When changing TUI bindings or CLI options, include matching test coverage under `tests/`.

Released under the [MIT License](LICENSE).
