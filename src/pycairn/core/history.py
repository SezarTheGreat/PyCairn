"""Bounded in-memory session undo history for environment mutations."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class UndoSnapshot:
    """Captured `uv pip freeze` state before a mutating action."""

    label: str
    venv_python: Path
    freeze_text: str
    timestamp: float = field(default_factory=time.time)


class SessionHistory:
    """Tracks up to `max_size` recent undo snapshots in LIFO order."""

    def __init__(self, max_size: int = 10) -> None:
        self.max_size = max_size
        self._stack: list[UndoSnapshot] = []

    def push(self, label: str, venv_python: Path, freeze_text: str) -> UndoSnapshot:
        snap = UndoSnapshot(
            label=label,
            venv_python=venv_python,
            freeze_text=freeze_text,
        )
        self._stack.append(snap)
        if len(self._stack) > self.max_size:
            self._stack = self._stack[-self.max_size :]
        return snap

    def peek(self) -> UndoSnapshot | None:
        return self._stack[-1] if self._stack else None

    def pop(self) -> UndoSnapshot | None:
        return self._stack.pop() if self._stack else None

    def clear(self) -> None:
        self._stack.clear()

    def __len__(self) -> int:
        return len(self._stack)
