"""Virtual environment detection across Windows and POSIX platforms."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

from pyvessy.core.models import EnvInfo, EnvKind

COMMON_VENV_NAMES = (".venv", "venv", ".env", "env", ".conda")


def is_external_env(env_path: Path, project_root: Path) -> bool:
    """Return True if `env_path` lives outside `project_root`."""
    return project_root.resolve() not in env_path.resolve().parents


def resolve_venv_python(env_dir: Path, is_conda: bool = False) -> Path | None:
    """Return the Python executable inside a virtual or Conda environment, if present."""
    conda = is_conda or (env_dir / "conda-meta").is_dir()
    if os.name == "nt":
        candidates = (
            (
                env_dir / "python.exe",
                env_dir / "Scripts" / "python.exe",
                env_dir / "Scripts" / "python",
                env_dir / "bin" / "python",
                env_dir / "bin" / "python3",
            )
            if conda
            else (
                env_dir / "Scripts" / "python.exe",
                env_dir / "Scripts" / "python",
                env_dir / "bin" / "python",
                env_dir / "bin" / "python3",
                env_dir / "python.exe",
            )
        )
    else:
        candidates = (
            env_dir / "bin" / "python",
            env_dir / "bin" / "python3",
            env_dir / "Scripts" / "python.exe",
            env_dir / "python.exe",
        )

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def read_pyvenv_cfg(env_dir: Path) -> dict[str, str]:
    """Parse key=value pairs from pyvenv.cfg if it exists."""
    cfg_path = env_dir / "pyvenv.cfg"
    if not cfg_path.is_file():
        return {}

    result: dict[str, str] = {}
    try:
        for line in cfg_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            result[key.strip().lower()] = value.strip()
    except OSError:
        return {}
    return result


def probe_python_version(python_exe: Path) -> str | None:
    """Query the exact Python version from an interpreter executable."""
    try:
        proc = subprocess.run(
            [str(python_exe), "-c", "import platform; print(platform.python_version())"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            version = proc.stdout.strip()
            return version or None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _is_poetry_project(project_root: Path) -> bool:
    if (project_root / "poetry.lock").is_file():
        return True
    pyproject = project_root / "pyproject.toml"
    if not pyproject.is_file():
        return False
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        tool_sec = data.get("tool", {})
        return isinstance(tool_sec, dict) and isinstance(tool_sec.get("poetry"), dict)
    except (OSError, tomllib.TOMLDecodeError):
        return False


def _discover_poetry_envs(project_root: Path) -> list[Path]:
    if not _is_poetry_project(project_root):
        return []
    poetry_bin = shutil.which("poetry")
    if not poetry_bin:
        return []
    try:
        proc = subprocess.run(
            [poetry_bin, "env", "list", "--full-path"],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
    except (OSError, subprocess.SubprocessError):
        return []

    found: list[Path] = []
    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.endswith(" (Activated)"):
            line = line[: -len(" (Activated)")].strip()
        env_path = Path(line)
        if env_path.is_dir():
            found.append(env_path)
    return found


def _classify_env(
    env_dir: Path,
    cfg: dict[str, str],
    is_conda: bool = False,
    is_poetry: bool = False,
) -> EnvKind:
    if is_conda or (env_dir / "conda-meta").is_dir():
        return EnvKind.CONDA
    if is_poetry:
        return EnvKind.POETRY
    if "uv" in cfg:
        return EnvKind.UV
    if "poetry" in env_dir.name.lower():
        return EnvKind.POETRY
    if cfg:
        return EnvKind.VENV
    return EnvKind.SYSTEM


def _build_env_info(
    env_dir: Path,
    active_paths: set[Path],
    is_conda: bool = False,
    is_poetry: bool = False,
    display_name: str | None = None,
) -> EnvInfo | None:
    resolved_dir = env_dir.resolve()
    conda_detected = is_conda or (resolved_dir / "conda-meta").is_dir()
    python_exe = resolve_venv_python(resolved_dir, is_conda=conda_detected)
    cfg = read_pyvenv_cfg(resolved_dir)

    if python_exe is None:
        if not cfg and not conda_detected:
            return None
        # Broken venv (has pyvenv.cfg or conda-meta but missing interpreter)
        placeholder = resolved_dir / (
            "python.exe"
            if (conda_detected and os.name == "nt")
            else ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        return EnvInfo(
            name=display_name or resolved_dir.name,
            path=resolved_dir,
            python_executable=placeholder,
            python_version=cfg.get("version_info") or cfg.get("version"),
            kind=_classify_env(
                resolved_dir, cfg, is_conda=conda_detected, is_poetry=is_poetry
            ),
            is_active=resolved_dir in active_paths,
            is_broken=True,
        )

    version = cfg.get("version_info") or cfg.get("version") or probe_python_version(python_exe)
    if version and " " in version:
        version = version.split()[0]

    return EnvInfo(
        name=display_name or resolved_dir.name,
        path=resolved_dir,
        python_executable=python_exe,
        python_version=version,
        kind=_classify_env(
            resolved_dir, cfg, is_conda=conda_detected, is_poetry=is_poetry
        ),
        is_active=resolved_dir in active_paths,
        is_broken=False,
    )


def detect_environments(project_root: Path) -> list[EnvInfo]:
    """Detect active, project-local, Poetry, and Conda/Mamba Python environments."""
    root = project_root.resolve()
    is_poetry_proj = _is_poetry_project(root)
    active_paths: set[Path] = set()

    for var in ("VIRTUAL_ENV", "CONDA_PREFIX"):
        val = os.environ.get(var)
        if val:
            active_paths.add(Path(val).resolve())

    if sys.prefix != sys.base_prefix:
        active_paths.add(Path(sys.prefix).resolve())

    envs_by_path: dict[Path, EnvInfo] = {}

    def _add_candidate(
        candidate_dir: Path,
        is_conda: bool = False,
        is_poetry: bool = False,
        display_name: str | None = None,
    ) -> None:
        if not candidate_dir.is_dir():
            return
        resolved = candidate_dir.resolve()
        if resolved in envs_by_path:
            existing = envs_by_path[resolved]
            if is_conda or (resolved / "conda-meta").is_dir():
                existing.kind = EnvKind.CONDA
            elif is_poetry and existing.kind == EnvKind.VENV:
                existing.kind = EnvKind.POETRY
            if display_name and existing.name == resolved.name:
                existing.name = display_name
            return
        info = _build_env_info(
            resolved,
            active_paths,
            is_conda=is_conda,
            is_poetry=is_poetry,
            display_name=display_name,
        )
        if info is not None:
            envs_by_path[resolved] = info

    # 1. Active environment from shell
    if venv_env := os.environ.get("VIRTUAL_ENV"):
        _add_candidate(Path(venv_env))
    if conda_env := os.environ.get("CONDA_PREFIX"):
        conda_default = os.environ.get("CONDA_DEFAULT_ENV", "").strip()
        conda_name = (
            conda_default
            if conda_default and os.sep not in conda_default and "/" not in conda_default
            else None
        )
        _add_candidate(Path(conda_env), is_conda=True, display_name=conda_name)

    # 2. Poetry environments (associated via `poetry env list --full-path`)
    for poetry_env in _discover_poetry_envs(root):
        _add_candidate(poetry_env, is_poetry=True)

    # 3. Common project-local venv / conda directories
    for name in COMMON_VENV_NAMES:
        cand = root / name
        in_project_poetry = (
            is_poetry_proj
            and cand.name == ".venv"
            and "uv" not in read_pyvenv_cfg(cand)
            and not (cand / "conda-meta").is_dir()
        )
        _add_candidate(cand, is_poetry=in_project_poetry)

    # 4. Any immediate subdirectory with pyvenv.cfg or conda-meta/
    try:
        for child in root.iterdir():
            if not child.is_dir():
                continue
            if (child / "conda-meta").is_dir():
                _add_candidate(child, is_conda=True)
            elif (child / "pyvenv.cfg").is_file():
                _add_candidate(child)
    except OSError:
        pass

    envs = list(envs_by_path.values())
    # Sort: active first, then project-local before external, then by name
    envs.sort(
        key=lambda e: (
            not e.is_active,
            e.path.parent != root,
            e.name.lower(),
        )
    )
    return envs


def read_pinned_python_version(project_root: Path) -> str | None:
    """Read the pinned Python version from .python-version, ignoring blanks/comments."""
    pin_file = project_root / ".python-version"
    if not pin_file.is_file():
        return None
    try:
        for raw_line in pin_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if line:
                return line
    except OSError:
        return None
    return None


def python_version_matches(actual: str | None, pinned: str | None) -> bool:
    """Compare an interpreter version against a .python-version pin using dot segments."""
    if not actual or not pinned:
        return False
    actual_parts = actual.strip().split(".")
    pinned_parts = pinned.strip().split(".")
    if len(actual_parts) < len(pinned_parts):
        return False
    return actual_parts[: len(pinned_parts)] == pinned_parts


def format_size(num_bytes: int | None) -> str:
    """Format a byte count into a compact human-readable string."""
    if num_bytes is None:
        return ""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024**2:
        return f"{num_bytes / 1024:.0f} KB"
    if num_bytes < 1024**3:
        return f"{num_bytes / (1024**2):.0f} MB"
    return f"{num_bytes / (1024**3):.1f} GB"


def _is_reparse_point(entry: os.DirEntry[str]) -> bool:
    if os.name != "nt":
        return False
    try:
        st = entry.stat(follow_symlinks=False)
        attrs = getattr(st, "st_file_attributes", 0)
        return bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return True


def get_directory_size(path: Path) -> int:
    """Compute total size of regular files under path without following symlinks/junctions."""
    if not path.is_dir():
        return 0

    total = 0
    stack: list[Path] = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_symlink() or _is_reparse_point(entry):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except (PermissionError, FileNotFoundError, OSError):
                        continue
        except (PermissionError, FileNotFoundError, OSError):
            continue
    return total
