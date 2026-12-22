"""Predefined analytical queries for the analytics database.

Business purpose – GDPR audit analytics
-----------------------------------------
The analytics layer answers operational questions for data-privacy officers:

- Which directories contain the most PII?  (``get_top_files``)
- What types of sensitive data are most common?  (``get_pii_type_distribution``)
- Has the risk profile improved between scans?  (``get_session_detail`` + comparison)
- Which engines are contributing findings?  (``get_engine_performance``)

Storage: SQLite is used as the analytics backend.  It is embedded, requires no
external database server, and is sufficient for the expected data volume (thousands
of findings per scan, not millions).  This keeps the toolkit self-contained and
suitable for air-gapped compliance environments.

All query methods return plain dicts / lists so that the REST API layer can
serialise them directly to JSON without a separate ORM mapping step.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from pbd_toolkit.analytics.database import AnalyticsDatabase

# A scan sends a heartbeat every 30 seconds. After this time without one, its
# process no longer exists. Derived when reading, so nothing has to be repaired.
_INTERRUPTED_AFTER_SECONDS = 300

# scan_sessions with the effective status.
_SESSIONS = f"""(
    SELECT id, started_at, finished_at, scan_path, total_files, files_processed,
           total_matches, total_errors, duration_sec, config_summary, source,
           coverage, error,
           CASE WHEN status = 'running' AND (
                    heartbeat_at IS NULL
                    OR julianday('now') - julianday(heartbeat_at)
                       > {_INTERRUPTED_AFTER_SECONDS} / 86400.0)
                THEN 'interrupted' ELSE status END AS status
    FROM scan_sessions
)"""

# The latest completed scan of every scan path. Totals over all sessions would count
# a finding again for every repeated scan.
_LATEST_SCANS = """(
    SELECT id FROM (
        SELECT id, ROW_NUMBER() OVER (
            PARTITION BY scan_path ORDER BY started_at DESC) AS position
        FROM scan_sessions WHERE status = 'completed'
    ) WHERE position = 1
)"""


def _scope(session_id: str | None) -> tuple[str, list[Any]]:
    """Return the condition that selects one session or the latest scans."""
    if session_id:
        return "session_id = ?", [session_id]
    return f"session_id IN {_LATEST_SCANS}", []


def _session_dict(row: sqlite3.Row) -> dict[str, Any]:
    session = dict(row)
    for column in ("config_summary", "coverage"):
        if session.get(column):
            session[column] = json.loads(session[column])
    return session


class AnalyticsQueries:
    """Read-only query interface for the analytics database.

    All methods are read-only (SELECT only); writes go through ``AnalyticsStore``.
    This separation keeps the query interface free of side effects and makes it
    safe to expose via the REST API without authentication risk of data mutation.

    Aggregations without a ``session_id`` cover the latest completed scan of every
    scan path. If scan paths overlap (``/data`` and ``/data/hr``), files in both
    are counted for both.
    """

    def __init__(
        self,
        db: AnalyticsDatabase,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._logger = logger or logging.getLogger(__name__)

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------

    def get_sessions(
        self,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
    ) -> dict[str, Any]:
        """List scan sessions with pagination.

        Returns:
            ``{"sessions": [...], "total": int, "limit": int, "offset": int}``.
            Every session has ``severity_counts``. Its ``coverage`` is ``None`` if
            unknown, and its status is ``running``, ``completed``, ``failed`` or
            ``interrupted``.
        """
        conn = self._db.connection
        if conn is None:
            return {"sessions": [], "total": 0, "limit": limit, "offset": offset}

        where = ""
        params: list[Any] = []
        if status:
            where = "WHERE status = ?"
            params.append(status)

        with self._db.lock:
            # where is built from hardcoded column names, not user input
            count_sql = f"SELECT COUNT(*) FROM {_SESSIONS} {where}"  # nosec B608
            cur = conn.execute(count_sql, params)
            total = cur.fetchone()[0]

            list_sql = f"SELECT * FROM {_SESSIONS} {where} ORDER BY started_at DESC LIMIT ? OFFSET ?"  # nosec B608
            cur = conn.execute(list_sql, params + [limit, offset])
            rows = [_session_dict(r) for r in cur.fetchall()]

            marks = ", ".join("?" * len(rows))
            severity_sql = f"""SELECT session_id, severity, COUNT(*) AS count
                FROM findings WHERE session_id IN ({marks})
                GROUP BY session_id, severity"""  # nosec B608
            severities: dict[str, dict[str, int]] = defaultdict(dict)
            for r in conn.execute(severity_sql, [row["id"] for row in rows]):
                severities[r["session_id"]][r["severity"] or "UNKNOWN"] = r["count"]

        for row in rows:
            row["severity_counts"] = severities.get(row["id"], {})

        return {"sessions": rows, "total": total, "limit": limit, "offset": offset}

    def get_session_detail(self, session_id: str) -> dict[str, Any] | None:
        """Get full details for a single session including engine stats."""
        conn = self._db.connection
        if conn is None:
            return None

        with self._db.lock:
            cur = conn.execute(
                f"SELECT * FROM {_SESSIONS} WHERE id = ?",  # nosec B608
                (session_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            session = _session_dict(row)

            cur = conn.execute(
                "SELECT * FROM engine_stats WHERE session_id = ?", (session_id,)
            )
            session["engine_stats"] = [dict(r) for r in cur.fetchall()]

            cur = conn.execute(
                "SELECT * FROM file_type_stats WHERE session_id = ?", (session_id,)
            )
            session["file_type_stats"] = [dict(r) for r in cur.fetchall()]

        return session

    def delete_session(self, session_id: str) -> bool:
        """Delete a session and all associated data.

        Returns:
            ``True`` if the session existed and was deleted.
        """
        conn = self._db.connection
        if conn is None:
            return False

        try:
            with self._db.lock:
                conn.execute("DELETE FROM findings WHERE session_id = ?", (session_id,))
                conn.execute(
                    "DELETE FROM engine_stats WHERE session_id = ?", (session_id,)
                )
                conn.execute(
                    "DELETE FROM file_type_stats WHERE session_id = ?", (session_id,)
                )
                cur = conn.execute(
                    "DELETE FROM scan_sessions WHERE id = ?", (session_id,)
                )
                conn.commit()
                return cur.rowcount > 0
        except Exception as exc:
            self._logger.debug("AnalyticsQueries: delete_session failed: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Findings
    # ------------------------------------------------------------------

    def get_findings(
        self,
        session_id: str | None = None,
        pii_type: str | None = None,
        severity: str | None = None,
        engine: str | None = None,
        dimension: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Query findings with optional filters and pagination."""
        conn = self._db.connection
        if conn is None:
            return {"findings": [], "total": 0, "limit": limit, "offset": offset}

        scope, params = _scope(session_id)
        conditions = [scope]
        if pii_type:
            conditions.append("pii_type = ?")
            params.append(pii_type)
        if severity:
            conditions.append("severity = ?")
            params.append(severity)
        if engine:
            conditions.append("engine = ?")
            params.append(engine)
        if dimension:
            conditions.append("dimension = ?")
            params.append(dimension)

        where = "WHERE " + " AND ".join(conditions)

        with self._db.lock:
            # where is built from hardcoded column names, not user input
            count_sql = f"SELECT COUNT(*) FROM findings {where}"  # nosec B608
            cur = conn.execute(count_sql, params)
            total = cur.fetchone()[0]

            list_sql = f"SELECT * FROM findings {where} ORDER BY id LIMIT ? OFFSET ?"  # nosec B608
            cur = conn.execute(list_sql, params + [limit, offset])
            rows = [dict(r) for r in cur.fetchall()]

        return {"findings": rows, "total": total, "limit": limit, "offset": offset}

    # ------------------------------------------------------------------
    # Analytical aggregations
    # ------------------------------------------------------------------

    def get_trend_over_time(
        self,
        days: int = 30,
        group_by: str = "day",
    ) -> list[dict[str, Any]]:
        """Get the number of known findings at the end of each period.

        A period contains the latest completed scan of every scan path up to then,
        so repeated scans do not add up and a clean scan lowers the number. Only
        periods with a completed scan are listed; ``sessions`` is their number.

        Args:
            days: Number of days to look back.
            group_by: ``"day"`` or ``"week"`` or ``"month"`` (UTC).
        """
        conn = self._db.connection
        if conn is None:
            return []

        with self._db.lock:
            scans = conn.execute(
                """SELECT scan_path, started_at, total_matches FROM scan_sessions
                   WHERE status = 'completed' ORDER BY started_at"""
            ).fetchall()

        date_format = {"week": "%Y-W%W", "month": "%Y-%m"}.get(group_by, "%Y-%m-%d")
        first = datetime.now(UTC) - timedelta(days=days)
        findings: dict[str, int] = {}
        periods: dict[str, dict[str, Any]] = {}
        for scan in scans:
            findings[scan["scan_path"]] = scan["total_matches"] or 0
            started = datetime.fromisoformat(scan["started_at"])
            if started < first:
                continue
            period = started.strftime(date_format)
            entry = periods.setdefault(period, {"period": period, "sessions": 0})
            entry["sessions"] += 1
            entry["total_findings"] = sum(findings.values())
        return list(periods.values())

    def get_pii_type_distribution(
        self, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Get distribution of PII types."""
        conn = self._db.connection
        if conn is None:
            return []

        scope, params = _scope(session_id)

        sql = f"""
            SELECT pii_type, COUNT(*) AS count,
                   ROUND(AVG(confidence), 3) AS avg_confidence
            FROM findings WHERE {scope}
            GROUP BY pii_type
            ORDER BY count DESC
        """

        with self._db.lock:
            cur = conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def get_severity_breakdown(
        self, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Get findings count by severity level."""
        conn = self._db.connection
        if conn is None:
            return []

        scope, params = _scope(session_id)

        sql = f"""
            SELECT COALESCE(severity, 'UNKNOWN') AS severity, COUNT(*) AS count
            FROM findings WHERE {scope}
            GROUP BY severity
            ORDER BY CASE severity
                WHEN 'CRITICAL' THEN 1
                WHEN 'HIGH' THEN 2
                WHEN 'MEDIUM' THEN 3
                WHEN 'LOW' THEN 4
                ELSE 5
            END
        """

        with self._db.lock:
            cur = conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def get_engine_performance(
        self, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Get findings, detection time in seconds and errors per engine.

        ``processing_time`` is ``None`` if it was not measured (old databases).
        """
        conn = self._db.connection
        if conn is None:
            return []

        scope, params = _scope(session_id)

        sql = f"""
            SELECT engine,
                   SUM(matches_found) AS total_matches,
                   ROUND(SUM(processing_time), 3) AS processing_time,
                   SUM(errors) AS total_errors
            FROM engine_stats WHERE {scope}
            GROUP BY engine
            ORDER BY total_matches DESC
        """

        with self._db.lock:
            cur = conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def get_file_type_analysis(
        self, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Get analysis by file type."""
        conn = self._db.connection
        if conn is None:
            return []

        scope, params = _scope(session_id)

        sql = f"""
            SELECT extension,
                   SUM(files_scanned) AS total_files,
                   SUM(matches_found) AS total_matches
            FROM file_type_stats WHERE {scope}
            GROUP BY extension
            ORDER BY total_matches DESC
        """

        with self._db.lock:
            cur = conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def get_dimension_summary(
        self, session_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Get findings aggregated by privacy dimension."""
        conn = self._db.connection
        if conn is None:
            return []

        scope, params = _scope(session_id)

        sql = f"""
            SELECT dimension, COUNT(*) AS count,
                   COUNT(DISTINCT file_path) AS files_affected,
                   COUNT(DISTINCT engine) AS engines_involved
            FROM findings WHERE {scope}
            GROUP BY dimension
            ORDER BY count DESC
        """

        with self._db.lock:
            cur = conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def get_top_affected_files(
        self,
        session_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Get files with the most findings."""
        conn = self._db.connection
        if conn is None:
            return []

        scope, params = _scope(session_id)

        sql = f"""
            SELECT file_path, COUNT(*) AS findings_count,
                   COUNT(DISTINCT pii_type) AS distinct_types,
                   COUNT(DISTINCT dimension) AS distinct_dimensions
            FROM findings WHERE {scope}
            GROUP BY file_path
            ORDER BY findings_count DESC
            LIMIT ?
        """

        with self._db.lock:
            cur = conn.execute(sql, params + [limit])
            return [dict(r) for r in cur.fetchall()]

    def get_pii_density(
        self,
        session_id: str | None = None,
        top_n: int = 20,
    ) -> list[dict[str, Any]]:
        """Return the directories with the most findings.

        Args:
            session_id: Scope to a single scan session (optional).
            top_n: Number of top directories to return.

        Returns:
            List of dicts with keys ``directory``, ``findings_count``,
            ``distinct_types``, ``distinct_files``, ``density_score``. The score is
            the number of findings per file *with findings*; files without findings
            are not stored. Files in subdirectories count for the subdirectory.
        """
        conn = self._db.connection
        if conn is None:
            return []

        scope, params = _scope(session_id)
        sql = f"""
            SELECT file_path, pii_type, COUNT(*) AS count
            FROM findings WHERE {scope}
            GROUP BY file_path, pii_type
        """  # nosec B608

        counts: dict[str, int] = defaultdict(int)
        types: dict[str, set[str]] = defaultdict(set)
        files: dict[str, set[str]] = defaultdict(set)
        with self._db.lock:
            for row in conn.execute(sql, params):
                directory = os.path.dirname(row["file_path"]) or "."
                counts[directory] += row["count"]
                types[directory].add(row["pii_type"])
                files[directory].add(row["file_path"])

        ranking = sorted(counts, key=lambda d: (-counts[d], d))[:top_n]
        return [
            {
                "directory": d,
                "findings_count": counts[d],
                "distinct_types": len(types[d]),
                "distinct_files": len(files[d]),
                "density_score": round(counts[d] / len(files[d]), 3),
            }
            for d in ranking
        ]

    def get_dashboard_summary(self) -> dict[str, Any]:
        """Get an aggregated summary.

        Session numbers cover the whole history, finding numbers the latest
        completed scan of every scan path (``targets``).
        """
        conn = self._db.connection
        if conn is None:
            return {}

        with self._db.lock:
            sessions = conn.execute(
                """SELECT COUNT(*) AS total, COUNT(DISTINCT CASE
                       WHEN status = 'completed' THEN scan_path END) AS targets,
                       COUNT(CASE WHEN status = 'completed' THEN 1 END) AS completed
                   FROM scan_sessions"""
            ).fetchone()
            findings = conn.execute(
                f"""SELECT COUNT(*) AS total, COUNT(DISTINCT file_path) AS files
                    FROM findings WHERE session_id IN {_LATEST_SCANS}"""  # nosec B608
            ).fetchone()

        return {
            "total_sessions": sessions["total"],
            "completed_sessions": sessions["completed"],
            "targets": sessions["targets"],
            "total_findings": findings["total"],
            "unique_files_with_findings": findings["files"],
            "recent_sessions": self.get_sessions(limit=5)["sessions"],
            "top_pii_types": self.get_pii_type_distribution()[:10],
            "severity_overview": {
                row["severity"]: row["count"] for row in self.get_severity_breakdown()
            },
        }
