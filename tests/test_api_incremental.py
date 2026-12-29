"""Authenticated end-to-end coverage of the API scan cache."""

import os
import sqlite3
import stat
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.core.scan_cache import ScanCache
from pbd_toolkit.core.scan_runner import ScanRunner

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from pbd_toolkit.api.app import create_app

pytestmark = pytest.mark.integration
SCANS = "/api/v1/scans"


@pytest.fixture
def api(tmp_path):
    data = tmp_path / "input"
    data.mkdir()
    app = create_app(
        analytics_db_path=str(tmp_path / "analytics.db"),
        allowed_scan_roots=[str(data)],
        api_key="test-key",
        scan_workers=2,
        rate_limit=2000,
        scan_rate_limit=50,
    )
    service = app.state.scanner_service
    with TestClient(app, headers={"Authorization": "Bearer test-key"}) as client:
        yield client, data
        cache = service._cache_dir
        cache_dir = Path(cache.name) if cache else None
    if cache_dir is not None:
        assert not cache_dir.exists()


def _submit(api, **options):
    client, data = api
    response = client.post(
        SCANS, json={"path": str(data), "incremental": True, **options}
    )
    assert response.status_code == 202, response.text
    return response.json()["session_id"]


def _wait(api, sid, expected="completed"):
    client, _ = api
    end = time.monotonic() + 20
    while time.monotonic() < end:
        response = client.get(f"{SCANS}/{sid}")
        assert response.status_code == 200
        data = response.json()
        if data["status"] != "running":
            assert data["status"] == expected, data
            return data
        time.sleep(0.05)
    pytest.fail("API scan did not finish")


def _scan(api, **options):
    return _wait(api, _submit(api, **options))


