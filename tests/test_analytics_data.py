"""Correctness of the stored analytics data (docs/about/dashboard-plan.md, D1 to D11).

These tests run real scans, because every defect they cover was invisible to tests
that filled the database by hand.
"""

import os
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from typer.testing import CliRunner

from pbd_toolkit.analytics import database
from pbd_toolkit.analytics import store as store_module
from pbd_toolkit.analytics.database import AnalyticsDatabase
from pbd_toolkit.analytics.queries import AnalyticsQueries
from pbd_toolkit.analytics.store import AnalyticsStore
from pbd_toolkit.core.cli import app
from pbd_toolkit.core.exceptions import ModelError
from pbd_toolkit.core.scan_runner import ScanRunner

IBAN = "DE89370400440532013000"


@pytest.fixture
def share(tmp_path, monkeypatch):
    """Three files in two folders: two readable with findings, one broken PDF."""
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "share"
    (root / "hr" / "2024").mkdir(parents=True)
    (root / "it").mkdir()
    (root / "hr" / "2024" / "x.txt").write_text(f"IBAN {IBAN} a@example.org\n")
    (root / "it" / "Y.TXT").write_text("b@example.org c@example.org d@example.org\n")
    (root / "it" / "broken.pdf").write_text("not a PDF")
    return root


@pytest.fixture
def scan(tmp_path, monkeypatch):
    def run(path, *options, expect=0):
        arguments = ["scan", str(path), "--regex", "--quiet", "--analytics"]
        arguments += ["--analytics-db", str(tmp_path / "a.db")]
        arguments += ["--output-dir", str(tmp_path / "out"), *options]
        result = CliRunner().invoke(app, arguments)
        assert result.exit_code == expect, result.output
        return result

    return run


@pytest.fixture
def queries(tmp_path):
    """Open the database only when a test asks for it, after the scans."""
    databases = []

    def open_database():
        databases.append(AnalyticsDatabase(str(tmp_path / "a.db")))
        return AnalyticsQueries(databases[-1])

    yield open_database
    for db in databases:
        db.close()


def _set_age(tmp_path, session_id, column, **age):
    conn = sqlite3.connect(tmp_path / "a.db")
    value = (datetime.now(UTC) - timedelta(**age)).isoformat()
    conn.execute(
        f"UPDATE scan_sessions SET {column} = ? WHERE id = ?", (value, session_id)
    )
    conn.commit()
    conn.close()


def test_repeated_scans_do_not_add_up(share, scan, queries):  # D1
    for _ in range(3):
        scan(share)
    q = queries()
    summary = q.get_dashboard_summary()
    assert summary["total_sessions"] == 3
    assert summary["targets"] == 1
    assert summary["total_findings"] == 5
    assert summary["severity_overview"] == {"HIGH": 1, "MEDIUM": 4}
    assert sum(t["count"] for t in q.get_pii_type_distribution()) == 5
    assert sum(d["count"] for d in q.get_dimension_summary()) == 5
    assert q.get_engine_performance()[0]["total_matches"] == 5
    assert q.get_top_affected_files()[0]["findings_count"] == 3
    assert q.get_findings()["total"] == 5


def test_a_fixed_file_disappears_from_the_totals(share, scan, queries):  # D1
    scan(share)
    (share / "it" / "Y.TXT").write_text("nothing")
    scan(share)
    assert queries().get_dashboard_summary()["total_findings"] == 2


def test_density_names_the_folders(share, scan, queries):  # D2
    scan(share)
    ranking = queries().get_pii_density()
    assert [(d["directory"], d["findings_count"]) for d in ranking] == [
        (str(share / "it"), 3),
        (str(share / "hr" / "2024"), 2),
    ]
    assert ranking[0]["density_score"] == 3.0
    assert ranking[1]["distinct_types"] == 2


