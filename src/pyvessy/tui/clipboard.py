"""Cross-platform clipboard helper with Textual OSC-52 + native fallback."""

from __future__ import annotations

import shutil
import subprocess
import sys

from textual.app import App


def copy_text(app: App, text: str) -> bool:
    """Copy `text` to the system clipboard using Textual plus OS fallback."""
    copied = False
    try:
        app.copy_to_clipboard(text)
        copied = True
    except Exception:
        copied = False

    # Native fallback for Windows PowerShell / Terminal, macOS, Linux
    try:
        if sys.platform == "win32":
            clip_bin = shutil.which("clip.exe") or shutil.which("clip")
            if clip_bin:
                subprocess.run(
                    [clip_bin],
                    input=text.encode("utf-16le"),
                    check=True,
                    capture_output=True,
                )
                return True
        elif sys.platform == "darwin":
            pbcopy = shutil.which("pbcopy")
            if pbcopy:
                subprocess.run(
                    [pbcopy],
                    input=text.encode("utf-8"),
                    check=True,
                    capture_output=True,
                )
                return True
        else:
            for tool, args in (("xclip", ["-selection", "clipboard"]), ("xsel", ["--clipboard", "--input"])):
                bin_path = shutil.which(tool)
                if bin_path:
                    subprocess.run(
                        [bin_path, *args],
                        input=text.encode("utf-8"),
                        check=True,
                        capture_output=True,
                    )
                    return True
    except (OSError, subprocess.CalledProcessError):
        pass

    return copied
