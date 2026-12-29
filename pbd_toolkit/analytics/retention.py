"""Preview and prune completed sessions in an existing analytics database."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Accept explicit offsets and at most the store's microsecond precision.
# fromisoformat alone normalizes some invalid offsets and accepts any separator.
_FINISHED_AT = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:[0-5]\d)",
    re.ASCII,
)


class PruneError(Exception):
    """Maintenance failed. Never expose database paths, row data or SQL errors."""


def _expired(finished_at: object, cutoff: datetime) -> bool:
    # SQLite date functions round away the store's microsecond precision.
    if not isinstance(finished_at, str) or not _FINISHED_AT.fullmatch(finished_at):
        return False
    try:
        finished = datetime.fromisoformat(finished_at)
    except ValueError:
        return False
    return finished < cutoff


def prune_sessions(
    db_path: str | Path,
    *,
    retention_days: int,
    source: str,
    execute: bool = False,
    now: datetime | None = None,
) -> dict[str, int]:
    """Count eligible records, deleting them only on explicit request.

    The scope is a single database and one of cli, api or all sources.
    Only completed sessions with a known end strictly before the UTC cutoff
    qualify. A preview never reserves a set of rows for later deletion.
    """
    if type(retention_days) is not int or retention_days < 1:
        raise ValueError("Retention requires a positive whole number of days")
    if source not in ("cli", "api", "all") or not isinstance(execute, bool):
        raise ValueError("Invalid retention scope or execution mode")
    clock = now if now is not None else datetime.now(UTC)
    if clock.utcoffset() is None:
        raise ValueError("The retention clock must be timezone-aware")
    try:
        cutoff = clock.astimezone(UTC) - timedelta(days=retention_days)
    except OverflowError:
        raise ValueError("Retention period out of range") from None

    # AnalyticsDatabase normally creates and migrates files. Maintenance must
    # do neither, including on a typo in the path or a version 1 database.
    try:
        mode = "rw" if execute else "ro"
        uri = f"{Path(db_path).absolute().as_uri()}?mode={mode}"
        with closing(sqlite3.connect(uri, uri=True)) as conn, conn:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA temp_store = MEMORY")
            conn.execute("BEGIN IMMEDIATE" if execute else "BEGIN")
            if conn.execute("PRAGMA user_version").fetchone()[0] not in (1, 2):
                raise PruneError("Unsupported analytics schema")

            # Freeze the IDs once, after acquiring the writer lock for deletion.
            # No path or finding data is read into Python.
            conn.create_function("expired", 1, lambda value: _expired(value, cutoff))
            conn.execute(
                """CREATE TEMP TABLE eligible AS
                   SELECT id FROM scan_sessions
                   WHERE status = 'completed' AND id IS NOT NULL
                     AND (? = 'all' OR source = ?) AND expired(finished_at)""",
                (source, source),
            )
            counts = {}
            # Only these fixed identifiers are interpolated. Delete children first.
            for table, key in (
                ("findings", "session_id"),
                ("engine_stats", "session_id"),
                ("file_type_stats", "session_id"),
                ("scan_sessions", "id"),
            ):
                target = f"{table} WHERE {key} IN (SELECT id FROM temp.eligible)"
                count = conn.execute(f"SELECT COUNT(*) FROM {target}").fetchone()[0]  # nosec B608
                if execute:
                    deleted = conn.execute(f"DELETE FROM {target}").rowcount  # nosec B608
                    if deleted != count:
                        raise PruneError("Unexpected deletion count")
                counts[table] = count
            return counts
    except (sqlite3.Error, OSError):
        raise PruneError("Analytics maintenance failed") from None
