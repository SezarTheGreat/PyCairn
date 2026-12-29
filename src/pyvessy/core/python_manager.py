"""Global Python version manager and custom-directory downloader powered by `uv`."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pyvessy.core.env_manager import CommandResult, OutputCallback, _emit
from pyvessy.core.models import PythonVersionInfo
from pyvessy.core.python_versions import _compatible_arches


@dataclass(slots=True)
class PythonUserConfig:
    """Persistent user-level Python download settings (`~/.config/pyvessy/config.toml`)."""

    default_download_dir: Path | None = None
    custom_dirs: list[Path] = field(default_factory=list)


def get_user_config_path() -> Path:
    """Return path to the user-level PyVessy config file."""
    return Path.home() / ".config" / "pyvessy" / "config.toml"


def load_python_user_config() -> PythonUserConfig:
    """Load `[python]` settings from `~/.config/pyvessy/config.toml`."""
    cfg_path = get_user_config_path()
    if not cfg_path.is_file():
        return PythonUserConfig()
    try:
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return PythonUserConfig()

    py_sec = data.get("python")
    if not isinstance(py_sec, dict):
        return PythonUserConfig()

    raw_default = py_sec.get("default_download_dir")
    default_dir = Path(os.path.expandvars(os.path.expanduser(raw_default))) if isinstance(raw_default, str) and raw_default.strip() else None

    custom_dirs: list[Path] = []
    seen: set[str] = set()
    raw_custom = py_sec.get("custom_dirs")
    if isinstance(raw_custom, list):
        for item in raw_custom:
            if not isinstance(item, str) or not item.strip():
                continue
            p = Path(os.path.expandvars(os.path.expanduser(item.strip())))
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                custom_dirs.append(p)

    return PythonUserConfig(default_download_dir=default_dir, custom_dirs=custom_dirs)


def _dump_simple_toml(data: dict[str, Any]) -> str:
    """Serialize simple flat/one-level-nested TOML dicts safely."""
    lines: list[str] = []
    tables: list[tuple[str, dict[str, Any]]] = []
    for k, v in data.items():
        if isinstance(v, dict):
            tables.append((k, v))
        else:
            lines.append(f"{k} = {json.dumps(v)}")
    for tbl_name, tbl_data in tables:
        if lines:
            lines.append("")
        lines.append(f"[{tbl_name}]")
        for k, v in tbl_data.items():
            lines.append(f"{k} = {json.dumps(v)}")
    return "\n".join(lines) + "\n"


def save_python_custom_dir(target_dir: Path, set_as_default: bool = False) -> Path:
    """Persist a custom Python install directory into `~/.config/pyvessy/config.toml`."""
    cfg_path = get_user_config_path()
    data: dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            loaded = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, tomllib.TOMLDecodeError):
            data = {}

    py_sec = data.get("python")
    if not isinstance(py_sec, dict):
        py_sec = {}
        data["python"] = py_sec

    resolved_str = str(target_dir)
    existing_custom = py_sec.get("custom_dirs")
    custom_list: list[str] = (
        [str(x) for x in existing_custom if isinstance(x, str) and x.strip()]
        if isinstance(existing_custom, list)
        else []
    )
    if resolved_str not in custom_list:
        custom_list.append(resolved_str)
    py_sec["custom_dirs"] = custom_list

    if set_as_default:
        py_sec["default_download_dir"] = resolved_str

    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(_dump_simple_toml(data), encoding="utf-8")
    return cfg_path


def validate_download_dir(raw_path: str) -> tuple[Path | None, str]:
    """Validate and classify a user-entered Python download directory path."""
    cleaned = raw_path.strip()
    if not cleaned:
        return None, "Using uv default directory"
    if any(ch in cleaned for ch in ("\x00", "<", ">", "|", "?", "*")):
        return None, "Invalid path characters"
    expanded = os.path.expandvars(os.path.expanduser(cleaned))
    try:
        path = Path(expanded)
        if path.exists():
            if path.is_dir():
                return path, "Exists"
            return None, "Invalid path (is a file)"
        return path, "Will create directory"
    except OSError:
        return None, "Invalid path"


async def _run_uv_env(
    args: list[str],
    cwd: Path | None = None,
    extra_env: dict[str, str] | None = None,
    on_output: OutputCallback | None = None,
) -> tuple[CommandResult, str]:
    uv_bin = shutil.which("uv")
    if not uv_bin:
        msg = "[error] `uv` executable not found on PATH."
        await _emit(on_output, msg)
        return CommandResult(command=["uv", *args], returncode=127), msg

    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)

    cmd = [uv_bin, *args]
    await _emit(on_output, f"$ uv {' '.join(args)}")
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd or Path.cwd()),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    lines: list[str] = []
    if proc.stdout is not None:
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
            text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if text:
                lines.append(text)
                await _emit(on_output, text)
    rc = await proc.wait()
    await _emit(on_output, "[done]" if rc == 0 else f"[failed (exit {rc})]")
    return CommandResult(command=cmd, returncode=rc), "\n".join(lines)


async def get_default_python_dir() -> Path | None:
    """Return `uv python dir` asynchronously."""
    uv_bin = shutil.which("uv")
    if not uv_bin:
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            uv_bin,
            "python",
            "dir",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await proc.communicate()
    except OSError:
        return None
    if proc.returncode != 0 or not stdout:
        return None
    text = stdout.decode("utf-8", errors="replace").strip()
    return Path(text) if text else None


async def list_python_versions_async(
    include_downloadable: bool = True,
    extra_dirs: list[Path] | None = None,
) -> list[PythonVersionInfo]:
    """List Python versions from `uv` default dir plus any custom `extra_dirs`."""
    uv_bin = shutil.which("uv")
    if not uv_bin:
        return []

    default_dir = await get_default_python_dir()
    cfg = load_python_user_config()
    scan_dirs: list[Path | None] = [None]
    for d in (extra_dirs if extra_dirs is not None else cfg.custom_dirs):
        if d.is_dir():
            scan_dirs.append(d)

    allowed_arches = _compatible_arches()
    by_identity: dict[tuple[str, str, bool, str], PythonVersionInfo] = {}

    for custom_dir in scan_dirs:
        args = ["python", "list", "--output-format", "json"]
        if not include_downloadable:
            args.append("--only-installed")
        extra_env = {"UV_PYTHON_INSTALL_DIR": str(custom_dir)} if custom_dir else None
        res, out = await _run_uv_env(args, extra_env=extra_env)
        if res.returncode != 0 or not out.strip():
            continue
        try:
            raw_items = json.loads(out)
        except json.JSONDecodeError:
            continue

        for item in raw_items:
            arch = str(item.get("arch") or "").lower()
            if arch not in allowed_arches:
                continue
            variant = str(item.get("variant") or "default").lower()
            if variant not in {"default", ""}:
                continue
            key = str(item.get("key", ""))
            version = str(item.get("version", ""))
            implementation = str(item.get("implementation", "cpython"))
            raw_path = item.get("path")
            path = Path(raw_path) if raw_path else None
            installed = path is not None
            path_str = str(path).lower() if path else ""
            managed_by_uv = ("uv\\python" in path_str) or ("uv/python" in path_str) or (custom_dir is not None and installed)
            is_custom = custom_dir is not None and installed
            if default_dir and path and is_custom:
                try:
                    is_custom = default_dir.resolve() not in path.resolve().parents
                except OSError:
                    pass

            dedup_key = (version, implementation, installed, str(custom_dir or ""))
            by_identity[dedup_key] = PythonVersionInfo(
                key=key,
                version=version,
                implementation=implementation,
                path=path,
                installed=installed,
                managed_by_uv=managed_by_uv,
                is_custom_dir=is_custom,
                install_dir=custom_dir,
            )

    return list(by_identity.values())


async def install_python(
    version: str,
    target_dir: Path | None = None,
    set_default_shim: bool = False,
    set_as_default_dir: bool = False,
    cwd: Path | None = None,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Install a Python version via `uv python install`, optionally into a custom directory."""
    extra_env: dict[str, str] | None = None
    if target_dir is not None:
        resolved, status = validate_download_dir(str(target_dir))
        if resolved is None:
            await _emit(on_output, f"[error] Invalid download directory: {status}")
            return CommandResult(command=["uv", "python", "install", version], returncode=1)
        resolved.mkdir(parents=True, exist_ok=True)
        extra_env = {"UV_PYTHON_INSTALL_DIR": str(resolved)}
        save_python_custom_dir(resolved, set_as_default=set_as_default_dir)

    args = ["python", "install", version]
    if set_default_shim:
        args.append("--default")
    res, _ = await _run_uv_env(args, cwd=cwd, extra_env=extra_env, on_output=on_output)
    return res


