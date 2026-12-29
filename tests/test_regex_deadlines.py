"""Bounded cancellation tests use a benign sleeping child and synthetic input."""

import json
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor

import pytest
from typer.testing import CliRunner

from pbd_toolkit.analytics.queries import AnalyticsQueries
from pbd_toolkit.analytics.store import AnalyticsStore
from pbd_toolkit.api.scanner_service import ScannerService
from pbd_toolkit.core import constants, matches, regex_runtime
from pbd_toolkit.core.cli import app
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines import regex_engine
from pbd_toolkit.core.engines.base import DetectionResult
from pbd_toolkit.core.engines.regex_engine import RegexEngine
from pbd_toolkit.core.exceptions import EngineError
from pbd_toolkit.core.matches import PiiMatchContainer
from pbd_toolkit.core.scan_runner import ScanRequest, ScanRunner

PRIVATE = "private-marker@example.test"


@pytest.fixture
def children(monkeypatch):
    """Observe actual PIDs, streams and I/O threads, including replacement."""
    popen = subprocess.Popen
    started = []

    def observe(command, *args, **kwargs):
        if command != regex_runtime._COMMAND:
            return popen(command, *args, **kwargs)
        assert PRIVATE not in str(command)
        child = popen(command, **kwargs)
        started.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", observe)
    yield started
    assert all(
        p.returncode is not None and p.stdin.closed and p.stdout.closed for p in started
    )
    assert not [t for t in threading.enumerate() if t.name.startswith("pbd-regex")]
    assert regex_runtime._slots.qsize() == regex_runtime._MAX_WORKERS


@pytest.fixture
def worker_double(tmp_path, monkeypatch):
    """Use the same private pipe protocol as production, without slow regexes."""

    def install(mode):
        script = tmp_path / "fake_worker.py"
        script.write_text(
            f"""
import json, sys, time
mode = {mode!r}
if mode == "blocked_write":
    time.sleep(8)
for line in sys.stdin.buffer:
    search, pattern, flags, text = json.loads(line)
    if mode == "error":
        raise RuntimeError(text)
    if not search:
        print(0, len(text), flush=True)
    if mode == "search" and search:
        print(1, flush=True)
    if mode == "detect" or (mode == "search" and search):
        time.sleep(8)
    print("done", flush=True)
""",
            encoding="utf-8",
        )
        monkeypatch.setattr(
            regex_runtime, "_COMMAND", (sys.executable, "-I", "-S", str(script))
        )

    return install


def _engine():
    return RegexEngine(Config(use_regex=True, regex_pattern=re.compile("marker")))


def test_partial_hits_before_timeout_and_replacement(
    monkeypatch, children, worker_double
):
    original = regex_runtime._COMMAND
    worker_double("detect")
    monkeypatch.setattr(regex_engine, "_REGEX_TIMEOUT_SECONDS", 0.6)
    with regex_runtime.regex_session():
        start = time.monotonic()
        with pytest.raises(EngineError, match="timed out") as error:
            _engine().detect(PRIVATE)
        assert time.monotonic() - start < 3
        assert [(hit.text, hit.offset) for hit in error.value.partial_results] == [
            (PRIVATE, 0)
        ]
        assert children[0].returncode is not None
        monkeypatch.setattr(regex_runtime, "_COMMAND", original)
        assert [r.offset for r in _engine().detect("marker marker")] == [0, 7]
        assert len(children) == 2


def test_file_budget_interrupts_a_blocked_pipe_write(worker_double, children):
    worker_double("blocked_write")
    start = time.monotonic()
    with pytest.raises(EngineError, match="timed out"):
        _engine().detect("x" * 1_000_000, deadline=start + 0.3)
    assert time.monotonic() - start < 3
    assert len(children) == 1


def test_interrupted_wait_kills_child(worker_double, children, monkeypatch):
    worker_double("detect")

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(Future, "result", interrupt)
    with pytest.raises(KeyboardInterrupt):
        _engine().detect(PRIVATE)
    assert len(children) == 1 and children[0].returncode is not None


