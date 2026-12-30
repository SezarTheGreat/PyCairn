"""Cross-platform Nuitka standalone build & archive script for pyvessy."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def get_project_version() -> str:
    pyproject_path = ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    version = str(data["project"]["version"])

    # Verify src/pyvessy/__init__.py matches pyproject.toml
    init_path = ROOT / "src" / "pyvessy" / "__init__.py"
    init_text = init_path.read_text(encoding="utf-8")
    expected = f'__version__ = "{version}"'
    if expected not in init_text:
        print(
            f"Warning: {init_path} may be out of sync with pyproject.toml version {version}",
            file=sys.stderr,
        )
    return version


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_nuitka(target: str, output_dir: Path) -> Path:
    is_windows = target.startswith("windows-")
    # On POSIX, the executable cannot share the name `pyvessy` with the
    # `pyvessy/` package data directory containing `tui/styles.tcss`.
    exe_name = "pyvessy.exe" if is_windows else "pyvessy.bin"

    cmd = [
        sys.executable,
        "-m",
        "nuitka",
        "--mode=standalone",
        f"--output-dir={output_dir}",
        f"--output-filename={exe_name}",
        "--include-package=pyvessy",
        "--include-data-files=src/pyvessy/tui/styles.tcss=pyvessy/tui/styles.tcss",
        "--include-package-data=textual",
        "--include-package=rich._unicode_data",
        "--assume-yes-for-downloads",
    ]
    if is_windows:
        cmd.append("--windows-console-mode=force")

    cmd.append("src/pyvessy/__main__.py")

    print("Running Nuitka:", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)

    dist_dir = output_dir / "__main__.dist"
    if not dist_dir.is_dir():
        raise FileNotFoundError(f"Expected Nuitka output directory not found: {dist_dir}")
    return dist_dir


def create_archive(dist_dir: Path, target: str, version: str, release_dir: Path) -> Path:
    release_dir.mkdir(parents=True, exist_ok=True)
    base_name = f"pyvessy-{version}-{target}"

    if target.startswith("windows-"):
        archive_path = release_dir / f"{base_name}.zip"
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(dist_dir.rglob("*")):
                if item.is_file():
                    zf.write(item, item.relative_to(dist_dir))
    else:
        archive_path = release_dir / f"{base_name}.tar.gz"
        with tarfile.open(archive_path, "w:gz") as tf:
            for item in sorted(dist_dir.iterdir()):
                tf.add(item, arcname=item.name)

    digest = sha256_file(archive_path)
    checksum_path = release_dir / f"{archive_path.name}.sha256"
    checksum_path.write_text(f"{digest}  {archive_path.name}\n", encoding="utf-8")

    print(f"Created archive: {archive_path}")
    print(f"SHA-256: {digest}")
    return archive_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone pyvessy binary with Nuitka.")
    parser.add_argument(
        "--target",
        required=True,
        help="Target triplet, e.g. windows-x86_64, linux-x86_64, macos-arm64, macos-x86_64",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "build" / "nuitka",
        help="Directory for Nuitka build artifacts.",
    )
    parser.add_argument(
        "--release-dir",
        type=Path,
        default=ROOT / "dist" / "binaries",
        help="Directory for packaged release archives and checksums.",
    )
    args = parser.parse_args()

    version = get_project_version()
    if args.output_dir.exists():
        shutil.rmtree(args.output_dir)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    dist_dir = build_nuitka(args.target, args.output_dir)
    create_archive(dist_dir, args.target, version, args.release_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
