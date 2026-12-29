"""Opt-in retention against isolated databases with synthetic metadata."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from threading import Event

import pytest
from typer.testing import CliRunner

from pbd_toolkit.analytics import database, retention
from pbd_toolkit.analytics.database import AnalyticsDatabase
from pbd_toolkit.analytics.queries import AnalyticsQueries
from pbd_toolkit.analytics.retention import PruneError, prune_sessions
from pbd_toolkit.analytics.store import AnalyticsStore
from pbd_toolkit.core.cli import app
from tests.test_analytics_queries import finding

NOW = datetime(2025, 6, 30, 12, 0, 0, 123456, tzinfo=UTC)
CUTOFF = NOW - timedelta(days=30)
OLD = "2001-01-01T00:00:00+00:00"
PRIVATE = "private@example.test"
EMPTY = {"scan_sessions": 0, "findings": 0, "engine_stats": 0, "file_type_stats": 0}
ONE = {"scan_sessions": 1, "findings": 2, "engine_stats": 1, "file_type_stats": 2}


@pytest.fixture
def path(tmp_path):
    return tmp_path / f"{PRIVATE} #1.db"


def _session(store, source="cli"):
    sid = store.create_session(f"/synthetic/{PRIVATE}", {"label": PRIVATE}, source)
    store.complete_session(
        sid,
        findings=[
            finding(f"/synthetic/{PRIVATE}.pdf", "REGEX_EMAIL"),
            finding(f"/synthetic/{PRIVATE}.txt", "REGEX_EMAIL"),
        ],
    )
    with store._db.connection as conn:
        conn.execute(
            "UPDATE scan_sessions SET finished_at = ? WHERE id = ?", (OLD, sid)
        )
    return sid


def _prune(path, *, source="all", execute=False):
    return prune_sessions(
        path, retention_days=30, source=source, execute=execute, now=NOW
    )


def _cli(path, *flags, language="en"):
    return CliRunner().invoke(
        app,
        [
            "prune",
            "--db",
            str(path),
            "--retention-days",
            "30",
            "--source",
            "all",
            *flags,
        ],
        env={"LANGUAGE": language},
    )


def test_strict_utc_boundary_and_uncertain_records_are_kept(path):
    rows = [
        ("before", (CUTOFF - timedelta(microseconds=1)).isoformat(), "completed"),
        ("equal", CUTOFF.isoformat(), "completed"),
        ("after", (CUTOFF + timedelta(microseconds=1)).isoformat(), "completed"),
        ("equal-local", "2025-05-31T14:00:00.123456+02:00", "completed"),
        ("before-local", "2025-05-31T14:00:00.123455+02:00", "completed"),
        ("missing", None, "completed"),
        ("naive", "2000-02-01 01:02:03", "completed"),
        ("invalid", "not a time", "completed"),
        ("bad-offset", "2000-02-01T01:02:03+00:65", "completed"),
        ("bad-date", "2000-02-31T01:02:03Z", "completed"),
        ("failed", OLD, "failed"),
        ("stopped", OLD, "interrupted"),
        ("no-heartbeat", OLD, "running"),
    ]
    with closing(AnalyticsDatabase(str(path))) as db:
        with db.connection as conn:
            conn.executemany(
                """INSERT INTO scan_sessions(id, finished_at, status, started_at, scan_path)
                   VALUES (?, ?, ?, '2000-01-01', '/synthetic')""",
                rows,
            )
        counts = prune_sessions(
            path,
            retention_days=30,
            source="all",
            execute=True,
            now=NOW.astimezone(timezone(timedelta(hours=-5))),
        )
        assert counts == {**EMPTY, "scan_sessions": 2}
        assert {r[0] for r in conn.execute("SELECT id FROM scan_sessions")} == {
            sid for sid, _, _ in rows
        } - {"before", "before-local"}


def test_invalid_policy_never_opens_a_database(path):
    for days in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            prune_sessions(path, retention_days=days, source="all", execute=True)
    with pytest.raises(ValueError):
        prune_sessions(
            path, retention_days=1, source="all", now=NOW.replace(tzinfo=None)
        )
    with pytest.raises(ValueError):
        prune_sessions(path, retention_days=1, source="all", execute="false")
    assert not path.exists()


def test_empty_disabled_scoped_and_repeatable(path):
    with closing(AnalyticsStore(str(path))) as store:
        assert _prune(path, execute=True) == EMPTY
        cli = _session(store)
        api = _session(store, "api")
    # Reopening an old database or reading a report never activates retention.
    with closing(AnalyticsDatabase(str(path))) as db:
        queries = AnalyticsQueries(db)
        assert queries.get_sessions()["total"] == 2
        assert _prune(path, source="cli") == ONE
        assert _prune(path, source="api", execute=True) == ONE
        assert _prune(path, source="api", execute=True) == EMPTY
        assert queries.get_session_detail(api) is None
        assert queries.get_session_detail(cli)["total_matches"] == 2
        assert queries.get_dashboard_summary()["total_findings"] == 2
        assert db.connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert queries.delete_session(cli)
        assert _prune(path) == EMPTY


def test_cli_preview_then_execute_is_count_only(path, caplog):
    with closing(AnalyticsStore(str(path))) as store:
        sid = _session(store)
    for flags in ([], ["--dry-run"], ["--execute"]):
        result = _cli(path, *flags)
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {"dry_run": "--execute" not in flags, **ONE}
        for secret in (PRIVATE, str(path), sid, "/synthetic"):
            assert secret not in result.output + caplog.text
    assert _prune(path) == EMPTY
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    report = CliRunner().invoke(app, ["report", "--db", str(path), "--format", "json"])
    assert report.exit_code == 0
    assert json.loads(report.output)["total_sessions"] == 0


def test_cli_rejects_ambiguous_or_invalid_deletion(path):
    with closing(AnalyticsStore(str(path))) as store:
        _session(store)
    result = _cli(path, "--execute", "--dry-run", language="de")
    assert result.exit_code == 2
    assert "Wählen Sie" in result.output
    for args in (
        [],
        ["--source", "all"],
        ["--retention-days", "30"],
        ["--retention-days", "0", "--source", "all"],
        ["--retention-days", "-1", "--source", "all"],
        ["--retention-days", "999999999", "--source", "all"],
        ["--retention-days", "1", "--source", PRIVATE],
    ):
        result = CliRunner().invoke(
            app, ["prune", "--db", str(path), "--execute", *args]
        )
        assert result.exit_code == 2
        assert PRIVATE not in result.output
    assert _prune(path) == ONE


def test_missing_invalid_or_future_database_fails_without_path_disclosure(path, caplog):
    for flags in ([], ["--execute"]):
        result = _cli(path, *flags)
        assert result.exit_code == 1
        assert PRIVATE not in result.output
        assert not path.exists()
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA user_version = 99")
    assert _cli(path, "--execute").exit_code == 1
    path.write_text("invalid database")
    result = _cli(path, "--execute")
    assert result.exit_code == 1
    assert PRIVATE not in result.output + caplog.text


def test_legacy_database_does_not_require_migration(path):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(database._SCHEMA_V1 + "PRAGMA user_version = 1;")
        conn.executemany(
            """INSERT INTO scan_sessions(id, started_at, finished_at, status, scan_path)
               VALUES (?, ?, ?, 'completed', '/synthetic')""",
            [("eligible", OLD, "2001-01-01T00:00:01Z"), ("unknown", OLD, None)],
        )
    before = path.read_bytes()
    assert _prune(path)["scan_sessions"] == 1
    assert path.read_bytes() == before
    assert _prune(path, execute=True)["scan_sessions"] == 1
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.execute("SELECT id FROM scan_sessions").fetchall() == [("unknown",)]


@pytest.mark.parametrize("silent", [True, False])
def test_delete_failure_rolls_back_all_tables_and_redacts_errors(path, caplog, silent):
    with closing(AnalyticsStore(str(path))) as store:
        _session(store)
    with closing(sqlite3.connect(path)) as conn:
        action = "IGNORE" if silent else "ABORT, 'private@example.test'"
        conn.execute(
            f"""CREATE TRIGGER reject_delete BEFORE DELETE ON scan_sessions
                BEGIN SELECT RAISE({action}); END"""
        )
    with pytest.raises(PruneError) as err:
        _prune(path, execute=True)
    result = _cli(path, "--execute")
    assert result.exit_code == 1
    assert PRIVATE not in result.output + caplog.text + str(err.value)
    assert _prune(path) == ONE


def test_concurrent_reader_and_completing_scan(path, monkeypatch):
    selecting, proceed = Event(), Event()
    expired = retention._expired

    def pause_in_selection(value, cutoff):
        selecting.set()
        assert proceed.wait(10)
        return expired(value, cutoff)

    monkeypatch.setattr(retention, "_expired", pause_in_selection)
    with closing(AnalyticsStore(str(path))) as store, ThreadPoolExecutor(2) as pool:
        old = _session(store)
        active = store.create_session("/synthetic/active")
        pruning = pool.submit(_prune, path, execute=True)
        try:
            assert selecting.wait(10)
            # WAL readers still see a consistent snapshot. No second writer can
            # intervene between selection and deletion.
            with closing(sqlite3.connect(path, timeout=0)) as reader:
                assert (
                    reader.execute("SELECT count(*) FROM findings").fetchone()[0] == 2
                )
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    reader.execute("BEGIN IMMEDIATE")
            finishing = pool.submit(
                store.complete_session,
                active,
                findings=[finding("/synthetic/new.txt", "REGEX_EMAIL")],
            )
        finally:
            proceed.set()
        assert pruning.result(timeout=10) == ONE
        finishing.result(timeout=10)
        queries = AnalyticsQueries(store._db)
        assert queries.get_session_detail(old) is None
        assert queries.get_session_detail(active)["total_matches"] == 1
        assert store._db.connection.execute("PRAGMA foreign_key_check").fetchall() == []
