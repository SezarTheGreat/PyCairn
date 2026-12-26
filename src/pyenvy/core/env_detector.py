"""Virtual environment detection across Windows and POSIX platforms."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from pyenvy.core.models import EnvInfo, EnvKind

COMMON_VENV_NAMES = (".venv", "venv", ".env", "env")


def resolve_venv_python(env_dir: Path) -> Path | None:
    """Return the Python executable inside a virtual environment, if present."""
    if os.name == "nt":
        candidates = (
            env_dir / "Scripts" / "python.exe",
            env_dir / "Scripts" / "python",
            env_dir / "bin" / "python",
            env_dir / "bin" / "python3",
        )
    else:
        candidates = (
            env_dir / "bin" / "python",
            env_dir / "bin" / "python3",
            env_dir / "Scripts" / "python.exe",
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


def _classify_env(env_dir: Path, cfg: dict[str, str], is_conda: bool = False) -> EnvKind:
    if is_conda or (env_dir / "conda-meta").is_dir():
        return EnvKind.CONDA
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
) -> EnvInfo | None:
    resolved_dir = env_dir.resolve()
    python_exe = resolve_venv_python(resolved_dir)
    cfg = read_pyvenv_cfg(resolved_dir)

    if python_exe is None:
        if not cfg:
            return None
        # Broken venv (has pyvenv.cfg but missing interpreter)
        placeholder = resolved_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        return EnvInfo(
            name=resolved_dir.name,
            path=resolved_dir,
            python_executable=placeholder,
            python_version=cfg.get("version_info") or cfg.get("version"),
            kind=_classify_env(resolved_dir, cfg, is_conda=is_conda),
            is_active=resolved_dir in active_paths,
            is_broken=True,
        )

    version = cfg.get("version_info") or cfg.get("version") or probe_python_version(python_exe)
    if version and " " in version:
        version = version.split()[0]

    return EnvInfo(
        name=resolved_dir.name,
        path=resolved_dir,
        python_executable=python_exe,
        python_version=version,
        kind=_classify_env(resolved_dir, cfg, is_conda=is_conda),
        is_active=resolved_dir in active_paths,
        is_broken=False,
    )


def detect_environments(project_root: Path) -> list[EnvInfo]:
    """Detect active and project-local Python virtual environments."""
    root = project_root.resolve()
    active_paths: set[Path] = set()

    for var in ("VIRTUAL_ENV", "CONDA_PREFIX"):
        val = os.environ.get(var)
        if val:
            active_paths.add(Path(val).resolve())

    if sys.prefix != sys.base_prefix:
        active_paths.add(Path(sys.prefix).resolve())

    seen_dirs: set[Path] = set()
    envs: list[EnvInfo] = []

    def _add_candidate(candidate_dir: Path, is_conda: bool = False) -> None:
        if not candidate_dir.is_dir():
            return
        resolved = candidate_dir.resolve()
        if resolved in seen_dirs:
            return
        info = _build_env_info(resolved, active_paths, is_conda=is_conda)
        if info is not None:
            seen_dirs.add(resolved)
            envs.append(info)

    # 1. Active environment from shell
    if venv_env := os.environ.get("VIRTUAL_ENV"):
        _add_candidate(Path(venv_env))
    if conda_env := os.environ.get("CONDA_PREFIX"):
        _add_candidate(Path(conda_env), is_conda=True)

    # 2. Common project-local venv directories
    for name in COMMON_VENV_NAMES:
        _add_candidate(root / name)

    # 3. Any immediate subdirectory with pyvenv.cfg
    try:
        for child in root.iterdir():
            if child.is_dir() and (child / "pyvenv.cfg").is_file():
                _add_candidate(child)
    except OSError:
        pass

    # Sort: active first, then project-local before external, then by name
    envs.sort(
        key=lambda e: (
            not e.is_active,
            e.path.parent != root,
            e.name.lower(),
        )
    )
    return envs