async def upgrade_python(
    version: str,
    install_dir: Path | None = None,
    cwd: Path | None = None,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Upgrade a `uv`-managed Python version."""
    extra_env = {"UV_PYTHON_INSTALL_DIR": str(install_dir)} if install_dir else None
    res, _ = await _run_uv_env(
        ["python", "upgrade", version],
        cwd=cwd,
        extra_env=extra_env,
        on_output=on_output,
    )
    return res


async def uninstall_python(
    version: str,
    install_dir: Path | None = None,
    is_managed: bool = True,
    cwd: Path | None = None,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Uninstall a `uv`-managed Python version (refuses non-managed interpreters)."""
    if not is_managed:
        await _emit(
            on_output,
            f"[error] Refusing to uninstall non-uv-managed Python {version}.",
        )
        return CommandResult(command=["uv", "python", "uninstall", version], returncode=1)

    extra_env = {"UV_PYTHON_INSTALL_DIR": str(install_dir)} if install_dir else None
    res, _ = await _run_uv_env(
        ["python", "uninstall", version],
        cwd=cwd,
        extra_env=extra_env,
        on_output=on_output,
    )
    return res


async def set_global_python(
    version: str,
    cwd: Path | None = None,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Pin the global default Python version via `uv python pin --global`."""
    res, _ = await _run_uv_env(
        ["python", "pin", "--global", version],
        cwd=cwd,
        on_output=on_output,
    )
    return res
