"""Verify explicit closure without relying on GC timing or Python 3.13 warnings."""

import sqlite3

import pytest

from pbd_toolkit.analytics import database
from pbd_toolkit.analytics.queries import AnalyticsQueries
from pbd_toolkit.core.cli import report
from pbd_toolkit.core.scan_cache import ScanCache


@pytest.fixture
def connections(monkeypatch):
    opened = []
    connect = sqlite3.connect

    def track(*args, **kwargs):
        conn = connect(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", track)
    yield opened
    for conn in opened:
        conn.close()


def _assert_closed(connections):
    assert connections
    for conn in connections:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            conn.execute("SELECT 1")


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_report_closes_database(tmp_path, connections, output_format):
    path = tmp_path / "report.db"
    path.touch()
    report(db=str(path), last=1, output_format=output_format)
    _assert_closed(connections)


def test_report_closes_database_on_query_failure(tmp_path, connections, monkeypatch):
    def fail(self, limit):
        raise sqlite3.OperationalError("query failed")

    path = tmp_path / "report.db"
    path.touch()
    monkeypatch.setattr(AnalyticsQueries, "get_sessions", fail)
    with pytest.raises(sqlite3.OperationalError, match="query failed"):
        report(db=str(path), last=1, output_format="json")
    _assert_closed(connections)


@pytest.mark.parametrize("factory", [ScanCache, database.AnalyticsDatabase])
def test_corrupt_database_closes_connection_during_setup(
    tmp_path, connections, factory
):
    path = tmp_path / "corrupt.db"
    path.write_bytes(b"not a database" * 100)
    factory(str(path))
    _assert_closed(connections)


def test_migration_failure_closes_connection(tmp_path, connections, monkeypatch):
    monkeypatch.setattr(database, "_MIGRATIONS", ("INVALID SQL;",))
    db = database.AnalyticsDatabase(str(tmp_path / "analytics.db"))
    assert not db.is_available
    _assert_closed(connections)


def test_invalid_worker_count_rejected_before_opening_databases(tmp_path, connections):
    pytest.importorskip("fastapi")
    from pbd_toolkit.api.app import create_app

    with pytest.raises(ValueError, match="workers"):
        create_app(
            analytics_db_path=str(tmp_path / "api.db"),
            allow_unauthenticated=True,
            scan_workers=-1,
        )
    assert not connections
