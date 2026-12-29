"""SQLite-backed cache for incremental PII scanning (``--incremental``).

The cache remembers files that were **scanned completely and contain no finding**.
Only these are skipped on the next run. Files with findings, errors or skipped content
are always scanned again, so reports, severity gates and redaction stay complete, and
the cache never has to store any PII.

Cache invalidation strategy
---------------------------
A file is skipped when all of the following match its cache entry:

1. Modification time and size (cheap pre-check).
2. The SHA-256 digest of its content.
3. The scan fingerprint (see :func:`scan_fingerprint`): engines, patterns, thresholds,
   whitelist, tool code and installed packages.

Not detectable: a model that changes under the same name, e.g. behind an LLM endpoint.

Thread safety
-------------
``ScanCache`` uses a per-instance ``threading.Lock`` to serialise SQLite
writes.  SQLite's WAL mode is enabled so multiple readers can operate
concurrently.  Each ``ScanCache`` instance should be created once and shared
across worker threads – don't create one instance per worker.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any, NamedTuple

# Two new connections can race while enabling WAL on the first scan.
_OPEN_LOCK = threading.Lock()
_DEFAULT_CACHE_FILENAME = ".pbd_scan_cache.db"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS file_cache (
    path        TEXT PRIMARY KEY,
    sha256      TEXT NOT NULL,
    mtime       REAL NOT NULL,
    size        INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    last_scan   TEXT NOT NULL
);
"""

# Config fields that cannot turn a file without findings into one with findings.
# Everything else is part of the fingerprint, so a new option is safe by default.
_IRRELEVANT_CONFIG_FIELDS = frozenset(
    {
        # Views of the flat fields, and runtime objects.
        "scan", "engine", "output", "runtime",
        "logger", "csv_writer", "csv_file_handle", "ner_model", "ner_stats", "_",
        # Which files are scanned, how fast, and where results go.
        "path", "stop_count", "exclude_patterns", "max_file_size_mb",
        "max_processing_time_seconds", "max_pending_futures",
        "engine_concurrency_limits", "outname", "verbose", "whitelist_path",
        "use_incremental", "cache_path", "analytics_enabled", "analytics_db_path",
        # Presentation of findings; files with findings are never cached.
        "context_chars", "min_severity", "fail_on_severity",
        "enable_deduplication", "dedup_max_entries",
        # Secrets.
        "openai_api_key", "multimodal_api_key", "pydantic_ai_api_key",
    }
)  # fmt: skip


class FileState(NamedTuple):
    """Identity of a file's content at one point in time."""

    sha256: str
    mtime: float
    size: int


def scan_fingerprint(config: Any, **options: Any) -> str:
    """Return a digest of everything that decides what a scan finds in a file.

    Args:
        config: The scan's ``Config``.
        **options: Further options that influence findings, e.g. the whitelist.
    """
    fields = {
        f.name: getattr(config, f.name)
        for f in dataclasses.fields(config)
        if f.name not in _IRRELEVANT_CONFIG_FIELDS
    }
    if config.image_privacy or config.image_ocr or config.image_faces:
        # Directory findings are relative to the selected root.
        fields["image_root"] = os.path.abspath(config.path)
    exemplars = getattr(config, "vector_custom_exemplars", None)
    payload = {
        "config": fields,
        "options": options,
        "exemplars": _sha256(exemplars) if exemplars else None,
        "code": _code_digest(),
        # Covers engines, model packages and optional extractors such as OCR.
        "packages": sorted(
            f"{dist.metadata['Name']}=={dist.version}"
            for dist in metadata.distributions()
        ),
        "ocr": [shutil.which("tesseract")]
        + [
            os.environ.get(name)
            for name in ("PBD_OCR_LANG", "PBD_OCR_DPI", "TESSDATA_PREFIX")
        ],
    }
    text = json.dumps(payload, sort_keys=True, default=_to_jsonable)
    return hashlib.sha256(text.encode()).hexdigest()


def _to_jsonable(value: Any) -> Any:
    if isinstance(value, re.Pattern):
        return [value.pattern, value.flags]
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return repr(value)


