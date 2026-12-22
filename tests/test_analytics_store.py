"""Tests for the analytics store module."""

import os

import pytest

from pbd_toolkit.analytics.database import AnalyticsDatabase
from pbd_toolkit.analytics.store import AnalyticsStore
from pbd_toolkit.core.statistics import EngineUsage
from tests.test_analytics_queries import finding


@pytest.fixture
def tmp_db(tmp_path):
    """Provide a temporary database path."""
    return str(tmp_path / "test_analytics.db")


@pytest.fixture
def store(tmp_db):
    """Provide an AnalyticsStore with a temporary database."""
    s = AnalyticsStore(db_path=tmp_db)
    yield s
    s.close()


class TestAnalyticsDatabase:
    """Tests for the low-level database module."""

    def test_creates_db_file(self, tmp_db):
        db = AnalyticsDatabase(db_path=tmp_db)
        assert os.path.exists(tmp_db)
        db.close()

    def test_schema_version(self, tmp_db):
        db = AnalyticsDatabase(db_path=tmp_db)
        assert db.is_available
        cur = db.connection.execute("PRAGMA user_version;")
        version = cur.fetchone()[0]
        assert version == 2
        db.close()

    def test_tables_created(self, tmp_db):
        db = AnalyticsDatabase(db_path=tmp_db)
        cur = db.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = {row[0] for row in cur.fetchall()}
        assert "scan_sessions" in tables
        assert "findings" in tables
        assert "engine_stats" in tables
        assert "file_type_stats" in tables
        db.close()

    def test_close_and_reopen(self, tmp_db):
        db = AnalyticsDatabase(db_path=tmp_db)
        db.close()
        assert not db.is_available
        # Re-open should work (idempotent schema)
        db2 = AnalyticsDatabase(db_path=tmp_db)
        assert db2.is_available
        db2.close()


class TestAnalyticsStore:
    """Tests for the high-level store."""

    def test_create_session(self, store):
        sid = store.create_session(
            scan_path="/data", config_summary={"engines": ["regex"]}
        )
        assert isinstance(sid, str)
        assert len(sid) == 32  # hex UUID

    def test_complete_session(self, store):
        sid = store.create_session(scan_path="/data")
        store.complete_session(
            session_id=sid,
            total_files=100,
            files_processed=95,
            total_errors=5,
            duration_sec=12.5,
            findings=[finding("/data/a.txt", "REGEX_EMAIL")] * 42,
        )
        # Verify via raw query
        conn = store._db.connection
        cur = conn.execute(
            "SELECT status, total_matches FROM scan_sessions WHERE id = ?", (sid,)
        )
        row = cur.fetchone()
        assert row["status"] == "completed"
        assert row["total_matches"] == 42

    def test_fail_session(self, store):
        sid = store.create_session(scan_path="/data")
        store.fail_session(sid, "something broke")
        conn = store._db.connection
        cur = conn.execute(
            "SELECT status, error FROM scan_sessions WHERE id = ?", (sid,)
        )
        assert tuple(cur.fetchone()) == ("failed", "something broke")

    def test_findings_are_stored_without_their_text(self, store):
        sid = store.create_session(scan_path="/data")
        store.complete_session(
            sid,
            findings=[
                finding("/data/file.pdf", "REGEX_EMAIL"),
                finding("/data/file.pdf", "REGEX_IBAN"),
            ],
        )
        rows = store._db.connection.execute("SELECT * FROM findings").fetchall()
        assert [(r["pii_type"], r["dimension"]) for r in rows] == [
            ("REGEX_EMAIL", "contact_information"),
            ("REGEX_IBAN", "financial"),
        ]
        assert not any("secret" in map(str, tuple(row)) for row in rows)

    def test_engine_and_file_type_stats(self, store):
        sid = store.create_session(scan_path="/data")
        store.complete_session(
            sid,
            findings=[finding("/data/A.PDF", "REGEX_EMAIL")] * 3,
            files_by_extension={".pdf": 20, ".txt": 1},
            engine_usage={
                "regex": EngineUsage(seconds=1.5),
                "gliner": EngineUsage(seconds=2.0, errors=4),
            },
        )
        conn = store._db.connection
        engines = conn.execute(
            "SELECT engine, matches_found, processing_time, errors FROM engine_stats"
        )
        assert [tuple(r) for r in engines] == [
            ("gliner", 0, 2.0, 4),
            ("regex", 3, 1.5, 0),
        ]
        types = conn.execute(
            "SELECT extension, files_scanned, matches_found FROM file_type_stats"
        )
        assert [tuple(r) for r in types] == [(".pdf", 20, 3), (".txt", 1, 0)]

    def test_is_available(self, store):
        assert store.is_available

    def test_graceful_degradation_bad_path(self):
        """Store should not crash on invalid DB path."""
        s = AnalyticsStore(
            db_path="/nonexistent/dir/that/really/does/not/exist/db.sqlite"
        )
        # create_session should return an ID even if DB is unavailable
        sid = s.create_session(scan_path="/data")
        assert isinstance(sid, str)
        s.close()
