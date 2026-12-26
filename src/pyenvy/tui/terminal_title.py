"""Cross-platform terminal window/tab title helpers."""

from __future__ import annotations

import ctypes
import os
from typing import Any


def get_terminal_title() -> str | None:
    """Return the current console title on Windows, or None on POSIX."""
    if os.name != "nt":
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        length = ctypes.windll.kernel32.GetConsoleTitleW(buf, len(buf))
        return buf.value[:length] if length > 0 else None
    except Exception:
        return None


def set_terminal_title(title: str, driver: Any = None) -> None:
    """Set the terminal tab/window title via Win32 API and/or ANSI OSC 0."""
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetConsoleTitleW(title)
        except Exception:
            pass

    if driver is not None and type(driver).__name__ != "HeadlessDriver":
        write_fn = getattr(driver, "write", None)
        if callable(write_fn):
            try:
                write_fn(f"\x1b]0;{title}\x07")
                flush_fn = getattr(driver, "flush", None)
                if callable(flush_fn):
                    flush_fn()
            except Exception:
                pass