def test_whitelist_requires_completion_and_stops_after_timeout(
    worker_double, children, monkeypatch
):
    worker_double("search")
    monkeypatch.setattr(matches, "_WHITELIST_TIMEOUT_SECONDS", 0.3)
    container = PiiMatchContainer(whitelist=["*"])
    reasons = []
    start = time.monotonic()
    container.add_detection_results(
        [DetectionResult(text, "REGEX_MATCH") for text in (PRIVATE, "next")],
        "a.txt",
        on_whitelist_error=reasons.append,
    )
    assert time.monotonic() - start < 3
    assert len(children) == 1 and children[0].returncode is not None
    assert reasons == ["Whitelist timed out"]
    assert [hit.text for hit in container.pii_matches] == [PRIVATE, "next"]


def test_worker_start_failure_returns_slot_and_redacts_error(monkeypatch, children):
    def reject(*args, **kwargs):
        raise PermissionError(PRIVATE)

    monkeypatch.setattr(subprocess, "Popen", reject)
    with pytest.raises(EngineError) as error:
        _engine().detect(PRIVATE)
    assert isinstance(error.value.__cause__, regex_runtime.RegexWorkerError)
    assert PRIVATE not in str(error.value)
    assert PRIVATE not in str(error.value.__cause__)
    assert not children


def test_expired_budget_never_starts_work(children):
    with pytest.raises(EngineError, match="timed out"):
        _engine().detect(PRIVATE, deadline=time.monotonic() - 1)
    container = PiiMatchContainer(whitelist=["*"])
    reasons = []
    container.add_detection_results(
        [DetectionResult(PRIVATE, "REGEX_MATCH")],
        "a.txt",
        deadline=time.monotonic() - 1,
        on_whitelist_error=reasons.append,
    )
    assert reasons == ["Whitelist timed out"]
    assert container.has_matches("a.txt")
    assert not children


def test_repeated_parallel_timeouts_reap_every_child(
    worker_double, children, monkeypatch
):
    worker_double("detect")
    monkeypatch.setattr(regex_engine, "_REGEX_TIMEOUT_SECONDS", 0.25)
    engine = _engine()

    def expire(_):
        with pytest.raises(EngineError, match="timed out"):
            engine.detect(PRIVATE)

    with regex_runtime.regex_session(), ThreadPoolExecutor(max_workers=4) as executor:
        for i in range(2):
            list(executor.map(expire, range(4)))
            assert len(children) == 4 * (i + 1)
            assert all(child.returncode is not None for child in children)
            assert not [
                t for t in threading.enumerate() if t.name.startswith("pbd-regex")
            ]


def test_waiting_for_a_slot_counts_towards_deadline(monkeypatch, children):
    # Hold all four leases without making timing depend on thread scheduling.
    slots = [
        regex_runtime._slots.get_nowait() for _ in range(regex_runtime._MAX_WORKERS)
    ]
    try:
        monkeypatch.setattr(regex_engine, "_REGEX_TIMEOUT_SECONDS", 0.05)
        start = time.monotonic()
        with pytest.raises(EngineError, match="timed out"):
            _engine().detect(PRIVATE)
        assert time.monotonic() - start < 2
        assert not children
    finally:
        for slot in slots:
            regex_runtime._slots.task_done()
            regex_runtime._slots.put_nowait(slot)


def test_parallel_scans_reuse_workers_and_shutdown(children, make_config, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    for i in range(8):
        (data / f"{i}.txt").write_text(f"user{i}@example.test")

    def scan(_):
        config = make_config(use_regex=True, path=str(data))
        config._load_regex_pattern()
        return ScanRunner().run(ScanRequest(config, config.logger, worker_count=3))

    with regex_runtime.regex_session(), ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(scan, range(3)))
        assert all(r.coverage.is_complete and r.matches_found == 8 for r in results)
        assert 1 <= len(children) <= regex_runtime._MAX_WORKERS
    assert all(child.returncode is not None for child in children)