def test_file_types_have_findings(share, scan, queries):  # D3
    scan(share)
    rows = queries().get_file_type_analysis()
    assert {r["extension"]: (r["total_files"], r["total_matches"]) for r in rows} == {
        ".txt": (2, 5),
        ".pdf": (1, 0),
    }


def test_engine_time_is_measured_also_without_findings(tmp_path, scan, queries):  # D4
    (tmp_path / "clean").mkdir()
    (tmp_path / "clean" / "a.txt").write_text("nothing to see")
    scan(tmp_path / "clean")
    [engine] = queries().get_engine_performance()
    assert engine["engine"] == "regex"
    assert engine["total_matches"] == 0
    assert engine["processing_time"] is not None


def test_trend_is_the_state_at_the_end_of_each_period(
    share, scan, queries, tmp_path
):  # D5
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "o.txt").write_text("o@example.org")
    scan(share)
    scan(tmp_path / "other")
    (share / "it" / "Y.TXT").write_text("nothing")
    (share / "hr" / "2024" / "x.txt").write_text("nothing")
    scan(share)

    q = queries()
    ids = [s["id"] for s in q.get_sessions()["sessions"]][::-1]
    for session_id, days in zip(ids, (40, 5, 2), strict=True):
        _set_age(tmp_path, session_id, "started_at", days=days)

    # The first scan is outside the window but still known on the second day.
    trend = q.get_trend_over_time(days=30)
    assert [(t["total_findings"], t["sessions"]) for t in trend] == [(6, 1), (1, 1)]


def test_a_killed_scan_is_interrupted_and_not_counted(
    share, scan, queries, tmp_path
):  # D6
    scan(share)
    store = AnalyticsStore(str(tmp_path / "a.db"))
    killed = store.create_session(str(share))
    q = queries()
    assert q.get_session_detail(killed)["status"] == "running"

    _set_age(tmp_path, killed, "heartbeat_at", minutes=6)
    assert q.get_session_detail(killed)["status"] == "interrupted"
    assert q.get_sessions(status="interrupted")["total"] == 1
    assert q.get_sessions(status="running")["total"] == 0
    assert q.get_dashboard_summary()["total_findings"] == 5
    store.close()


def test_a_running_scan_sends_heartbeats(tmp_path, monkeypatch, queries):  # D6
    monkeypatch.setattr(store_module, "_HEARTBEAT_SECONDS", 0.01)
    store = AnalyticsStore(str(tmp_path / "a.db"))
    session_id = store.create_session("/data")
    _set_age(tmp_path, session_id, "heartbeat_at", minutes=6)
    q = queries()
    for _ in range(500):
        if q.get_session_detail(session_id)["status"] == "running":
            break
        store._closing.wait(0.01)
    assert q.get_session_detail(session_id)["status"] == "running"
    store.close()
    assert not store._heartbeat.is_alive()


def test_coverage_is_stored(share, scan, queries, tmp_path):  # D7
    scan(share)
    [session] = queries().get_sessions()["sessions"]
    assert session["coverage"]["complete"] is False
    assert session["coverage"]["files"]["failed"] == 1
    assert session["coverage"]["files"]["scanned_completely"] == 2

    output = CliRunner().invoke(app, ["report", "--db", str(tmp_path / "a.db")]).output
    assert "5 findings (0 CRITICAL, 1 HIGH)" in output
    assert "INCOMPLETE" in output


def test_relative_and_absolute_paths_are_one_target(share, scan, queries):  # D8
    scan(share)
    scan("share")
    q = queries()
    assert q.get_dashboard_summary()["targets"] == 1
    assert {s["scan_path"] for s in q.get_sessions()["sessions"]} == {str(share)}
    assert all(
        os.path.isabs(f["file_path"]) for f in q.get_findings(limit=100)["findings"]
    )


