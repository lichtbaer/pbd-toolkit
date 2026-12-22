"""An engine that cannot work must never look like "no PII found"."""

import json
import logging
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pbd_toolkit.core import constants
from pbd_toolkit.core.cli import app
from pbd_toolkit.core.engines import EngineRegistry
from pbd_toolkit.core.engines.base import DetectionResult
from pbd_toolkit.core.exceptions import EngineError, ModelError
from pbd_toolkit.core.processor import _TIMEOUT_ERROR
from pbd_toolkit.core.scan_runner import ScanRequest, ScanRunner

EMAIL = "Contact: john.doe@example.com\n"


@pytest.fixture
def scan_dir(tmp_path):
    path = tmp_path / "data"
    path.mkdir()
    (path / "a.txt").write_text(EMAIL)
    return path


def _spacy_engine(detect=None, available=True):
    class FakeSpacy:
        name = "spacy-ner"
        enabled = True
        thread_safe = True

        def __init__(self, config):
            pass

        def is_available(self):
            return available

        def detect(self, text, labels=None):
            return detect(text)

    return FakeSpacy


def _run(config, engine, **request):
    logger = logging.getLogger("test.engine_failures")
    config.logger = logger
    with EngineRegistry.isolated():
        EngineRegistry.register("spacy-ner", engine)
        return ScanRunner().run(ScanRequest(config=config, logger=logger, **request))


def _config(make_config, path, **options):
    config = make_config(path=str(path), use_regex=True, use_spacy_ner=True, **options)
    config._load_regex_pattern()
    return config


def test_unavailable_engine_stops_the_scan(make_config, scan_dir):
    with pytest.raises(ModelError, match="spacy-ner"):
        _run(_config(make_config, scan_dir), _spacy_engine(available=False))


def test_runtime_failure_is_an_error_and_keeps_other_findings(make_config, scan_dir):
    def fail(text):
        raise EngineError("down") from ConnectionError("refused")

    result = _run(_config(make_config, scan_dir), _spacy_engine(fail))

    assert result.errors == {
        "spacy-ner error: ConnectionError": [str(scan_dir / "a.txt")]
    }
    assert result.total_errors == 1
    assert [m.engine for m in result.matches_by_file[str(scan_dir / "a.txt")]] == [
        "regex"
    ]


def test_failed_chunk_keeps_findings_of_other_chunks(make_config, scan_dir):
    def detect(text):
        if "BOOM" in text:
            raise EngineError("down")
        return [DetectionResult(text="Ada", entity_type="NER_PERSON")]

    (scan_dir / "a.txt").write_text("Ada " * 20 + "BOOM " * 20)
    config = _config(make_config, scan_dir, text_chunk_size=60, text_chunk_overlap=0)
    result = _run(config, _spacy_engine(detect))

    assert result.matches_found >= 1
    # Several chunks fail, but the file is listed once.
    assert result.errors == {"spacy-ner error: EngineError": [str(scan_dir / "a.txt")]}


def test_time_limit_is_an_error(make_config, scan_dir, monkeypatch):
    clock = iter(range(0, 10_000, 100))
    monkeypatch.setattr(
        "pbd_toolkit.core.processor.time.monotonic", lambda: next(clock)
    )
    config = _config(make_config, scan_dir, max_processing_time_seconds=1)
    result = _run(config, _spacy_engine(lambda text: []))
    assert result.errors == {_TIMEOUT_ERROR: [str(scan_dir / "a.txt")]}


def test_analytics_session_stores_the_error_count(make_config, scan_dir, tmp_path):
    from pbd_toolkit.analytics.queries import AnalyticsQueries
    from pbd_toolkit.analytics.store import AnalyticsStore

    def fail(text):
        raise EngineError("down")

    store = AnalyticsStore(db_path=str(tmp_path / "a.db"))
    session = store.create_session(
        scan_path=str(scan_dir), config_summary={}, source="cli"
    )
    _run(
        _config(make_config, scan_dir),
        _spacy_engine(fail),
        analytics_store=store,
        analytics_session_id=session,
    )
    detail = AnalyticsQueries(store._db).get_session_detail(session)
    store.close()
    assert detail["total_errors"] == 1
    errors = {s["engine"]: s["errors"] for s in detail["engine_stats"]}
    assert errors["spacy-ner"] == 1


def _scan(scan_dir, out, engine, *options):
    with EngineRegistry.isolated():
        EngineRegistry.register("spacy-ner", engine)
        return CliRunner().invoke(
            app,
            ["scan", str(scan_dir), "--regex", "--spacy-ner", "--output-dir", str(out)]
            + list(options),
        )


@pytest.mark.parametrize("fmt", ["csv", "json", "jsonl"])
def test_cli_exits_4_and_leaves_no_findings_file(scan_dir, tmp_path, fmt):
    out = tmp_path / "out"
    result = _scan(scan_dir, out, _spacy_engine(available=False), "--format", fmt)
    assert result.exit_code == constants.EXIT_CONFIGURATION_ERROR
    assert "spacy-ner" in result.output
    assert not list(Path(out).rglob("*_findings*"))


def test_cli_lists_engine_failures_in_the_output(scan_dir, tmp_path):
    def fail(text):
        raise EngineError("down")

    out = tmp_path / "out"
    result = _scan(scan_dir, out, _spacy_engine(fail), "--format", "json")
    assert result.exit_code == constants.EXIT_SUCCESS
    (report,) = Path(out).rglob("*_findings.json")
    errors = json.loads(report.read_text())["metadata"]["errors"]
    assert errors == [
        {"type": "spacy-ner error: EngineError", "files": [str(scan_dir / "a.txt")]}
    ]
