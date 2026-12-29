"""Regression tests for the REST API scan pipeline.

These exercise ``ScannerService._run_scan`` end-to-end against the current core
scanner API. They guard against the drift fixed in #75, where the API used to
call ``FileScanner(config=..., logger=...)``, ``scanner.scan()`` without a path,
and read non-existent ``ScanResult`` fields (``total_files``/``processed_files``).

The scan uses only the regex engine, which is always available, so the test is
hermetic and needs no optional ML/LLM dependencies.
"""

from __future__ import annotations

import pytest

from pbd_toolkit.analytics.queries import AnalyticsQueries
from pbd_toolkit.analytics.store import AnalyticsStore
from pbd_toolkit.api.scanner_service import ScannerService
from pbd_toolkit.core.scan_options import ScanOptions
from pbd_toolkit.core.scanner import ScanResult
from pbd_toolkit.core.statistics import Statistics

pytestmark = pytest.mark.integration


def test_run_scan_pipeline_completes(tmp_path):
    """A regex scan over a temp directory completes and records results."""
    scan_dir = tmp_path / "data"
    scan_dir.mkdir()
    (scan_dir / "sample.txt").write_text(
        "Contact: john.doe@example.com IBAN DE89370400440532013000\n"
    )

    store = AnalyticsStore(db_path=str(tmp_path / "analytics.db"))
    service = ScannerService(store, allowed_scan_roots=[str(scan_dir)])
    try:
        session_id = service.start_scan(str(scan_dir), engines=["regex"])
        # shutdown() waits for the worker thread, making the scan deterministic.
        service.shutdown()
        # Query while the store connection is still open.
        session = AnalyticsQueries(store._db).get_session_detail(session_id)
    finally:
        store.close()

    assert session is not None
    assert session["status"] == "completed"
    assert session["total_files"] == 1
    assert session["files_processed"] == 1
    # The sample contains at least an email and an IBAN, both regex-detectable.
    assert session["total_matches"] >= 1


def test_run_scan_invalid_path_marks_session_failed(tmp_path):
    """A scan whose path is not a directory ends in a failed session."""
    store = AnalyticsStore(db_path=str(tmp_path / "analytics.db"))
    missing = tmp_path / "does-not-exist"
    # Allow the parent root so the path passes start_scan's allowed-root check
    # but fails the directory check inside _run_scan.
    service = ScannerService(store, allowed_scan_roots=[str(tmp_path)])
    try:
        session_id = store.create_session(scan_path=str(missing), source="api")
        service._run_scan(session_id, ScanOptions(path=str(missing), regex=True))
        service.shutdown()
        session = AnalyticsQueries(store._db).get_session_detail(session_id)
    finally:
        store.close()

    assert session is not None
    assert session["status"] == "failed"
    assert session["error"] == f"Path is not a directory: {missing}"


def test_statistics_maps_scan_result_fields():
    """Field-mapping guard: Statistics consumes the real ScanResult fields.

    Locks in the correct attribute names (``total_files_found`` /
    ``files_processed``) so the API mapping cannot silently drift again.
    """
    result = ScanResult(
        total_files_found=7,
        files_processed=5,
        extension_counts={".txt": 5},
        errors={},
    )
    stats = Statistics()
    stats.update_from_scan_result(
        total_files=result.total_files_found,
        files_processed=result.files_processed,
        extension_counts=result.extension_counts,
        errors=result.errors,
    )

    assert stats.total_files_found == 7
    assert stats.files_processed == 5
    assert stats.extension_counts == {".txt": 5}


def test_run_scan_applies_profile_values(tmp_path, monkeypatch):
    """Regression: the API accepted ``profile`` but never applied it.

    Profile 'ci' sets ``fail_on_severity: HIGH``; the ScanRequest handed to the
    runner must carry it.  Explicit request values (deduplicate=True) must survive
    the merge.
    """
    from pbd_toolkit.core.scan_runner import ScanRunner

    scan_dir = tmp_path / "data"
    scan_dir.mkdir()
    (scan_dir / "sample.txt").write_text("nothing to see\n")

    captured: dict[str, object] = {}

    def fake_run(self, request):
        captured["request"] = request

    monkeypatch.setattr(ScanRunner, "run", fake_run)

    store = AnalyticsStore(db_path=str(tmp_path / "analytics.db"))
    service = ScannerService(store, allowed_scan_roots=[str(scan_dir)])
    try:
        service.start_scan(
            str(scan_dir), engines=["regex"], profile="ci", deduplicate=True
        )
        service.shutdown()
    finally:
        store.close()

    request = captured["request"]
    assert request.fail_on_severity == "HIGH"
    assert request.config.fail_on_severity == "HIGH"
    assert request.enable_deduplication is True


def test_start_scan_uses_the_resolved_path(tmp_path):
    """The validated realpath, not the caller's string, is what gets scanned.

    Validating one string and scanning another would leave a window in which a
    symlink can be re-pointed outside the allowed roots.
    """
    import os

    root = tmp_path / "root"
    real = root / "real"
    real.mkdir(parents=True)
    (real / "a.txt").write_text("nothing")
    link = root / "link"
    os.symlink(real, link)

    store = AnalyticsStore(db_path=str(tmp_path / "analytics.db"))
    service = ScannerService(store, allowed_scan_roots=[str(root)])
    try:
        session_id = service.start_scan(str(link), engines=["regex"])
        service.shutdown()
        session = AnalyticsQueries(store._db).get_session_detail(session_id)
    finally:
        store.close()

    assert session is not None
    assert session["scan_path"] == os.path.realpath(real)
    assert "link" not in session["scan_path"]


def test_symlink_escaping_the_root_is_rejected_without_listing_roots(tmp_path):
    import os

    import pytest

    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, root / "escape")

    store = AnalyticsStore(db_path=str(tmp_path / "analytics.db"))
    service = ScannerService(store, allowed_scan_roots=[str(root)])
    try:
        with pytest.raises(ValueError) as excinfo:
            service.start_scan(str(root / "escape"), engines=["regex"])
    finally:
        service.shutdown()
        store.close()
    # The caller's own path may be echoed; the configured roots must not be.
    assert "Allowed roots" not in str(excinfo.value)
    assert str(service._allowed_roots) not in str(excinfo.value)


def test_service_scans_image_metadata(tmp_path):
    from PIL import Image, PngImagePlugin

    folder = tmp_path / "scan"
    folder.mkdir()
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "api@example.test")
    Image.new("RGB", (32, 32)).save(folder / "photo.png", pnginfo=info)
    store = AnalyticsStore(db_path=str(tmp_path / "analytics.db"))
    service = ScannerService(store, allowed_scan_roots=[str(folder)])
    try:
        session_id = service.start_scan(str(folder), image_privacy=True)
        service.shutdown()
        session = AnalyticsQueries(store._db).get_session_detail(session_id)
    finally:
        store.close()
    assert session["status"] == "completed"
    assert session["total_matches"] == 1
