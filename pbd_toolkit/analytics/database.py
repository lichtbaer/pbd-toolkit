"""SQLite database connection and schema management for analytics.

Follows the same patterns as ``pbd_toolkit.core.scan_cache``: WAL mode, per-instance
threading lock, graceful degradation on errors.

Schema versioning uses ``PRAGMA user_version`` so that future migrations
can be applied automatically.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path

from pbd_toolkit.core.private_files import create_private

_DEFAULT_DB_PATH = ".pbd_analytics.db"

_SCHEMA_V1 = """
-- Scan sessions
CREATE TABLE IF NOT EXISTS scan_sessions (
    id              TEXT PRIMARY KEY,
    started_at      TEXT NOT NULL,
    finished_at     TEXT,
    status          TEXT NOT NULL DEFAULT 'running',
    scan_path       TEXT NOT NULL,
    total_files     INTEGER DEFAULT 0,
    files_processed INTEGER DEFAULT 0,
    total_matches   INTEGER DEFAULT 0,
    total_errors    INTEGER DEFAULT 0,
    duration_sec    REAL,
    config_summary  TEXT,
    source          TEXT DEFAULT 'cli'
);

-- Individual findings (NO PII text stored – privacy preserving)
CREATE TABLE IF NOT EXISTS findings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL,
    file_path       TEXT NOT NULL,
    pii_type        TEXT NOT NULL,
    engine          TEXT NOT NULL,
    severity        TEXT,
    confidence      REAL,
    dimension       TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (session_id) REFERENCES scan_sessions(id)
);

-- Per-engine statistics per session
CREATE TABLE IF NOT EXISTS engine_stats (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL,
    engine          TEXT NOT NULL,
    matches_found   INTEGER DEFAULT 0,
    files_processed INTEGER DEFAULT 0,
    processing_time REAL,
    errors          INTEGER DEFAULT 0,
    UNIQUE(session_id, engine),
    FOREIGN KEY (session_id) REFERENCES scan_sessions(id)
);

-- Per-file-type statistics per session
CREATE TABLE IF NOT EXISTS file_type_stats (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL,
    extension       TEXT NOT NULL,
    files_scanned   INTEGER DEFAULT 0,
    matches_found   INTEGER DEFAULT 0,
    UNIQUE(session_id, extension),
    FOREIGN KEY (session_id) REFERENCES scan_sessions(id)
);

-- Analytical indices
CREATE INDEX IF NOT EXISTS idx_findings_session   ON findings(session_id);
CREATE INDEX IF NOT EXISTS idx_findings_type       ON findings(pii_type);
CREATE INDEX IF NOT EXISTS idx_findings_severity   ON findings(severity);
CREATE INDEX IF NOT EXISTS idx_findings_dimension  ON findings(dimension);
CREATE INDEX IF NOT EXISTS idx_findings_engine     ON findings(engine);
CREATE INDEX IF NOT EXISTS idx_sessions_started    ON scan_sessions(started_at);
CREATE INDEX IF NOT EXISTS idx_sessions_status     ON scan_sessions(status);
"""

_SCHEMA_V2 = """
-- JSON of ScanCoverage.summary(); NULL means unknown (scan stored by version 1)
ALTER TABLE scan_sessions ADD COLUMN coverage TEXT;
-- Why a scan failed
ALTER TABLE scan_sessions ADD COLUMN error TEXT;
-- Refreshed while the scan runs, to recognise scans that were killed
ALTER TABLE scan_sessions ADD COLUMN heartbeat_at TEXT;
"""

# Position in the tuple + 1 = schema version. Append only; never change an entry.
_MIGRATIONS = (_SCHEMA_V1, _SCHEMA_V2)


def _split_statements(script: str) -> Iterator[str]:
    """Split a script. ``executescript`` would commit the open transaction."""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""
    if statement.strip():
        yield statement


class AnalyticsDatabase:
    """Low-level SQLite connection manager for the analytics database.

    This class handles connection lifecycle, schema creation and future
    migrations.  Higher-level store / query classes should use this to
    obtain a connection.
    """

    def __init__(
        self,
        db_path: str | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._path: str = db_path or _DEFAULT_DB_PATH
        self._logger: logging.Logger = logger or logging.getLogger(__name__)
        self._lock: threading.Lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        self._open()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _open(self) -> None:
        """Open the database and ensure the schema is up to date."""
        try:
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            # Contains the paths of files with findings.
            create_private(self._path)
            conn = sqlite3.connect(self._path, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.row_factory = sqlite3.Row
            self._conn = conn
            self._apply_migrations()
        except Exception as exc:
            self._logger.warning(
                "AnalyticsDatabase: failed to open '%s': %s", self._path, exc
            )
            self._conn = None

    def _apply_migrations(self) -> None:
        """Apply schema migrations based on ``PRAGMA user_version``."""
        if self._conn is None:
            return

        if self._schema_version() >= len(_MIGRATIONS):
            return

        # One transaction with a write lock: another process may open the same
        # database, and a half-applied migration must not remain.
        self._conn.execute("BEGIN IMMEDIATE;")
        try:
            for version in range(self._schema_version() + 1, len(_MIGRATIONS) + 1):
                for statement in _split_statements(_MIGRATIONS[version - 1]):
                    self._conn.execute(statement)
                self._conn.execute(f"PRAGMA user_version = {version};")
                self._logger.debug("AnalyticsDatabase: applied schema v%d", version)
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def _schema_version(self) -> int:
        assert self._conn is not None
        return self._conn.execute("PRAGMA user_version;").fetchone()[0]

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            if self._conn:
                try:
                    self._conn.close()
                except Exception as exc:
                    self._logger.debug(
                        "AnalyticsDatabase: error closing '%s': %s", self._path, exc
                    )
                self._conn = None

    # ------------------------------------------------------------------
    # Access
    # ------------------------------------------------------------------

    @property
    def connection(self) -> sqlite3.Connection | None:
        """Return the underlying SQLite connection (may be ``None``)."""
        return self._conn

    @property
    def lock(self) -> threading.Lock:
        """Return the instance lock for external synchronisation."""
        return self._lock

    @property
    def is_available(self) -> bool:
        """Return ``True`` if the database connection is open."""
        return self._conn is not None
