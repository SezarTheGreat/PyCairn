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
) -> CommandResult:
    """Safely delete a virtual environment directory (must contain pyvenv.cfg)."""
    resolved = venv_path.resolve()
    if not (resolved / "pyvenv.cfg").is_file():
        await _emit(
            on_output,
            f"[error] Refusing to delete {resolved}: pyvenv.cfg not found.",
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


def get_activate_command(venv_path: Path) -> str:
    """Return the OS-appropriate shell activation command for a venv."""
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