def _code_digest() -> str:
    """Digest of the detection code; the version alone misses source checkouts."""
    root = Path(__file__).resolve().parent.parent
    digest = hashlib.sha256()
    for package in ("core", "file_processors", "validators"):
        for path in sorted((root / package).rglob("*")):
            if path.suffix in {".py", ".json"}:
                digest.update(str(path.relative_to(root)).encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


class ScanCache:
    """Persistent cache of files that need no new scan.

    Usage::

        cache = ScanCache(cache_path="/path/to/cache.db", fingerprint=fingerprint)
        if cache.is_unchanged(file_path):
            return  # skip – scanned completely before, no finding
        state = cache.file_state(file_path)
        # … process file …
        if complete and not findings:
            cache.mark_scanned(file_path, state)
        cache.close()
    """

    def __init__(
        self,
        cache_path: str | None = None,
        logger: logging.Logger | None = None,
        fingerprint: str = "",
    ):
        """Initialise the scan cache.

        Args:
            cache_path: Path to the SQLite database file.  Defaults to
                ``.pbd_scan_cache.db`` in the current working directory.
            logger: Optional logger for diagnostic messages.
            fingerprint: Result of :func:`scan_fingerprint`. Entries written with
                another fingerprint are ignored.
        """
        self._fingerprint = fingerprint
        self._path = cache_path or _DEFAULT_CACHE_FILENAME
        self._logger = logger or logging.getLogger(__name__)
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        with _OPEN_LOCK:
            self._open()

    @property
    def available(self) -> bool:
        """Whether the requested cache could be opened."""
        return self._conn is not None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _open(self) -> None:
        """Open (or create) the SQLite database and ensure the schema exists."""
        conn = None
        try:
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            # File names can be sensitive. SQLite's side files inherit this mode.
            os.close(os.open(self._path, os.O_RDWR | os.O_CREAT, 0o600))
            os.chmod(self._path, 0o600)
            conn = sqlite3.connect(self._path, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL;")
            columns = {row[1] for row in conn.execute("PRAGMA table_info(file_cache)")}
            if columns and "fingerprint" not in columns:
                # Written by an older version that also cached incomplete scans.
                conn.execute("DROP TABLE file_cache")
            conn.execute(_SCHEMA)
            conn.commit()
            self._conn = conn
        except Exception as exc:
            if conn is not None:
                conn.close()
            self._logger.warning(
                f"ScanCache: failed to open cache at '{self._path}': {exc}"
            )
            self._conn = None

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            if self._conn:
                try:
                    self._conn.close()
                except Exception as exc:
                    self._logger.debug("ScanCache: failed to close connection: %s", exc)
                self._conn = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def is_unchanged(self, file_path: str) -> bool:
        """Return True if *file_path* is cached and neither it nor the scan changed.

        A file is considered unchanged when its mtime, SHA-256 digest and the
        scan fingerprint match the cached values.  If the cache is unavailable (connection
        error, missing database) the method returns ``False`` so the file is
        processed normally.

        Args:
            file_path: Absolute or relative path to the file.

        Returns:
            ``True`` if the file can safely be skipped, ``False`` otherwise.
        """
        if self._conn is None:
            return False

        try:
            stat = os.stat(file_path)
        except OSError:
            return False

        try:
            with self._lock:
                cur = self._conn.execute(
                    "SELECT sha256, mtime, size FROM file_cache "
                    "WHERE path = ? AND fingerprint = ?",
                    (file_path, self._fingerprint),
                )
                row = cur.fetchone()
        except Exception as exc:
            self._logger.debug(f"ScanCache lookup failed for '{file_path}': {exc}")
            return False

        if row is None:
            return False  # not cached yet

        cached_hash, cached_mtime, cached_size = row

        # Fast pre-check: mtime or size changed → definitely modified
        if stat.st_mtime != cached_mtime or stat.st_size != cached_size:
            return False

        # Content-level check: hash the file
        current_hash = _sha256(file_path)
        return current_hash is not None and current_hash == cached_hash

    def file_state(self, file_path: str) -> FileState | None:
        """Return the current state of *file_path*, or None if it is unreadable."""
        if self._conn is None:
            return None
        try:
            stat = os.stat(file_path)
        except OSError as exc:
            self._logger.debug(f"ScanCache: cannot stat '{file_path}': {exc}")
            return None
        digest = _sha256(file_path)
        if digest is None:
            return None
        return FileState(digest, stat.st_mtime, stat.st_size)

    def mark_scanned(self, file_path: str, state: FileState | None = None) -> None:
        """Record that *file_path* was scanned completely and has no finding.

        Args:
            file_path: Path to the file that was scanned.
            state: The file's state from *before* the scan, so that a change made
                during the scan is noticed next time. Defaults to the current state.
        """
        if state is None:
            state = self.file_state(file_path)
        if state is None or self._conn is None:
            return

        now = datetime.now(UTC).isoformat()
        try:
            with self._lock:
                self._conn.execute(
                    """INSERT OR REPLACE INTO file_cache
                       (path, sha256, mtime, size, fingerprint, last_scan)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (file_path, *state, self._fingerprint, now),
                )
                self._conn.commit()
        except Exception as exc:
            self._logger.debug(f"ScanCache: write failed for '{file_path}': {exc}")

    def clear(self) -> None:
        """Delete all cached entries (full re-scan on next run)."""
        if self._conn is None:
            return
        try:
            with self._lock:
                self._conn.execute("DELETE FROM file_cache")
                self._conn.commit()
        except Exception as exc:
            self._logger.warning(f"ScanCache: clear failed: {exc}")

    def stats(self) -> dict[str, int]:
        """Return basic statistics about the cache contents.

        Returns:
            Dict with keys ``total_entries``.
        """
        if self._conn is None:
            return {"total_entries": 0}
        try:
            with self._lock:
                cur = self._conn.execute("SELECT COUNT(*) FROM file_cache")
                count = cur.fetchone()[0]
            return {"total_entries": count}
        except Exception:
            return {"total_entries": 0}


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------


def _sha256(file_path: str, chunk_size: int = 65536) -> str | None:
    """Return the SHA-256 hex digest of *file_path*, or None on error."""
    h = hashlib.sha256()
    try:
        with open(file_path, "rb") as fh:
            while True:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None
