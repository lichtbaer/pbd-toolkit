"""What a scan has and has not read.

"No findings" only means something for content that was actually analysed. Every file
found by a scan therefore gets exactly one :class:`FileStatus`, and the totals are part
of the summary and the output metadata.
"""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Iterable
from enum import Enum
from typing import Any, NamedTuple


class FileStatus(Enum):
    """Result of scanning one file. The values are the keys used in reports."""

    COMPLETE = "scanned_completely"
    # Engine failure, time limit, or content the reader had to skip.
    PARTIAL = "partly_scanned"
    # Readable, but without text: scanned PDF without OCR, slides with only images, …
    NO_TEXT = "no_text_found"
    # No reader for this type, or an image without an engine that analyses images.
    UNSUPPORTED = "unsupported_type"
    FAILED = "failed"
    # Skipped by --incremental; scanned completely and without findings before.
    UNCHANGED = "unchanged"
    EXCLUDED = "excluded"


# Statuses that leave content unread without the user having asked for it.
_INCOMPLETE = (
    FileStatus.PARTIAL,
    FileStatus.NO_TEXT,
    FileStatus.UNSUPPORTED,
    FileStatus.FAILED,
)


class FileOutcome(NamedTuple):
    """Status of one file and why it is not complete."""

    status: FileStatus
    reasons: tuple[str, ...] = ()


class ScanCoverage:
    """Thread-safe collection of the status of every file in a scan."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: Counter[FileStatus] = Counter()
        self._unsupported: Counter[str] = Counter()
        self._partial: list[dict[str, Any]] = []
        self._no_text: list[str] = []
        self.unreadable_directories: list[str] = []
        self.stopped_early = False

    def record(self, path: str, extension: str, outcome: FileOutcome) -> None:
        """Record the outcome of one file."""
        with self._lock:
            self._counts[outcome.status] += 1
            if outcome.status is FileStatus.PARTIAL:
                self._partial.append({"file": path, "reasons": list(outcome.reasons)})
            elif outcome.status is FileStatus.NO_TEXT:
                self._no_text.append(path)
            elif outcome.status is FileStatus.UNSUPPORTED:
                self._unsupported[extension or "(none)"] += 1

    def add_count(self, status: FileStatus, count: int) -> None:
        """Add files that are only counted, not listed."""
        with self._lock:
            self._counts[status] += count

    def add_unsupported(self, extensions: Iterable[tuple[str, int]]) -> None:
        """Add files without a reader, given as (extension, count)."""
        with self._lock:
            for extension, count in extensions:
                self._unsupported[extension or "(none)"] += count
                self._counts[FileStatus.UNSUPPORTED] += count

    def count(self, status: FileStatus) -> int:
        """Return the number of files with *status*."""
        with self._lock:
            return self._counts[status]

    @property
    def is_complete(self) -> bool:
        """True if everything was read, except what the user excluded."""
        with self._lock:
            return not (
                any(self._counts[status] for status in _INCOMPLETE)
                or self.unreadable_directories
                or self.stopped_early
            )

    def summary(self) -> dict[str, Any]:
        """Return the numbers, without any path."""
        complete = self.is_complete
        with self._lock:
            return {
                "complete": complete,
                "files": {status.value: self._counts[status] for status in FileStatus},
                "unsupported_by_extension": dict(self._unsupported.most_common()),
                "unreadable_directories": len(self.unreadable_directories),
                "stopped_early": self.stopped_early,
            }

    def details(self) -> dict[str, Any]:
        """Return the numbers and the affected paths; failed files are in the errors."""
        summary = self.summary()
        with self._lock:
            return {
                **summary,
                "unreadable_directories": sorted(self.unreadable_directories),
                "partly_scanned_files": sorted(self._partial, key=lambda e: e["file"]),
                "no_text_files": sorted(self._no_text),
            }
