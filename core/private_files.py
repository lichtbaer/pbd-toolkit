"""Create files that only their owner can read.

Findings, logs and copies of scanned files contain personal data. With the usual umask,
every user of the machine could read them.
"""

from __future__ import annotations

import logging
import os
from io import TextIOWrapper
from typing import Any, TextIO, cast


def _owner_only(path: str, flags: int) -> int:
    """Opener for ``open()``; the mode only applies if the file is created."""
    return os.open(path, flags, 0o600)


def open_private(path: str, mode: str = "w", **kwargs: Any) -> TextIO:
    """Open a text file for writing; a new file gets mode 0600.

    An existing file keeps its mode, so that access granted on purpose is not revoked.
    """
    kwargs.setdefault("encoding", "utf-8")
    return cast(TextIO, open(path, mode, opener=_owner_only, **kwargs))


def create_private(path: str) -> None:
    """Create an empty file with mode 0600, unless *path* exists.

    For files that a library writes itself, such as SQLite databases.
    """
    os.close(_owner_only(path, os.O_RDWR | os.O_CREAT))


class PrivateFileHandler(logging.FileHandler):
    """Log handler whose file is created with mode 0600."""

    def _open(self) -> TextIOWrapper:
        file = open_private(
            self.baseFilename, self.mode, encoding=self.encoding, errors=self.errors
        )
        return cast(TextIOWrapper, file)