@pytest.mark.parametrize(
    ("raised", "status", "error"),
    [
        (ModelError("gliner missing"), "failed", "gliner missing"),
        # Unexpected messages may contain internal details and stay in the log.
        (RuntimeError("/srv/x"), "failed", "Unexpected error (RuntimeError), see the log"),
        (KeyboardInterrupt(), "interrupted", "Stopped by the user"),
    ],
)  # fmt: skip
def test_the_reason_of_a_failure_is_stored(
    share, scan, queries, monkeypatch, raised, status, error
):  # D9
    def fail(self, request):
        raise raised

    monkeypatch.setattr(ScanRunner, "run", fail)
    scan(share, expect=4 if isinstance(raised, ModelError) else _any_failure(raised))
    [session] = queries().get_sessions()["sessions"]
    assert (session["status"], session["error"]) == (status, error)
    assert session["finished_at"]


def _any_failure(raised):
    return 130 if isinstance(raised, KeyboardInterrupt) else 1


def test_stored_findings_match_the_final_result(share, scan, queries):  # D11
    """--min-severity limits the output, not the history."""
    scan(share, "--min-severity", "HIGH")
    q = queries()
    [session] = q.get_sessions()["sessions"]
    assert session["total_matches"] == q.get_findings()["total"] == 5


def test_a_session_deleted_during_the_scan_leaves_no_findings(tmp_path, queries):
    from tests.test_analytics_queries import finding

    store = AnalyticsStore(str(tmp_path / "a.db"))
    session_id = store.create_session("/data")
    q = queries()
    assert q.delete_session(session_id)
    store.complete_session(session_id, findings=[finding("/data/a", "REGEX_EMAIL")])
    store.close()
    count = q._db.connection.execute("SELECT COUNT(*) FROM findings").fetchone()[0]
    assert count == 0


def test_a_failure_does_not_overwrite_a_stored_result(tmp_path, queries):
    store = AnalyticsStore(str(tmp_path / "a.db"))
    session_id = store.create_session("/data")
    store.complete_session(session_id, total_files=1)
    store.record_exception(session_id, RuntimeError("the report could not be written"))
    store.close()
    assert queries().get_session_detail(session_id)["status"] == "completed"


class TestMigration:
    @pytest.fixture
    def version_1(self, tmp_path):
        conn = sqlite3.connect(tmp_path / "a.db")
        conn.executescript(database._SCHEMA_V1 + "PRAGMA user_version = 1;")
        now = datetime.now(UTC).isoformat()
        for session_id, status in (("done", "completed"), ("killed", "running")):
            conn.execute(
                "INSERT INTO scan_sessions (id, started_at, status, scan_path, "
                "total_matches) VALUES (?, ?, ?, '/data', 1)",
                (session_id, now, status),
            )
            conn.execute(
                "INSERT INTO findings (session_id, file_path, pii_type, engine) "
                "VALUES (?, '/data/a.txt', 'REGEX_EMAIL', 'regex')",
                (session_id,),
            )
        conn.commit()
        conn.close()

    def test_keeps_the_data(self, version_1, queries, tmp_path):
        q = queries()
        done = q.get_session_detail("done")
        assert done["coverage"] is None  # Unknown, not complete.
        assert q.get_session_detail("killed")["status"] == "interrupted"
        assert q.get_dashboard_summary()["total_findings"] == 1
        assert q.get_dashboard_summary()["severity_overview"] == {"UNKNOWN": 1}
        output = CliRunner().invoke(app, ["report", "--db", str(tmp_path / "a.db")])
        assert "[completeness unknown]" in output.output

    def test_a_failed_migration_changes_nothing(
        self, version_1, tmp_path, monkeypatch, queries
    ):
        broken = "ALTER TABLE scan_sessions ADD COLUMN coverage TEXT; NOT SQL"
        with monkeypatch.context() as patch:
            patch.setattr(database, "_MIGRATIONS", (database._SCHEMA_V1, broken))
            assert not AnalyticsDatabase(str(tmp_path / "a.db")).is_available
        assert queries().get_session_detail("done")["status"] == "completed"