def test_cache_effective_mode_and_rechecks(api, monkeypatch):
    client, data = api
    clean = data / "note.txt"
    clean.write_text("nothing here")
    requests = []
    run = ScanRunner.run

    def observe(self, request):
        requests.append(request)
        return run(self, request)

    monkeypatch.setattr(ScanRunner, "run", observe)
    first = _scan(api)
    second = _scan(api)
    assert first["coverage"]["files"]["scanned_completely"] == 1
    assert second["coverage"]["complete"]
    assert second["coverage"]["files"]["unchanged"] == 1
    assert second["coverage"]["files"]["scanned_completely"] == 0
    assert second["total_matches"] == second["total_errors"] == 0

    disabled = _scan(api, incremental=False)
    assert disabled["coverage"]["files"]["scanned_completely"] == 1
    for request, enabled in zip(requests, (True, True, False), strict=True):
        assert request.incremental is request.config.scan.use_incremental is enabled
        assert request.cache_path == request.config.scan.cache_path
        assert bool(request.cache_path) is enabled
        stored = client.app.state.analytics_queries.get_session_detail(
            request.analytics_session_id
        )
        assert stored["config_summary"]["incremental"] is enabled
        assert "cache_path" not in stored["config_summary"]

    cache = Path(requests[0].cache_path)
    assert not cache.is_relative_to(data)
    if os.name == "posix":
        assert stat.S_IMODE(cache.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(cache.stat().st_mode) == 0o600
    # Change bytes without changing size or modification time.
    before = clean.stat()
    clean.write_text("changed here")
    os.utime(clean, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert clean.stat().st_size == before.st_size
    assert _scan(api)["coverage"]["files"]["scanned_completely"] == 1

    (data / "contact.txt").write_text("alice@example.test")
    for _ in range(2):
        result = _scan(api)
        assert result["total_matches"] == 1
        assert result["coverage"]["files"]["unchanged"] == 1
    with closing(sqlite3.connect(cache)) as db:
        assert db.execute("SELECT path FROM file_cache").fetchall() == [(str(clean),)]

    # A stricter rule filters the email, and then relaxing it must reveal it again.
    strict = _scan(api, min_confidence=0.99)
    assert strict["total_matches"] == 0
    assert strict["coverage"]["files"]["scanned_completely"] == 2
    assert _scan(api)["total_matches"] == 1


def test_partial_results_are_retried(api, monkeypatch):
    _, data = api
    (data / "sample.txt").write_text("ordinary text")

    def fail(*args, **kwargs):
        raise EngineError("synthetic incomplete operation")

    with monkeypatch.context() as patch:
        patch.setattr(RegexEngine, "detect", fail)
        failed = _scan(api)
        assert failed["coverage"]["files"]["partly_scanned"] == 1
        assert not failed["coverage"]["complete"]
    assert _scan(api)["coverage"]["files"]["scanned_completely"] == 1
    assert _scan(api)["coverage"]["files"]["unchanged"] == 1


def test_parallel_first_scans_share_private_cache(api, monkeypatch):
    client, data = api
    for name in ("left", "right"):
        folder = data / name
        folder.mkdir()
        (folder / "test.txt").write_text("ordinary text")
    barrier = threading.Barrier(2)
    run = ScanRunner.run

    def concurrent_run(self, request):
        barrier.wait(timeout=10)
        return run(self, request)

    with monkeypatch.context() as patch:
        patch.setattr(ScanRunner, "run", concurrent_run)
        ids = [_submit((client, data / name)) for name in ("left", "right")]
        for sid in ids:
            assert _wait(api, sid)["coverage"]["files"]["scanned_completely"] == 1
    assert _scan(api)["coverage"]["files"]["unchanged"] == 2


def test_declines_client_paths_and_disabled_cache_creates_nothing(api, tmp_path):
    client, data = api
    requested = tmp_path / "client.db"
    response = client.post(
        SCANS,
        json={"path": str(data), "incremental": True, "cache_path": str(requested)},
    )
    assert response.status_code == 422
    assert not requested.exists()
    (data / "a.txt").write_text("nothing here")
    response = client.post(SCANS, json={"path": str(data), "client_trace": "opaque"})
    assert response.status_code == 202
    result = _wait(api, response.json()["session_id"])
    assert result["coverage"]["files"]["scanned_completely"] == 1
    assert client.app.state.scanner_service._cache_dir is None


def test_rejects_cache_inside_scan_root(api, monkeypatch):
    client, data = api
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(data))
    response = client.post(SCANS, json={"path": str(data), "incremental": True})
    assert response.status_code == 400
    assert str(data) not in response.text
    assert not list(data.iterdir())


def test_unavailable_cache_cannot_report_success(api, monkeypatch):
    monkeypatch.setattr(ScanCache, "_open", lambda self: None)
    result = _wait(api, _submit(api), expected="failed")
    assert result["coverage"] is None


def test_profile_uses_effective_values_in_runner_and_analytics(api, monkeypatch):
    client, data = api
    (data / "file.txt").write_text("nothing here")
    requests = []
    run = ScanRunner.run

    def observe(self, request):
        requests.append(request)
        return run(self, request)

    monkeypatch.setattr(ScanRunner, "run", observe)
    result = _scan(
        api,
        profile="DEEP",
        engines=["regex"],
        deduplicate=False,
        text_chunk_size=0,
        context_chars=15,
        min_confidence=0.25,
    )
    assert result["total_files"] == 1
    (request,) = requests
    assert request.config.use_regex
    assert not request.config.use_ner and not request.config.use_pydantic_ai
    assert not request.enable_deduplication and not request.config.enable_deduplication
    assert request.config.text_chunk_size == 0
    assert request.config.context_chars == 15
    assert request.min_confidence == request.config.min_confidence == 0.25
    detail = client.app.state.analytics_queries.get_session_detail(result["session_id"])
    assert detail["config_summary"] == {
        "profile": "deep",
        "engines": ["regex"],
        "deduplicate": False,
        "incremental": True,
    }
