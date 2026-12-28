"""Local dependency health checks (`uv pip check`) and license auditing."""

from __future__ import annotations

import asyncio
import email.parser
import re
import shutil
from pathlib import Path

from packaging.utils import canonicalize_name

from pycairn.core.models import DependencyConflict, LicenseInfo
from pycairn.core.size_calculator import find_site_packages

_CHECK_LINE_RE = re.compile(
    r"^(?P<pkg>[A-Za-z0-9_.\-]+)(?:\s+[\dA-Za-z._+\-]+)?\s+(?:requires|has requirement)\s+",
    re.IGNORECASE,
)


def parse_pip_check_output(output: str) -> list[DependencyConflict]:
    """Parse `uv pip check` stdout/stderr lines into structured conflicts."""
    conflicts: list[DependencyConflict] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if "all installed packages are compatible" in low or low.startswith("checked "):
            continue
        if "requires " in low or "has requirement " in low or "incompatible" in low or "not installed" in low:
            match = _CHECK_LINE_RE.match(line)
            pkg = canonicalize_name(match.group("pkg")) if match else "unknown"
            conflicts.append(DependencyConflict(package=pkg, message=line, severity="ERROR"))
    return conflicts


async def run_pip_check(python_exe: Path, cwd: Path) -> list[DependencyConflict]:
    """Run `uv pip check --python <python_exe>` asynchronously."""
    uv_bin = shutil.which("uv")
    if not uv_bin or not python_exe.is_file():
        return []

    try:
        proc = await asyncio.create_subprocess_exec(
            uv_bin,
            "pip",
            "check",
            "--python",
            str(python_exe),
            cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await proc.communicate()
    except OSError:
        return []

    text = stdout.decode("utf-8", errors="replace") if stdout else ""
    if proc.returncode == 0:
        return []
    return parse_pip_check_output(text)


def classify_license_flag(license_name: str) -> str:
    """Flag copyleft (GPL/AGPL) and Unknown licenses for quick review."""
    cleaned = (license_name or "").strip()
    if not cleaned or cleaned.lower() in {"unknown", "none", "n/a", "-"}:
        return "UNKNOWN"
    upper = cleaned.upper()
    if "AGPL" in upper or "GPL" in upper:
        return "COPYLEFT"
    return ""


def _extract_license_from_metadata(metadata_path: Path) -> tuple[str, str, str]:
    """Return (canonical_name, version, license_name) from a METADATA file."""
    parser = email.parser.HeaderParser()
    try:
        raw = metadata_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ("", "", "Unknown")

    msg = parser.parse_string(raw)
    name = (msg.get("Name") or "").strip()
    version = (msg.get("Version") or "").strip()
    license_expr = (msg.get("License-Expression") or "").strip()
    if license_expr:
        return (canonicalize_name(name) if name else "", version, license_expr)

    license_hdr = (msg.get("License") or "").strip()
    # Ignore huge pasted license texts; keep concise SPDX/name line
    if license_hdr and "\n" not in license_hdr and len(license_hdr) <= 80:
        return (canonicalize_name(name) if name else "", version, license_hdr)

    for clf in msg.get_all("Classifier") or []:
        if clf.startswith("License ::"):
            parts = [p.strip() for p in clf.split("::") if p.strip()]
            if len(parts) >= 3:
                return (canonicalize_name(name) if name else "", version, parts[-1])

    if license_hdr:
        first_line = license_hdr.splitlines()[0].strip()
        if first_line and len(first_line) <= 80:
            return (canonicalize_name(name) if name else "", version, first_line)

    return (canonicalize_name(name) if name else "", version, "Unknown")


def _scan_licenses_sync(venv_path: Path) -> list[LicenseInfo]:
    sp = find_site_packages(venv_path)
    if sp is None:
        return []

    results: list[LicenseInfo] = []
    try:
        entries = list(sp.iterdir())
    except OSError:
        return []

    for entry in entries:
        if not (entry.is_dir() and entry.name.endswith(".dist-info")):
            continue
        meta = entry / "METADATA"
        if not meta.is_file():
            continue
        pkg, ver, lic = _extract_license_from_metadata(meta)
        if not pkg:
            pkg = canonicalize_name(entry.name[:-len(".dist-info")].split("-", 1)[0])
        results.append(
            LicenseInfo(
                package=pkg,
                version=ver or "?",
                license_name=lic,
                flag=classify_license_flag(lic),
            )
        )

    results.sort(key=lambda info: (0 if info.flag == "COPYLEFT" else (1 if info.flag == "UNKNOWN" else 2), info.package))
    return results


async def scan_installed_licenses(venv_path: Path) -> list[LicenseInfo]:
    """Scan installed package licenses from `.dist-info/METADATA` asynchronously."""
    return await asyncio.to_thread(_scan_licenses_sync, venv_path)
