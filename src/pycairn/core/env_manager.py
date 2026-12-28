"""Async environment and package management powered by `uv`."""

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from pycairn.core.env_detector import get_directory_size, is_external_env
from pycairn.core.models import EnvKind

OutputCallback = Callable[[str], Awaitable[None] | None]


@dataclass(slots=True)
class CommandResult:
    """Result of an async management command."""

    command: list[str]
    returncode: int


async def _emit(callback: OutputCallback | None, line: str) -> None:
    if callback is None:
        return
    res = callback(line)
    if asyncio.iscoroutine(res):
        await res


async def run_uv_command(
    args: list[str],
    cwd: Path,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Run a `uv` subcommand asynchronously and stream stdout/stderr lines."""
    uv_bin = shutil.which("uv")
    if not uv_bin:
        await _emit(on_output, "[error] `uv` executable not found on PATH.")
        return CommandResult(command=["uv", *args], returncode=127)

    cmd = [uv_bin, *args]
    await _emit(on_output, f"$ uv {' '.join(args)}")

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    if proc.stdout is not None:
        while True:
            raw_line = await proc.stdout.readline()
            if not raw_line:
                break
            text = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
            if text:
                await _emit(on_output, text)

    returncode = await proc.wait()
    status = "done" if returncode == 0 else f"failed (exit {returncode})"
    await _emit(on_output, f"[{status}]")
    return CommandResult(command=cmd, returncode=returncode)


async def create_venv(
    project_root: Path,
    venv_name: str = ".venv",
    python_version: str | None = None,
    clear: bool = False,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Create a new virtual environment with `uv venv`."""
    target = project_root / venv_name
    args = ["venv", str(target)]
    if clear:
        args.append("--clear")
    if python_version:
        args.extend(["--python", python_version])
    return await run_uv_command(args, cwd=project_root, on_output=on_output)


async def delete_venv(
    venv_path: Path,
    on_output: OutputCallback | None = None,
    project_root: Path | None = None,
) -> CommandResult:
    """Safely delete a project-local virtual or Conda environment directory."""
    resolved = venv_path.resolve()
    has_pyvenv = (resolved / "pyvenv.cfg").is_file()
    has_conda_meta = (resolved / "conda-meta").is_dir()

    if project_root is not None and is_external_env(resolved, project_root):
        if has_conda_meta or "poetry" in str(resolved).lower() or has_pyvenv:
            await _emit(
                on_output,
                f"[error] Refusing to delete external environment outside project root: {resolved}",
            )
            return CommandResult(command=["rm", str(resolved)], returncode=1)

    if not has_pyvenv and not has_conda_meta:
        await _emit(
            on_output,
            f"[error] Refusing to delete {resolved}: pyvenv.cfg not found.",
        )
        return CommandResult(command=["rm", str(resolved)], returncode=1)

    if has_conda_meta and project_root is None:
        await _emit(
            on_output,
            f"[error] Refusing to delete external Conda environment without project_root check: {resolved}",
        )
        return CommandResult(command=["rm", str(resolved)], returncode=1)

    await _emit(on_output, f"Removing virtual environment: {resolved}")
    try:
        await asyncio.to_thread(shutil.rmtree, resolved)
        await _emit(on_output, "[done]")
        return CommandResult(command=["rmtree", str(resolved)], returncode=0)
    except OSError as exc:
        await _emit(on_output, f"[error] {exc}")
        return CommandResult(command=["rmtree", str(resolved)], returncode=1)


async def install_python_version(
    version: str,
    cwd: Path,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Install a Python interpreter version via `uv python install`."""
    return await run_uv_command(["python", "install", version], cwd=cwd, on_output=on_output)


async def pin_python_version(
    project_root: Path,
    version: str,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Pin the project's Python version in `.python-version` via `uv python pin`."""
    return await run_uv_command(["python", "pin", version], cwd=project_root, on_output=on_output)


async def install_packages(
    python_exe: Path,
    packages: list[str],
    cwd: Path,
    upgrade: bool = False,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Install or upgrade packages into the target environment via `uv pip install`."""
    args = ["pip", "install", "--python", str(python_exe)]
    if upgrade:
        args.append("--upgrade")
    args.extend(packages)
    return await run_uv_command(args, cwd=cwd, on_output=on_output)


async def uninstall_packages(
    python_exe: Path,
    packages: list[str],
    cwd: Path,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Uninstall packages from the target environment via `uv pip uninstall`."""
    args = ["pip", "uninstall", "--python", str(python_exe), *packages]
    return await run_uv_command(args, cwd=cwd, on_output=on_output)


async def declare_package(
    project_root: Path,
    package: str,
    installed_version: str | None = None,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Declare an UNDECLARED package in pyproject.toml (via `uv add`) or requirements.txt."""
    pyproject = project_root / "pyproject.toml"
    if pyproject.is_file():
        return await run_uv_command(["add", package], cwd=project_root, on_output=on_output)

    req_file = project_root / "requirements.txt"
    if req_file.is_file():
        entry = f"{package}=={installed_version}" if installed_version else package
        await _emit(on_output, f"Adding '{entry}' to {req_file.name}")
        try:
            existing = req_file.read_text(encoding="utf-8")
            prefix = "" if (not existing or existing.endswith("\n")) else "\n"
            req_file.write_text(f"{existing}{prefix}{entry}\n", encoding="utf-8")
            await _emit(on_output, "[done]")
            return CommandResult(command=["append", str(req_file), entry], returncode=0)
        except OSError as exc:
            await _emit(on_output, f"[error] {exc}")
            return CommandResult(command=["append", str(req_file), entry], returncode=1)

    await _emit(
        on_output,
        "[info] No pyproject.toml or requirements.txt found to declare package.",
    )
    return CommandResult(command=["declare", package], returncode=1)


def _upsert_requirements_pin(req_file: Path, package: str, version: str) -> None:
    """Update an existing matching requirement line or append `<package>==<version>`."""
    target_norm = canonicalize_name(package)
    pinned_entry = f"{package}=={version}"
    lines = req_file.read_text(encoding="utf-8").splitlines()
    updated_lines: list[str] = []
    replaced = False

    for line in lines:
        stripped = line.split("#", 1)[0].strip()
        if not replaced and stripped and not stripped.startswith(("-", "--")):
            try:
                req = Requirement(stripped)
                if canonicalize_name(req.name) == target_norm:
                    updated_lines.append(pinned_entry)
                    replaced = True
                    continue
            except InvalidRequirement:
                pass
        updated_lines.append(line)

    if not replaced:
        updated_lines.append(pinned_entry)

    req_file.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")


async def pin_package_version(
    project_root: Path,
    python_exe: Path | None,
    package: str,
    version: str,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Install and pin `<package>==<version>` in pyproject.toml or requirements.txt."""
    pinned_spec = f"{package}=={version}"
    pyproject = project_root / "pyproject.toml"
    if pyproject.is_file():
        return await run_uv_command(["add", pinned_spec], cwd=project_root, on_output=on_output)

    req_file = project_root / "requirements.txt"
    if req_file.is_file():
        if python_exe is not None:
            install_res = await install_packages(
                python_exe,
                [pinned_spec],
                cwd=project_root,
                upgrade=False,
                on_output=on_output,
            )
            if install_res.returncode != 0:
                return install_res

        await _emit(on_output, f"Pinning '{pinned_spec}' in {req_file.name}")
        try:
            _upsert_requirements_pin(req_file, package, version)
            await _emit(on_output, "[done]")
            return CommandResult(command=["pin", str(req_file), pinned_spec], returncode=0)
        except OSError as exc:
            await _emit(on_output, f"[error] {exc}")
            return CommandResult(command=["pin", str(req_file), pinned_spec], returncode=1)

    await _emit(
        on_output,
        "[info] No pyproject.toml or requirements.txt found to pin package.",
    )
    return CommandResult(command=["pin", pinned_spec], returncode=1)


async def sync_environment(
    project_root: Path,
    venv_python: Path | None,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Sync the active venv with pyproject.toml (`uv sync`) or requirements.txt."""
    if (project_root / "pyproject.toml").is_file():
        return await run_uv_command(["sync"], cwd=project_root, on_output=on_output)

    req_file = project_root / "requirements.txt"
    if req_file.is_file():
        if venv_python is None:
            await _emit(on_output, "[error] No valid virtual environment selected.")
            return CommandResult(command=["uv", "pip", "install", "-r", "requirements.txt"], returncode=1)
        return await run_uv_command(
            ["pip", "install", "--python", str(venv_python), "-r", "requirements.txt"],
            cwd=project_root,
            on_output=on_output,
        )

    await _emit(
        on_output,
        "[error] No pyproject.toml or requirements.txt found to sync.",
    )
    return CommandResult(command=["sync"], returncode=1)


async def export_requirements(
    project_root: Path,
    venv_python: Path | None,
    output_file: Path,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Export requirements via `uv export` (with uv.lock) or `uv pip freeze` (UTF-8, LF)."""
    target = output_file if output_file.is_absolute() else project_root / output_file

    if (project_root / "pyproject.toml").is_file() and (project_root / "uv.lock").is_file():
        return await run_uv_command(
            ["export", "--no-hashes", "-o", str(target)],
            cwd=project_root,
            on_output=on_output,
        )

    if venv_python is None:
        await _emit(on_output, "[error] No valid virtual environment selected to freeze.")
        return CommandResult(command=["uv", "pip", "freeze"], returncode=1)

    captured_lines: list[str] = []

    async def _capture(line: str) -> None:
        if line.startswith("$ ") or line in {"[done]"} or line.startswith("[failed") or line.startswith("[error]"):
            await _emit(on_output, line)
            return
        captured_lines.append(line)

    res = await run_uv_command(
        ["pip", "freeze", "--python", str(venv_python)],
        cwd=project_root,
        on_output=_capture,
    )
    if res.returncode != 0:
        return res

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        content = ("\n".join(captured_lines) + "\n") if captured_lines else ""
        target.write_text(content, encoding="utf-8", newline="\n")
        await _emit(on_output, f"Wrote {len(captured_lines)} package(s) to {target.name}")
    except OSError as exc:
        await _emit(on_output, f"[error] Failed to write {target}: {exc}")
        return CommandResult(command=res.command, returncode=1)

    return res


async def lock_project(
    project_root: Path,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Generate or update `uv.lock` via `uv lock` when `pyproject.toml` exists."""
    if not (project_root / "pyproject.toml").is_file():
        await _emit(on_output, "[error] No pyproject.toml found to lock.")
        return CommandResult(command=["uv", "lock"], returncode=1)
    return await run_uv_command(["lock"], cwd=project_root, on_output=on_output)


async def get_uv_cache_dir() -> Path | None:
    """Return the path to uv's package cache directory, or None if unavailable."""
    uv_bin = shutil.which("uv")
    if not uv_bin:
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            uv_bin,
            "cache",
            "dir",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode == 0:
            raw = stdout.decode("utf-8", errors="replace").strip()
            return Path(raw) if raw else None
    except OSError:
        return None
    return None


async def get_uv_cache_info() -> tuple[Path | None, int | None]:
    """Return (cache_dir, size_bytes) for uv's package cache."""
    cache_dir = await get_uv_cache_dir()
    if cache_dir is None:
        return None, None
    size = await asyncio.to_thread(get_directory_size, cache_dir)
    return cache_dir, size


async def prune_uv_cache(
    cwd: Path,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Safely prune unused entries from uv's cache."""
    return await run_uv_command(["cache", "prune"], cwd=cwd, on_output=on_output)


async def clean_uv_cache(
    cwd: Path,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Wipe uv's entire package cache."""
    return await run_uv_command(["cache", "clean"], cwd=cwd, on_output=on_output)


def get_activate_command(
    venv_path: Path,
    kind: EnvKind | None = None,
    name: str | None = None,
) -> str:
    """Return the OS- and manager-appropriate shell activation command for an env."""
    is_conda = kind == EnvKind.CONDA or (venv_path / "conda-meta").is_dir()
    if is_conda:
        if name and os.sep not in name and "/" not in name and not name.startswith("."):
            return f"conda activate {name}"
        return f'conda activate "{venv_path}"'
    if os.name == "nt":
        return f'& "{venv_path / "Scripts" / "Activate.ps1"}"'
    return f'source "{venv_path / "bin" / "activate"}"'


def build_activated_subshell_env(venv_path: Path) -> dict[str, str]:
    """Build environment variables for spawning an activated subshell."""
    env = os.environ.copy()
    bin_dir = venv_path / ("Scripts" if os.name == "nt" else "bin")
    env["VIRTUAL_ENV"] = str(venv_path)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env.pop("PYTHONHOME", None)
    return env


def get_activated_subshell_command(venv_path: Path) -> list[str]:
    """Return an interactive shell command that activates venv_path on startup."""
    if os.name == "nt":
        ps1 = venv_path / "Scripts" / "Activate.ps1"
        if pwsh := shutil.which("pwsh"):
            return [pwsh, "-NoLogo", "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", f"& '{ps1}'"]
        if ps := shutil.which("powershell"):
            return [ps, "-NoLogo", "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", f"& '{ps1}'"]
        bat = venv_path / "Scripts" / "activate.bat"
        return [os.environ.get("COMSPEC", "cmd.exe"), "/K", str(bat)]
    return [os.environ.get("SHELL", "/bin/bash"), "-i"]


def get_subshell_executable() -> list[str]:
    """Return the interactive shell command for the current OS."""
    if os.name == "nt":
        if pwsh := shutil.which("pwsh"):
            return [pwsh, "-NoLogo"]
        if ps := shutil.which("powershell"):
            return [ps, "-NoLogo"]
        return [os.environ.get("COMSPEC", "cmd.exe")]
    return [os.environ.get("SHELL", "/bin/bash")]


@dataclass(slots=True)
class DryRunDiff:
    """Parsed preview of changes from `uv --dry-run`."""

    added: list[str]
    upgraded: list[tuple[str, str, str]]
    removed: list[str]
    raw_output: str = ""
    fallback_targets: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.fallback_targets is None:
            self.fallback_targets = []

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.upgraded or self.removed)


def parse_uv_dry_run(output: str) -> DryRunDiff:
    """Parse `+ pkg==ver` / `- pkg==ver` lines from `uv` dry-run output."""
    adds: dict[str, str] = {}
    removes: dict[str, str] = {}
    order_add: list[str] = []
    order_rem: list[str] = []

    for raw in output.splitlines():
        line = raw.strip()
        if line.startswith("+ ") and "==" in line:
            spec = line[2:].strip()
            pkg, ver = spec.split("==", 1)
            key = canonicalize_name(pkg)
            adds[key] = f"{pkg}=={ver}"
            if key not in order_add:
                order_add.append(key)
        elif line.startswith("- ") and "==" in line:
            spec = line[2:].strip()
            pkg, ver = spec.split("==", 1)
            key = canonicalize_name(pkg)
            removes[key] = f"{pkg}=={ver}"
            if key not in order_rem:
                order_rem.append(key)

    upgraded: list[tuple[str, str, str]] = []
    added: list[str] = []
    removed: list[str] = []

    for key in order_add:
        if key in removes:
            old_pkg, old_ver = removes[key].split("==", 1)
            _new_pkg, new_ver = adds[key].split("==", 1)
            upgraded.append((old_pkg, old_ver, new_ver))
        else:
            added.append(adds[key])

    for key in order_rem:
        if key not in adds:
            removed.append(removes[key])

    return DryRunDiff(
        added=added,
        upgraded=upgraded,
        removed=removed,
        raw_output=output,
    )


async def _run_uv_capture(args: list[str], cwd: Path) -> tuple[int, str]:
    uv_bin = shutil.which("uv")
    if not uv_bin:
        return 127, "`uv` executable not found on PATH."
    try:
        proc = await asyncio.create_subprocess_exec(
            uv_bin,
            *args,
            cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await proc.communicate()
    except OSError as exc:
        return 1, str(exc)
    return proc.returncode or 0, (stdout.decode("utf-8", errors="replace") if stdout else "")


async def dry_run_install(
    python_exe: Path,
    packages: list[str],
    cwd: Path,
    upgrade: bool = False,
) -> DryRunDiff:
    """Preview `uv pip install --dry-run` changes."""
    args = ["pip", "install", "--dry-run", "--python", str(python_exe)]
    if upgrade:
        args.append("--upgrade")
    args.extend(packages)
    _rc, out = await _run_uv_capture(args, cwd)
    diff = parse_uv_dry_run(out)
    diff.fallback_targets = list(packages)
    return diff


async def dry_run_uninstall(
    python_exe: Path,
    packages: list[str],
    cwd: Path,
) -> DryRunDiff:
    """Preview `uv pip uninstall --dry-run` changes."""
    args = ["pip", "uninstall", "--dry-run", "--python", str(python_exe), *packages]
    _rc, out = await _run_uv_capture(args, cwd)
    diff = parse_uv_dry_run(out)
    diff.fallback_targets = list(packages)
    return diff


async def dry_run_sync(project_root: Path, python_exe: Path | None) -> DryRunDiff:
    """Preview `uv sync --dry-run` or `uv pip install --dry-run -r requirements.txt`."""
    if (project_root / "pyproject.toml").is_file():
        _rc, out = await _run_uv_capture(["sync", "--dry-run"], project_root)
        diff = parse_uv_dry_run(out)
        diff.fallback_targets = ["pyproject.toml"]
        return diff
    if python_exe is not None and (project_root / "requirements.txt").is_file():
        _rc, out = await _run_uv_capture(
            ["pip", "install", "--dry-run", "--python", str(python_exe), "-r", "requirements.txt"],
            project_root,
        )
        diff = parse_uv_dry_run(out)
        diff.fallback_targets = ["requirements.txt"]
        return diff
    return DryRunDiff(added=[], upgraded=[], removed=[], raw_output="No manifest found.")


async def capture_freeze(python_exe: Path, cwd: Path) -> str | None:
    """Capture `uv pip freeze` output for session undo."""
    rc, out = await _run_uv_capture(["pip", "freeze", "--python", str(python_exe)], cwd)
    if rc != 0:
        return None
    return out


async def restore_from_freeze(
    python_exe: Path,
    freeze_text: str,
    cwd: Path,
    on_output: OutputCallback | None = None,
) -> CommandResult:
    """Restore an environment to a previously captured `uv pip freeze` snapshot."""
    import tempfile

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".txt",
            prefix="pycairn_undo_",
            delete=False,
        ) as fh:
            fh.write(freeze_text)
            tmp_path = Path(fh.name)
        return await run_uv_command(
            ["pip", "sync", "--python", str(python_exe), str(tmp_path)],
            cwd=cwd,
            on_output=on_output,
        )
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
