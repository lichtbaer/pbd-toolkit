"""High-level analytics store for recording scan sessions and findings.

Privacy note: this store does **not** persist the actual PII text that was
detected.  Only metadata (type, file path, engine, severity, confidence,
privacy dimension) is stored.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

from pbd_toolkit.analytics.database import AnalyticsDatabase
from pbd_toolkit.core.exceptions import ModelError
from pbd_toolkit.core.privacy_dimensions import get_dimension
from pbd_toolkit.core.statistics import EngineUsage

# How often a running scan shows that it is alive. AnalyticsQueries treats a scan
# as interrupted after several missed signals.
_HEARTBEAT_SECONDS = 30.0


class PiiMatchLike(Protocol):
    """What the store needs from a finding (see ``pbd_toolkit.core.matches.PiiMatch``)."""

    file: str
    type: str
    engine: str | None
    severity: str | None
    ner_score: float | None


def _now() -> str:
    return datetime.now(UTC).isoformat()


class AnalyticsStore:
    """Persistent store for scan sessions and their findings.

    The result of a scan is written in one transaction when the scan ends, so the
    database never contains part of a result. Thread-safe. Database problems are
    logged and never stop a scan.

    Usage::

        store = AnalyticsStore(db_path=".pbd_analytics.db")
        sid = store.create_session("/data", {"engines": ["regex"]})
        store.complete_session(sid, total_files=10, findings=matches)
        store.close()
    """

    def __init__(
        self,
        db_path: str | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = AnalyticsDatabase(db_path=db_path, logger=logger)
        self._logger = logger or logging.getLogger(__name__)
        self._running: set[str] = set()
        self._running_lock = threading.Lock()
        self._closing = threading.Event()
        self._heartbeat: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def create_session(
        self,
        scan_path: str,
        config_summary: dict[str, Any] | None = None,
        source: str = "cli",
    ) -> str:
        """Create a new scan session and return its ID.

        Args:
            scan_path: Root path being scanned. Stored as an absolute path, because
                scans of the same path are treated as repetitions of one scan.
            config_summary: Optional dict describing the scan configuration
                (engines, profile, options).  Serialised as JSON.
            source: Origin of the scan – ``"cli"`` or ``"api"``.

        Returns:
            UUID string identifying the session.
        """
        session_id = uuid.uuid4().hex
        now = _now()
        config_json = (
            json.dumps(config_summary, default=str) if config_summary else None
        )

        conn = self._db.connection
        if conn is None:
            return session_id

        try:
            with self._db.lock, conn:
                conn.execute(
                    """INSERT INTO scan_sessions
                       (id, started_at, heartbeat_at, status, scan_path,
                        config_summary, source)
                       VALUES (?, ?, ?, 'running', ?, ?, ?)""",
                    (
                        session_id,
                        now,
                        now,
                        os.path.abspath(scan_path),
                        config_json,
                        source,
                    ),
                )
        except Exception as exc:
            self._logger.warning("AnalyticsStore: create_session failed: %s", exc)
            return session_id

        self._start_heartbeat(session_id)
        return session_id

    def complete_session(
        self,
        session_id: str,
        *,
        total_files: int = 0,
        files_processed: int = 0,
        total_errors: int = 0,
        duration_sec: float = 0.0,
        findings: Iterable[PiiMatchLike] = (),
        files_by_extension: Mapping[str, int] | None = None,
        engine_usage: Mapping[str, EngineUsage] | None = None,
        coverage: Mapping[str, Any] | None = None,
    ) -> None:
        """Store the result of a scan and mark its session as completed.

        Args:
            session_id: Session returned by :meth:`create_session`.
            total_files: Number of files found.
            files_processed: Number of files analysed.
            total_errors: Number of errors.
            duration_sec: Duration of the scan.
            findings: All findings of the scan; their text is not stored.
            files_by_extension: Number of files found per file extension.
            engine_usage: Time and errors of every engine that ran.
            coverage: Result of ``ScanCoverage.summary()``.
        """
        self._stop_heartbeat(session_id)
        conn = self._db.connection
        if conn is None:
            return

        findings = list(findings)
        by_engine = Counter(f.engine or "unknown" for f in findings)
        by_extension = Counter(os.path.splitext(f.file)[1].lower() for f in findings)
        usage = engine_usage or {}
        files = files_by_extension or {}

        try:
            with self._db.lock, conn:
                cur = conn.execute(
                    """UPDATE scan_sessions
                       SET finished_at = ?, status = 'completed',
                           total_files = ?, files_processed = ?,
                           total_matches = ?, total_errors = ?,
                           duration_sec = ?, coverage = ?
                       WHERE id = ?""",
                    (
                        _now(),
                        total_files,
                        files_processed,
                        len(findings),
                        total_errors,
                        duration_sec,
                        json.dumps(coverage) if coverage is not None else None,
                        session_id,
                    ),
                )
                if cur.rowcount == 0:
                    return  # Deleted while the scan was running.
                conn.executemany(
                    """INSERT INTO findings
                       (session_id, file_path, pii_type, engine, severity, confidence, dimension)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        (
                            session_id,
                            os.path.abspath(f.file),
                            f.type,
                            f.engine or "unknown",
                            f.severity,
                            f.ner_score,
                            get_dimension(f.type),
                        )
                        for f in findings
                    ),
                )
                conn.executemany(
                    """INSERT INTO engine_stats
                       (session_id, engine, matches_found, processing_time, errors)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        (
                            session_id,
                            engine,
                            by_engine[engine],
                            usage[engine].seconds if engine in usage else None,
                            usage[engine].errors if engine in usage else 0,
                        )
                        for engine in sorted(by_engine.keys() | usage.keys())
                    ),
                )
                conn.executemany(
                    """INSERT INTO file_type_stats
                       (session_id, extension, files_scanned, matches_found)
                       VALUES (?, ?, ?, ?)""",
                    (
                        (session_id, ext, files.get(ext, 0), by_extension[ext])
                        for ext in sorted(by_extension.keys() | files.keys())
                    ),
                )
        except Exception as exc:
            self._logger.warning("AnalyticsStore: complete_session failed: %s", exc)

    def fail_session(
        self, session_id: str, reason: str | None = None, status: str = "failed"
    ) -> None:
        """Mark a running session as failed. A stored result is not changed."""
        self._stop_heartbeat(session_id)
        conn = self._db.connection
        if conn is None:
            return

        try:
            with self._db.lock, conn:
                conn.execute(
                    """UPDATE scan_sessions
                       SET finished_at = ?, status = ?, error = ?
                       WHERE id = ? AND status = 'running'""",
                    (_now(), status, reason, session_id),
                )
        except Exception as exc:
            self._logger.warning("AnalyticsStore: fail_session failed: %s", exc)

    def record_exception(self, session_id: str, exc: BaseException) -> None:
        """Mark a running session as failed, or as interrupted, because of *exc*.

        API clients can read the reason. The message of an unexpected exception may
        contain internal details, so only its type is stored.
        """
        if isinstance(exc, KeyboardInterrupt):
            self.fail_session(session_id, "Stopped by the user", status="interrupted")
        elif isinstance(exc, ModelError):
            self.fail_session(session_id, str(exc))
        else:
            self.fail_session(
                session_id, f"Unexpected error ({type(exc).__name__}), see the log"
            )

    # ------------------------------------------------------------------
    # Heartbeat
    # ------------------------------------------------------------------

    def _start_heartbeat(self, session_id: str) -> None:
        with self._running_lock:
            self._running.add(session_id)
            if self._heartbeat is None:
                self._heartbeat = threading.Thread(
                    target=self._send_heartbeats,
                    name="analytics-heartbeat",
                    daemon=True,
                )
                self._heartbeat.start()

    def _stop_heartbeat(self, session_id: str) -> None:
        with self._running_lock:
            self._running.discard(session_id)

    def _send_heartbeats(self) -> None:
        """Refresh ``heartbeat_at`` of all running sessions until the store closes."""
        while not self._closing.wait(_HEARTBEAT_SECONDS):
            with self._running_lock:
                running = [(_now(), session_id) for session_id in self._running]
            conn = self._db.connection
            if not running or conn is None:
                continue
            try:
                with self._db.lock, conn:
                    conn.executemany(
                        "UPDATE scan_sessions SET heartbeat_at = ? WHERE id = ?",
                        running,
                    )
            except Exception as exc:
                self._logger.debug("AnalyticsStore: heartbeat failed: %s", exc)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Close the underlying database connection."""
        self._closing.set()
        if self._heartbeat is not None:
            self._heartbeat.join(timeout=5)
        self._db.close()

    @property
    def is_available(self) -> bool:
        """Return ``True`` when the database is usable."""
        return self._db.is_available