def test_api_shutdown_persists_partial_coverage(
    tmp_path, worker_double, monkeypatch, children
):
    worker_double("detect")
    monkeypatch.setattr(regex_engine, "_REGEX_TIMEOUT_SECONDS", 0.6)
    data = tmp_path / "data"
    data.mkdir()
    (data / "input.txt").write_text(PRIVATE)
    store = AnalyticsStore(db_path=str(tmp_path / "analytics.db"))
    service = ScannerService(store, allowed_scan_roots=[str(data)])
    try:
        ids = [service.start_scan(str(data), engines=["regex"]) for _ in range(2)]
        service.shutdown()
        assert len(children) == 2 and all(p.returncode is not None for p in children)
        for session_id in ids:
            session = AnalyticsQueries(store._db).get_session_detail(session_id)
            assert session["status"] == "completed"
            assert session["total_errors"] == session["total_matches"] == 1
            coverage = session["coverage"]
            assert not coverage["complete"]
            assert coverage["files"]["partly_scanned"] == 1
            assert PRIVATE not in str(coverage)
    finally:
        store.close()


@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("detect", "regex error: TimeoutError"),
        ("error", "regex error: RegexWorkerError"),
        ("search", "Whitelist timed out"),
    ],
)
def test_cli_partial_result_and_private_logs(
    mode, reason, children, worker_double, monkeypatch, tmp_path
):
    worker_double(mode)
    monkeypatch.setattr(regex_engine, "_REGEX_TIMEOUT_SECONDS", 0.6)
    monkeypatch.setattr(matches, "_WHITELIST_TIMEOUT_SECONDS", 0.3)
    data = tmp_path / "data"
    data.mkdir()
    (data / "sample.txt").write_text(PRIVATE)
    whitelist = tmp_path / "whitelist.txt"
    whitelist.write_text("other")
    out = tmp_path / "out"
    result = CliRunner().invoke(
        app,
        [
            "scan",
            str(data),
            "--regex",
            "--whitelist",
            str(whitelist),
            "--format",
            "json",
            "--verbose",
            "--fail-on-incomplete",
            "--output-dir",
            str(out),
        ],
    )
    assert result.exit_code == constants.EXIT_SCAN_INCOMPLETE, result.output
    assert PRIVATE not in result.output
    (log,) = out.rglob("*_log.txt")
    assert PRIVATE not in log.read_text(encoding="utf-8")
    (report,) = out.rglob("*_findings.json")
    contents = json.loads(report.read_text())
    coverage = contents["metadata"]["coverage"]
    assert not coverage["complete"]
    assert coverage["files"]["partly_scanned"] == 1
    assert reason in coverage["partly_scanned_files"][0]["reasons"]
    assert [f["text"] for f in contents["findings"]] == (
        [] if mode == "error" else [PRIVATE]
    )


def test_failed_whitelist_keeps_batch_and_releases_lock(monkeypatch):
    container = PiiMatchContainer(whitelist=["*"])
    errors = []

    def failed(*args, **kwargs):
        assert not container._lock.locked()
        raise regex_runtime.RegexWorkerError()

    monkeypatch.setattr(matches, "evaluate_regex", failed)
    container.add_detection_results(
        [
            DetectionResult(PRIVATE, "REGEX_MATCH"),
            DetectionResult("other", "REGEX_MATCH"),
        ],
        "a.txt",
        on_whitelist_error=errors.append,
    )
    assert errors == ["Whitelist evaluation failed"]
    assert [hit.text for hit in container.pii_matches] == [PRIVATE, "other"]


def test_worker_failure_is_never_cached(
    make_config, children, worker_double, tmp_path, monkeypatch
):
    original = regex_runtime._COMMAND
    worker_double("error")
    data = tmp_path / "data"
    data.mkdir()
    (data / "sample.txt").write_text("nothing here")
    config = make_config(use_regex=True, path=str(data))
    config._load_regex_pattern()
    request = ScanRequest(
        config, config.logger, incremental=True, cache_path=str(tmp_path / "cache.db")
    )
    assert not ScanRunner().run(request).coverage.is_complete
    monkeypatch.setattr(regex_runtime, "_COMMAND", original)
    assert (
        ScanRunner().run(request).coverage.summary()["files"]["scanned_completely"] == 1
    )
    assert ScanRunner().run(request).coverage.summary()["files"]["unchanged"] == 1
